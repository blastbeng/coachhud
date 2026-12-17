"""The model manager: what a GGUF *is*, what it costs, and how it gets here.

Weights are never shipped in the release archive and never live in the repository or
in the virtual environment: they are downloaded on demand into
``<data>/models``, one directory per entry, and the manifest beside them records what
was installed and from where. Three rules shape this module:

* capability comes from the file, not from hope. Vision exists only when a
  projector (``mmproj``) is bound, so a text-only model cannot be started in a mode
  that pretends to see the screen;
* the cost is shown before the download, not after. The header of a GGUF names its
  architecture, layer count, context and quantization, which is enough to estimate
  weights + projector + KV cache + buffers against the VRAM left by the game;
* a download is resumable and verified. The file lands as ``.part``, resumes with a
  ``Range`` request, is hashed while it streams and is renamed only when the size (and
  the SHA256, when HuggingFace publishes one) matches.

Everything that talks to the network goes through an injectable callable, so the tests
run offline against saved JSON fixtures and a ``file://`` source.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import struct
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

from coachhud.config import Config
from coachhud.config.paths import data_dir
from coachhud.llamacpp.binary import _read_json, _write_json
from coachhud.llamacpp.device import Device, budget_mb

MIB = 1024 * 1024


def human_size(size: float) -> str:
    """Return a byte count a person reads: GB above a gigabyte, MB above a megabyte."""
    if size >= 1024 * MIB:
        return f"{size / (1024 * MIB):.1f} GB"
    if size >= MIB:
        return f"{size / MIB:.0f} MB"
    return f"{size / 1024:.0f} kB"


GGUF_MAGIC = b"GGUF"
#: The GGUF revisions this parser understands; a newer one is refused rather than
#: misread.
GGUF_VERSIONS = (2, 3)

HF_API = "https://huggingface.co"
#: Environment variable holding a HuggingFace token for rate-limited downloads. It is
#: read, used as a header and never written anywhere.
HF_TOKEN_ENV = "HF_TOKEN"

#: Context used by the factory entries. llama.cpp allocates the KV cache for this
#: number, so it is the single biggest lever on the memory estimate.
DEFAULT_CONTEXT = 8192
#: Compute + graph buffers llama.cpp allocates on top of the weights. Conservative on
#: purpose: a model that only fits by pretending buffers are free does not fit.
BUFFERS_MB = 512

#: The starting model the brief names: 9B dense, quantified for llama.cpp. The repository
#: that publishes the weights as safetensors is not loadable by ``llama-server``, so the
#: default points at the GGUF release of the same model (and :func:`resolve` follows the
#: same rule for any repository a user names).
DEFAULT_MODEL_REPO = "ornith-ai/Ornith-1.5-9B-GGUF"
DEFAULT_ENTRY = "ornith-1.5-9b"

#: Real vision models that ship an ``mmproj``. The app re-checks the repository before
#: offering one, so a stale entry surfaces as "no projector found" rather than as a
#: promise it cannot keep.
VISION_SUGGESTIONS: tuple[tuple[str, str], ...] = (
    ("ggml-org/Qwen2.5-VL-7B-Instruct-GGUF", "Qwen2.5-VL 7B, strong at reading a HUD"),
    ("ggml-org/gemma-3-4b-it-GGUF", "Gemma 3 4B, small enough to coexist with a game"),
    ("ggml-org/SmolVLM2-2.2B-Instruct-GGUF", "SmolVLM2 2.2B, the lightest option"),
)

#: ``general.file_type`` values worth naming. Anything else prints as "type N" instead
#: of a guess: llama.cpp renumbers these occasionally and a wrong label is worse than
#: no label.
_FILE_TYPES: dict[int, str] = {
    0: "F32",
    1: "F16",
    2: "Q4_0",
    3: "Q4_1",
    7: "Q8_0",
    8: "Q5_0",
    9: "Q5_1",
    10: "Q2_K",
    11: "Q3_K_S",
    12: "Q3_K_M",
    13: "Q3_K_L",
    14: "Q4_K_S",
    15: "Q4_K_M",
    16: "Q5_K_S",
    17: "Q5_K_M",
    18: "Q6_K",
    19: "IQ2_XXS",
    20: "IQ2_XS",
    21: "IQ3_XS",
    22: "IQ3_XXS",
    23: "IQ3_S",
    24: "IQ3_M",
    25: "IQ2_S",
    26: "IQ2_M",
    27: "IQ4_NL",
    28: "IQ4_XS",
    29: "IQ1_S",
    30: "IQ1_M",
    31: "BF16",
    32: "TQ1_0",
    33: "TQ2_0",
}

#: GGUF metadata value types: scalar struct formats, plus string and array.
_SCALARS: dict[int, tuple[str, int]] = {
    0: ("<B", 1),
    1: ("<b", 1),
    2: ("<H", 2),
    3: ("<h", 2),
    4: ("<I", 4),
    5: ("<i", 4),
    6: ("<f", 4),
    7: ("<?", 1),
    10: ("<Q", 8),
    11: ("<q", 8),
    12: ("<d", 8),
}
_TYPE_STRING = 8
_TYPE_ARRAY = 9
#: Numeric arrays up to this length are read (``head_count_kv`` can be per layer);
#: longer ones — the tokenizer — are skipped in place.
_ARRAY_KEEP = 1024

#: ``00001-of-00003.gguf``: llama.cpp loads the first shard and finds the rest.
_SHARD = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.IGNORECASE)


class ModelError(RuntimeError):
    """No usable model: unreadable file, missing projector, or a refused download."""


class DownloadCancelled(ModelError):
    """The user stopped the transfer; the partial file was removed, not left behind."""


# --------------------------------------------------------------------------- GGUF
@dataclass(frozen=True)
class GGUFInfo:
    """The metadata of one GGUF file, as far as a launch decision needs it."""

    path: Path = Path()
    version: int = 0
    architecture: str = ""
    name: str = ""
    quant: str = ""
    layers: int = 0
    context: int = 0
    embedding: int = 0
    heads: int = 0
    heads_kv: int = 0
    experts: int = 0
    experts_used: int = 0
    tensor_count: int = 0
    file_bytes: int = 0
    weights_bytes: int = 0
    has_encoder: bool = False

    @property
    def is_moe(self) -> bool:
        """Return True for a mixture-of-experts file (more experts than used)."""
        return self.experts_used > 1 and self.experts > self.experts_used

    @property
    def weights_mb(self) -> float:
        return self.weights_bytes / MIB

    def kv_bytes(self, context: int | None = None) -> int:
        """Return the KV cache the file allocates for ``context`` tokens.

        ``2`` for the key and value tensors, ``2`` bytes per element (f16, the
        llama.cpp default), ``heads_kv`` for grouped-query attention.
        """
        tokens = int(context if context is not None else self.context)
        if tokens <= 0 or self.layers <= 0:
            return 0
        width = self.head_dim * (self.heads_kv or self.heads or 1)
        return 2 * self.layers * tokens * max(width, 1) * 2

    @property
    def head_dim(self) -> int:
        """Return the per-head width, inferred when the header does not say."""
        if self.heads > 0 and self.embedding > 0:
            return max(1, self.embedding // self.heads)
        return 128

    def describe(self) -> str:
        parts = [self.name or self.path.name]
        if self.architecture:
            parts.append(self.architecture)
        parts.append(self.quant or f"type {self.version}")
        parts.append(f"{self.layers} layers")
        if self.context:
            parts.append(f"{self.context} ctx")
        if self.is_moe:
            parts.append(f"MoE {self.experts_used}/{self.experts}")
        return ", ".join(parts)


def _read_string(handle: Any) -> str:
    (length,) = struct.unpack("<Q", handle.read(8))
    if length > 64 * MIB:  # a corrupt or hostile header
        raise ModelError(f"GGUF metadata claims a {length}-byte string; refusing to read it")
    return handle.read(length).decode("utf-8", "replace")


def _read_value(handle: Any, kind: int) -> Any:
    """Read one metadata value; arrays are kept when short and skipped when not."""
    if kind in _SCALARS:
        fmt, size = _SCALARS[kind]
        raw = handle.read(size)
        if len(raw) != size:
            raise ModelError("the GGUF header ended in the middle of a value")
        return struct.unpack(fmt, raw)[0]
    if kind == _TYPE_STRING:
        return _read_string(handle)
    if kind == _TYPE_ARRAY:
        (element,) = struct.unpack("<I", handle.read(4))
        (count,) = struct.unpack("<Q", handle.read(8))
        if element in _SCALARS and count > _ARRAY_KEEP:
            fmt, size = _SCALARS[element]
            handle.seek(size * count, os.SEEK_CUR)
            return None
        if element == _TYPE_STRING and count > _ARRAY_KEEP:
            for _ in range(count):
                (length,) = struct.unpack("<Q", handle.read(8))
                handle.seek(length, os.SEEK_CUR)
            return None
        return [_read_value(handle, element) for _ in range(count)]
    raise ModelError(f"unknown GGUF metadata type {kind}")


def _first_int(value: Any) -> int:
    """Return the largest integer in a scalar-or-array metadata value."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, (list, tuple)):
        numbers = [int(item) for item in value if isinstance(item, (int, float))]
        return max(numbers, default=0)
    return 0


def parse_gguf(path: Path | str, *, has_encoder: bool = False) -> GGUFInfo:
    """Read one GGUF header and return what the launch decision needs.

    Only the header is read: the tensor table is walked to find where the weights
    start, which gives their exact size without touching a multi-gigabyte blob.
    """
    file = Path(path)
    try:
        size = file.stat().st_size
    except OSError as exc:
        raise ModelError(f"cannot read {file}: {exc}") from exc
    try:
        with file.open("rb") as handle:
            if handle.read(4) != GGUF_MAGIC:
                raise ModelError(f"{file.name} does not start with the GGUF magic")
            (version,) = struct.unpack("<I", handle.read(4))
            if version not in GGUF_VERSIONS:
                raise ModelError(f"{file.name} is a GGUF v{version}; only v2 and v3 are known")
            tensor_count, kv_count = struct.unpack("<QQ", handle.read(16))
            metadata: dict[str, Any] = {}
            for _ in range(kv_count):
                key = _read_string(handle)
                (kind,) = struct.unpack("<I", handle.read(4))
                metadata[key] = _read_value(handle, kind)
            for _ in range(tensor_count):
                _read_string(handle)
                (dimensions,) = struct.unpack("<I", handle.read(4))
                handle.seek(8 * dimensions + 4 + 8, os.SEEK_CUR)
            data_start = handle.tell()
    except struct.error as exc:
        raise ModelError(f"{file.name} is truncated: the GGUF header ends early") from exc

    alignment = _first_int(metadata.get("general.alignment", 32)) or 32
    data_start = (data_start + alignment - 1) // alignment * alignment
    architecture = str(metadata.get("general.architecture", "") or "")
    prefix = f"{architecture}." if architecture else ""
    file_type = _first_int(metadata.get("general.file_type", -1))

    def number(key: str, default: int = 0) -> int:
        return _first_int(metadata.get(f"{prefix}{key}", default))

    return GGUFInfo(
        path=file,
        version=version,
        architecture=architecture,
        name=str(metadata.get("general.name", "") or ""),
        quant=_FILE_TYPES.get(file_type, f"type {file_type}" if file_type >= 0 else ""),
        layers=number("block_count"),
        context=number("context_length") or number("context_length_train"),
        embedding=number("embedding_length"),
        heads=number("attention.head_count"),
        heads_kv=number("attention.head_count_kv"),
        experts=number("expert_count"),
        experts_used=number("expert_used_count"),
        tensor_count=int(tensor_count),
        file_bytes=size,
        weights_bytes=max(size - data_start, 0),
        has_encoder=has_encoder,
    )


# ----------------------------------------------------------------------- estimate
@dataclass(frozen=True)
class Estimate:
    """What a model costs in memory at one context size."""

    weights_mb: float = 0.0
    projector_mb: float = 0.0
    kv_mb: float = 0.0
    buffers_mb: float = float(BUFFERS_MB)
    context: int = DEFAULT_CONTEXT
    layers: int = 0

    @property
    def total_mb(self) -> float:
        return self.weights_mb + self.projector_mb + self.kv_mb + self.buffers_mb

    def vram_mb(self, gpu_layers: int | None = None) -> float:
        """Return the part that must sit in VRAM, honouring a partial offload."""
        if self.layers <= 0 or gpu_layers is None or gpu_layers < 0:
            return self.total_mb
        offloaded = min(gpu_layers, self.layers) / self.layers
        weights = (self.weights_mb + self.projector_mb) * offloaded
        return weights + self.kv_mb + self.buffers_mb

    def fits(self, device: Device | None, headroom_mb: int) -> bool:
        """Return True when the VRAM estimate fits what the game leaves behind."""
        return self.total_mb > 0 and self.total_mb <= budget_mb(device, headroom_mb)

    def describe(self) -> str:
        return (
            f"{self.total_mb:.0f} MB at {self.context} ctx "
            f"(weights {self.weights_mb:.0f}, projector {self.projector_mb:.0f}, "
            f"KV {self.kv_mb:.0f}, buffers {self.buffers_mb:.0f})"
        )


def estimate(
    info: GGUFInfo,
    *,
    context: int | None = None,
    projector_bytes: int = 0,
    buffers_mb: int = BUFFERS_MB,
) -> Estimate:
    """Return the memory estimate for one parsed model."""
    tokens = int(context if context is not None else (info.context or DEFAULT_CONTEXT))
    return Estimate(
        weights_mb=info.weights_mb,
        projector_mb=projector_bytes / MIB,
        kv_mb=info.kv_bytes(tokens) / MIB,
        buffers_mb=float(buffers_mb),
        context=tokens,
        layers=info.layers,
    )


# ------------------------------------------------------------------- HuggingFace
@dataclass(frozen=True)
class HfModel:
    """One repository in a search result."""

    id: str
    downloads: int = 0
    likes: int = 0
    tags: tuple[str, ...] = ()

    def describe(self) -> str:
        return f"{self.id} ({self.downloads} downloads, {self.likes} likes)"


@dataclass(frozen=True)
class HfFile:
    """One file inside a repository, with the digest HuggingFace publishes for it."""

    path: str
    size: int = 0
    sha256: str = ""

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]

    @property
    def is_projector(self) -> bool:
        return "mmproj" in self.name.casefold() and self.path.casefold().endswith(".gguf")

    @property
    def is_gguf(self) -> bool:
        return self.path.casefold().endswith(".gguf")

    def describe(self) -> str:
        return f"{self.path} ({self.size / MIB:.0f} MB)"


@dataclass(frozen=True)
class RepoPlan:
    """What installing a repository would download, decided before the first byte."""

    repo: str
    shards: tuple[HfFile, ...] = ()
    projector: HfFile | None = None
    #: The repository the user asked for, when it is not the one that will be downloaded
    #: (an upstream release of safetensors and its ``-GGUF`` repack).
    origin: str = ""

    @property
    def files(self) -> tuple[HfFile, ...]:
        return (*self.shards, *((self.projector,) if self.projector else ()))

    @property
    def total_bytes(self) -> int:
        return sum(item.size for item in self.files)

    @property
    def vision(self) -> bool:
        return self.projector is not None

    @property
    def redirected(self) -> bool:
        return bool(self.origin) and self.origin != self.repo

    def describe(self) -> str:
        detail = f"{self.repo}: {len(self.shards)} file(s), {self.total_bytes / MIB:.0f} MB"
        if self.projector:
            detail += f", projector {self.projector.name}"
        else:
            detail += ", text-only (no mmproj in the repository)"
        if self.redirected:
            detail = f"{self.origin} publishes no GGUF; using {detail}"
        return detail


JsonGetter = Callable[[str], Any]


def _httpx_json(url: str, *, token: str = "") -> Any:
    """Fetch one JSON document; the only network call in this module."""
    import httpx

    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    response = httpx.get(url, headers=headers, timeout=30, follow_redirects=True)
    response.raise_for_status()
    return response.json()


class HuggingFaceClient:
    """Search repositories, list their files, and pick the files to download."""

    def __init__(
        self,
        *,
        base_url: str = HF_API,
        get_json: JsonGetter | None = None,
        token: str | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._token = (token if token is not None else os.environ.get(HF_TOKEN_ENV, "")).strip()
        self._get_json = get_json or (lambda url: _httpx_json(url, token=self._token))

    def search(self, query: str, *, limit: int = 10) -> tuple[HfModel, ...]:
        """Return the most downloaded GGUF repositories matching ``query``."""
        url = (
            f"{self.base_url}/api/models?search={quote(query)}&filter=gguf"
            f"&sort=downloads&direction=-1&limit={max(1, min(limit, 50))}"
        )
        payload = self._get_json(url)
        if not isinstance(payload, list):
            raise ModelError("the HuggingFace search answered with something that is not a list")
        models = [
            HfModel(
                id=str(item.get("id", "")),
                downloads=int(item.get("downloads", 0) or 0),
                likes=int(item.get("likes", 0) or 0),
                tags=tuple(str(tag) for tag in (item.get("tags") or [])),
            )
            for item in payload
            if isinstance(item, dict) and item.get("id")
        ]
        return tuple(sorted(models, key=lambda model: -model.downloads))

    def files(self, repo: str) -> tuple[HfFile, ...]:
        """Return every file of ``repo`` (the tree endpoint, recursively)."""
        url = f"{self.base_url}/api/models/{repo}/tree/main?recursive=true"
        payload = self._get_json(url)
        if not isinstance(payload, list):
            raise ModelError(f"the file listing of {repo} is not a list")
        found: list[HfFile] = []
        for item in payload:
            if not isinstance(item, dict) or item.get("type") not in (None, "file"):
                continue
            path = str(item.get("path", ""))
            if not path:
                continue
            lfs = item.get("lfs") if isinstance(item.get("lfs"), dict) else {}
            found.append(
                HfFile(
                    path=path,
                    size=int(item.get("size", 0) or lfs.get("size", 0) or 0),
                    sha256=str(lfs.get("oid", "") or ""),
                )
            )
        return tuple(found)

    def resolve(
        self, repo: str, *, prefer: str = "", files: Sequence[HfFile] | None = None
    ) -> RepoPlan:
        """Return the files a launch needs: the model shards and the projector.

        A repository that publishes its weights only as safetensors cannot feed
        ``llama-server``. When the same owner publishes the ``-GGUF`` release, that is the
        one planned, and ``RepoPlan.origin`` remembers what the user actually asked for so
        the substitution is printed instead of hidden.
        """
        origin = ""
        available = list(files if files is not None else self.files(repo))
        if files is None and not any(item.is_gguf for item in available):
            sibling = gguf_sibling(repo)
            if sibling:
                try:
                    alternative = list(self.files(sibling))
                except Exception:  # a sibling lookup is best effort; keep the original error
                    alternative = []
                if any(item.is_gguf for item in alternative):
                    origin, repo, available = repo, sibling, alternative
        shards = choose_shards(available, prefer=prefer)
        if not shards:
            raise ModelError(
                f"{origin or repo} publishes no GGUF file, and llama.cpp loads GGUF only: "
                f"look for one with `coachhud --llamacpp search --llamacpp-query "
                f"{slug_of(repo)!r}`, or pass a repository that ships .gguf files"
            )
        projector = next((item for item in available if item.is_projector), None)
        return RepoPlan(repo=repo, shards=tuple(shards), projector=projector, origin=origin)


def choose_shards(files: Sequence[HfFile], *, prefer: str = "") -> tuple[HfFile, ...]:
    """Pick one model from a repository listing: one file, or the shards of one file.

    A quant named in ``prefer`` wins; otherwise ``Q4_K_M`` — the size/quality point
    most people mean by "the normal one" — and finally the smallest file, so an
    unusual repository still yields something launchable.
    """
    models = [item for item in files if item.is_gguf and not item.is_projector]
    if not models:
        return ()
    groups: dict[str, list[HfFile]] = {}
    for item in models:
        base = _SHARD.sub("", item.path)
        groups.setdefault(base, []).append(item)
    wanted = prefer.strip().casefold()

    def score(base: str) -> tuple[int, int]:
        name = base.casefold()
        named = bool(wanted) and wanted in name
        usual = "q4_k_m" in name
        size = sum(item.size for item in groups[base])
        return (0 if named else 1 if usual else 2, size)

    best = sorted(groups, key=score)[0]
    return tuple(sorted(groups[best], key=lambda item: item.path))


def slug_of(repo: str) -> str:
    """Return the entry id a repository installs as: its last path component, casefolded.

    The ``-GGUF`` suffix names the format, not the model, so it is dropped: the entry for
    ``ornith-ai/Ornith-1.5-9B-GGUF`` is ``ornith-1.5-9b``, the same id a configured entry
    uses. One convention, so the CLI, the window and the manifest cannot disagree.
    """
    return (
        repo.strip()
        .rstrip("/")
        .rsplit("/", 1)[-1]
        .removesuffix("-GGUF")
        .casefold()
        .replace(" ", "-")
    )


def repo_key(repo: str) -> str:
    """Return a repository name without its ``-GGUF`` suffix, for comparing the two forms."""
    text = repo.strip().rstrip("/").casefold()
    return text[:-5] if text.endswith("-gguf") else text


def gguf_sibling(repo: str) -> str:
    """Return the ``-GGUF`` release of ``repo`` when the name suggests one, else ``""``.

    Most upstream releases publish safetensors only; llama.cpp loads GGUF only. The
    repack lives under the same owner with a ``-GGUF`` suffix often enough that looking
    for it costs one request and saves the user the search.
    """
    text = repo.strip().rstrip("/")
    if not text or "/" not in text or text.casefold().endswith("-gguf"):
        return ""
    return f"{text}-GGUF"


# --------------------------------------------------------------------- download
Streamer = Callable[[str, int], Iterator[bytes]]
#: Asked between chunks: True means stop now and leave no ``.part`` behind.
Cancel = Callable[[], bool]


def _httpx_stream(url: str, start: int, *, token: str = "") -> Iterator[bytes]:
    """Yield the body of ``url`` from byte ``start``; resuming is a Range request."""
    import httpx

    headers = {"Range": f"bytes={start}-"} if start else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with httpx.stream("GET", url, headers=headers, timeout=60, follow_redirects=True) as response:
        response.raise_for_status()
        if start and response.status_code == 200:
            # The server ignored the range: the only safe answer is to start over.
            raise ModelError("the server ignored the Range request; restarting the download")
        yield from response.iter_bytes()


def download(
    url: str,
    destination: Path,
    *,
    expected_bytes: int = 0,
    expected_sha256: str = "",
    streamer: Streamer | None = None,
    progress: Callable[[int, int], None] | None = None,
    cancel: Cancel | None = None,
) -> Path:
    """Download ``url`` into ``destination``, resuming a ``.part`` when one is there."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    part = destination.with_name(destination.name + ".part")
    if cancel is not None and cancel():
        part.unlink(missing_ok=True)
        raise DownloadCancelled(f"{destination.name}: the download was cancelled")
    if url.startswith("file://"):
        source = Path(unquote(url.removeprefix("file://")))
        if not source.is_file():
            raise ModelError(f"the source does not exist: {source}")
        shutil.copyfile(source, part)
        _finish(part, destination, expected_bytes, expected_sha256)
        return destination

    digest = hashlib.sha256()
    start = part.stat().st_size if part.is_file() else 0
    if expected_bytes and start > expected_bytes:
        part.unlink(missing_ok=True)
        start = 0
    if start:
        with part.open("rb") as handle:
            for block in iter(lambda: handle.read(4 * MIB), b""):
                digest.update(block)
    open_stream = streamer or (lambda target, offset: _httpx_stream(target, offset))
    try:
        with part.open("ab") as handle:
            for chunk in open_stream(url, start):
                # The check is per chunk, so a cancel lands on the next 4 MB block instead
                # of at the end of a multi-gigabyte transfer.
                if cancel is not None and cancel():
                    raise DownloadCancelled(f"{destination.name}: the download was cancelled")
                handle.write(chunk)
                digest.update(chunk)
                start += len(chunk)
                if progress is not None:
                    progress(start, expected_bytes)
    except ModelError:
        part.unlink(missing_ok=True)
        raise
    _finish(part, destination, expected_bytes, expected_sha256, digest=digest)
    return destination


def _finish(
    part: Path,
    destination: Path,
    expected_bytes: int,
    expected_sha256: str,
    *,
    digest: Any = None,
) -> None:
    actual = part.stat().st_size
    if expected_bytes and actual != expected_bytes:
        part.unlink(missing_ok=True)
        raise ModelError(
            f"{destination.name} is {actual} bytes and the repository says {expected_bytes}: "
            "the partial file was removed, run the download again"
        )
    if expected_sha256:
        hasher = digest or hashlib.sha256()
        if digest is None:
            with part.open("rb") as handle:
                for block in iter(lambda: handle.read(4 * MIB), b""):
                    hasher.update(block)
        if hasher.hexdigest().casefold() != expected_sha256.strip().casefold():
            part.unlink(missing_ok=True)
            raise ModelError(
                f"{destination.name} does not match the SHA256 the repository publishes: "
                "the file was removed, run the download again"
            )
    part.replace(destination)


# ------------------------------------------------------------------------ entry
@dataclass(frozen=True)
class ModelEntry:
    """One launchable model, with every parameter that matters visible here."""

    id: str
    repo: str = ""
    filename: str = ""
    mmproj: str = ""
    path: str = ""
    context: int = DEFAULT_CONTEXT
    gpu_layers: int = -1
    threads: int = 0
    batch: int = 512
    flash_attn: bool = False
    temp: float = 0.7
    top_p: float = 0.95
    top_k: int = 40
    min_p: float = 0.05
    idle_unload_s: int = 0
    license: str = ""
    extra_args: tuple[str, ...] = field(default_factory=tuple)

    @property
    def label(self) -> str:
        return self.id

    def server_args(self, projector: str = "") -> list[str]:
        """Return the ``llama-server`` flags that describe this entry.

        ``-fa on`` is spelled with its value because the pinned builds take one
        (``on``/``off``/``auto``) instead of a bare switch.
        """
        argv = ["-c", str(int(self.context))]
        if self.gpu_layers >= 0:
            argv += ["-ngl", str(int(self.gpu_layers))]
        if self.threads > 0:
            argv += ["-t", str(int(self.threads))]
        if self.batch > 0:
            argv += ["-b", str(int(self.batch))]
        if self.flash_attn:
            argv += ["-fa", "on"]
        argv += ["--temp", f"{self.temp:g}", "--top-p", f"{self.top_p:g}"]
        if self.top_k > 0:
            argv += ["--top-k", str(int(self.top_k))]
        if self.min_p > 0:
            argv += ["--min-p", f"{self.min_p:g}"]
        if projector:
            argv += ["--mmproj", projector]
        argv += [str(arg) for arg in self.extra_args]
        return argv

    def to_table(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"id": self.id}
        for name in (
            "repo",
            "filename",
            "mmproj",
            "path",
            "context",
            "gpu_layers",
            "threads",
            "batch",
            "temp",
            "top_p",
            "top_k",
            "min_p",
            "idle_unload_s",
            "license",
        ):
            value = getattr(self, name)
            if value not in ("", 0) or name in {"context", "gpu_layers", "batch"}:
                payload[name] = value
        if self.flash_attn:
            payload["flash_attn"] = True
        if self.extra_args:
            payload["extra_args"] = list(self.extra_args)
        return payload

    @classmethod
    def from_table(cls, table: Mapping[str, Any]) -> ModelEntry:
        return cls(
            id=str(table.get("id", "")).strip(),
            repo=str(table.get("repo", "") or "").strip(),
            filename=str(table.get("filename", "") or "").strip(),
            mmproj=str(table.get("mmproj", "") or "").strip(),
            path=str(table.get("path", "") or "").strip(),
            context=int(table.get("context", DEFAULT_CONTEXT) or DEFAULT_CONTEXT),
            gpu_layers=int(
                table.get("gpu_layers", -1) if table.get("gpu_layers") is not None else -1
            ),
            threads=int(table.get("threads", 0) or 0),
            batch=int(table.get("batch", 512) or 512),
            flash_attn=bool(table.get("flash_attn", False)),
            temp=float(table.get("temp", 0.7) or 0.7),
            top_p=float(table.get("top_p", 0.95) or 0.95),
            top_k=int(table.get("top_k", 40) or 0),
            min_p=float(table.get("min_p", 0.05) or 0.0),
            idle_unload_s=int(table.get("idle_unload_s", 0) or 0),
            license=str(table.get("license", "") or ""),
            extra_args=tuple(str(arg) for arg in (table.get("extra_args") or [])),
        )


def default_entry() -> ModelEntry:
    """Return the model the brief names as the starting point."""
    return ModelEntry(
        id=DEFAULT_ENTRY,
        repo=DEFAULT_MODEL_REPO,
        license="the model card of the repository",
    )


def vision_suggestions() -> tuple[ModelEntry, ...]:
    """Return the curated vision models offered when the default is text-only."""
    return tuple(
        ModelEntry(
            id=repo.rsplit("/", 1)[-1].removesuffix("-GGUF").casefold(),
            repo=repo,
            license="the model card of the repository",
        )
        for repo, _ in VISION_SUGGESTIONS
    )


def validate_models(entries: Sequence[Mapping[str, Any]]) -> list[str]:
    """Validate ``[[llamacpp.models]]`` tables; the config gate calls this."""
    problems: list[str] = []
    seen: set[str] = set()
    for index, table in enumerate(entries):
        path = f"llamacpp.models[{index}]"
        if not isinstance(table, dict):
            problems.append(f"{path}: expected a table")
            continue
        identifier = str(table.get("id", "") or "").strip()
        if not identifier:
            problems.append(f"{path}: an id is required")
        elif identifier in seen:
            problems.append(f"{path}: duplicate id {identifier!r}")
        else:
            seen.add(identifier)
        if (
            not str(table.get("repo", "") or "").strip()
            and not str(table.get("path", "") or "").strip()
        ):
            problems.append(f"{path}: either repo or path is required")
        for name, low, high in (
            ("context", 512, 1_048_576),
            ("batch", 0, 8192),
            ("threads", 0, 512),
            ("gpu_layers", -1, 512),
            ("idle_unload_s", 0, 86_400),
        ):
            if name not in table:
                continue
            try:
                value = int(table[name])
            except (TypeError, ValueError):
                problems.append(f"{path}: {name} must be an integer")
                continue
            if not low <= value <= high:
                problems.append(f"{path}: {name} must be between {low} and {high}")
        for name in ("temp", "top_p", "min_p"):
            if name not in table:
                continue
            try:
                value = float(table[name])
            except (TypeError, ValueError):
                problems.append(f"{path}: {name} must be a number")
                continue
            if not 0.0 <= value <= 2.0:
                problems.append(f"{path}: {name} must be between 0 and 2")
        extra = table.get("extra_args")
        if extra is not None and (
            not isinstance(extra, list) or any(not isinstance(item, str) for item in extra)
        ):
            problems.append(f"{path}: extra_args must be a list of strings")
    return problems


# ---------------------------------------------------------------------- manager
@dataclass(frozen=True)
class ModelRecord:
    """One installed model, as the manifest remembers it."""

    id: str
    repo: str = ""
    files: tuple[tuple[str, int], ...] = ()
    projector: str = ""
    context: int = DEFAULT_CONTEXT
    quant: str = ""
    installed_at: str = ""

    @property
    def total_bytes(self) -> int:
        return sum(size for _, size in self.files)

    def describe(self) -> str:
        detail = f"{self.id}"
        if self.repo:
            detail += f" from {self.repo}"
        if self.quant:
            detail += f", {self.quant}"
        detail += f", {len(self.files)} file(s), {self.total_bytes / MIB:.0f} MB"
        detail += ", vision" if self.projector else ", text-only"
        return detail


class ModelManager:
    """Own the weights under ``<data>/models`` and the manifest beside them."""

    def __init__(
        self,
        config: Config,
        root: Path | None = None,
        *,
        client: HuggingFaceClient | None = None,
        streamer: Streamer | None = None,
    ) -> None:
        self.config = config
        self._root = root
        self._client = client
        self._streamer = streamer

    # ------------------------------------------------------------------ layout
    @property
    def root(self) -> Path:
        configured = str(self.config.get("llamacpp.models_dir", "") or "").strip()
        if self._root is not None:
            return Path(self._root)
        return Path(configured).expanduser() if configured else data_dir() / "models"

    @property
    def manifest_file(self) -> Path:
        return self.root / "models.json"

    def client(self) -> HuggingFaceClient:
        return self._client or HuggingFaceClient()

    # ----------------------------------------------------------------- entries
    def entries(self) -> tuple[ModelEntry, ...]:
        """Return the configured entries, with the shipped default when none is set."""
        tables = self.config.get("llamacpp.models") or []
        entries = tuple(ModelEntry.from_table(table) for table in tables if isinstance(table, dict))
        if entries:
            return entries
        return (default_entry(),)

    def id_for_repo(self, repo: str) -> str:
        """Return the entry id a repository installs as.

        A configured entry that names this repository — with or without the ``-GGUF``
        suffix — wins, so adding the default repository records the default entry id and
        ``--llamacpp start`` finds the weights it just downloaded. Otherwise the id is
        :func:`slug_of`.
        """
        wanted = repo_key(repo)
        for entry in self.entries():
            if entry.repo and repo_key(entry.repo) == wanted:
                return entry.id
        return slug_of(repo)

    def entry(self, identifier: str = "") -> ModelEntry:
        """Return one entry by id, or the first one when no id is given.

        With no id the entry that has weights wins over the first configured one, in the
        configuration order: starting a model means starting a file that exists. An
        installed model is a usable entry even when the configuration does not list it —
        the weights on disk are the fact, the config is the preference.
        """
        entries = self.entries()
        wanted = (identifier or "").strip()
        records = self.records()
        if not wanted:
            for entry in entries:
                if self.model_path(entry) is not None:
                    return entry
            for record in records:
                installed = ModelEntry(id=record.id, repo=record.repo, context=record.context)
                if self.model_path(installed) is not None:
                    return installed
            return entries[0]
        for entry in entries:
            if entry.id == wanted:
                return entry
        for record in records:
            if record.id == wanted:
                return ModelEntry(id=record.id, repo=record.repo, context=record.context)
        known = ", ".join(item.id for item in entries) or "none"
        raise ModelError(f"unknown model entry {wanted!r} (configured: {known})")

    # -------------------------------------------------------------- installed
    def records(self) -> tuple[ModelRecord, ...]:
        payload = _read_json(self.manifest_file)
        found: list[ModelRecord] = []
        for table in payload.get("entries") or []:
            if not isinstance(table, dict) or not table.get("id"):
                continue
            files = tuple(
                (str(item.get("path", "")), int(item.get("bytes", 0) or 0))
                for item in (table.get("files") or [])
                if isinstance(item, dict) and item.get("path")
            )
            found.append(
                ModelRecord(
                    id=str(table["id"]),
                    repo=str(table.get("repo", "") or ""),
                    files=files,
                    projector=str(table.get("projector", "") or ""),
                    context=int(table.get("context", DEFAULT_CONTEXT) or DEFAULT_CONTEXT),
                    quant=str(table.get("quant", "") or ""),
                    installed_at=str(table.get("installed_at", "") or ""),
                )
            )
        return tuple(found)

    def record(self, identifier: str) -> ModelRecord | None:
        return next((item for item in self.records() if item.id == identifier), None)

    def model_path(self, entry: ModelEntry) -> Path | None:
        """Return the local file to load: a configured path, or the installed shards."""
        if entry.path:
            candidate = Path(entry.path).expanduser()
            return candidate if candidate.is_file() else None
        record = self.record(entry.id)
        if record is None:
            return None
        for relative, _ in record.files:
            candidate = self.root / entry.id / relative
            if candidate.is_file():
                return candidate
        return None

    def projector_path(self, entry: ModelEntry) -> Path | None:
        """Return the bound ``mmproj``, or None when the entry is text-only."""
        if entry.mmproj:
            candidate = Path(entry.mmproj).expanduser()
            if candidate.is_file():
                return candidate
        record = self.record(entry.id)
        if record is None or not record.projector:
            return None
        candidate = self.root / entry.id / record.projector
        return candidate if candidate.is_file() else None

    def vision(self, entry: ModelEntry) -> bool:
        """Vision is a property of the bound projector, never of the entry's hopes."""
        return self.projector_path(entry) is not None

    def info(self, entry: ModelEntry) -> GGUFInfo | None:
        """Return the parsed header of the entry's model, when it is installed."""
        path = self.model_path(entry)
        if path is None:
            return None
        try:
            return parse_gguf(path, has_encoder=self.vision(entry))
        except ModelError:
            return None

    def partial_bytes(self, entry: ModelEntry) -> int:
        """Return how much of an interrupted download of ``entry`` is already on disk.

        A ``.part`` file is what the downloader resumes from, so this is the number the
        interface shows when it explains that an attempt is being continued instead of
        started over.
        """
        directory = self.root / entry.id
        if not directory.is_dir():
            return 0
        return sum(item.stat().st_size for item in directory.glob("*.part") if item.is_file())

    # ------------------------------------------------------------------- plan
    def plan(self, repo: str, *, prefer: str = "") -> RepoPlan:
        """Ask HuggingFace what installing ``repo`` would cost."""
        return self.client().resolve(repo, prefer=prefer)

    # ---------------------------------------------------------------- install
    def install(
        self,
        entry: ModelEntry,
        *,
        accept_license: bool = False,
        progress: Callable[[int, int], None] | None = None,
        prefer: str = "",
        plan: RepoPlan | None = None,
        cancel: Cancel | None = None,
    ) -> ModelRecord:
        """Download, verify and record one entry; refuses to start without consent."""
        if not accept_license:
            raise ModelError(
                f"installing {entry.id} downloads {entry.repo or entry.path} and is covered by "
                f"that model's licence ({entry.license or 'see its model card'}): pass "
                "--llamacpp-accept-license to confirm you read it"
            )
        if entry.path:
            source = Path(entry.path).expanduser()
            if not source.is_file():
                raise ModelError(f"the configured model file does not exist: {source}")
            return self._record_local(entry, source)
        if not entry.repo:
            raise ModelError(f"{entry.id} has neither a repository nor a file path")
        if cancel is not None and cancel():
            raise DownloadCancelled(f"{entry.id}: the download was cancelled")

        target = self.plan(entry.repo, prefer=prefer) if plan is None else plan
        needed = target.total_bytes
        free = shutil.disk_usage(_existing_ancestor(self.root)).free
        if needed and free < needed * 1.05:
            raise ModelError(
                f"{entry.id} needs {needed / MIB:.0f} MB and {free / MIB:.0f} MB are free in "
                f"{self.root}: nothing was downloaded"
            )
        directory = self.root / entry.id
        directory.mkdir(parents=True, exist_ok=True)
        files: list[tuple[str, int]] = []
        for item in target.files:
            # A file name can carry a space: the URL needs it encoded, the path must not.
            url = f"{self.client().base_url}/{target.repo}/resolve/main/{quote(item.path)}"
            destination = directory / item.path
            download(
                url,
                destination,
                expected_bytes=item.size,
                expected_sha256=item.sha256,
                streamer=self._streamer,
                progress=progress,
                cancel=cancel,
            )
            files.append((item.path, destination.stat().st_size))
        record = ModelRecord(
            id=entry.id,
            repo=target.repo,
            files=tuple(files),
            projector=target.projector.path if target.projector else "",
            context=entry.context,
            quant=_quant_from_name(target.shards[0].name) if target.shards else "",
            installed_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
        )
        self._remember(record)
        return record

    def _record_local(self, entry: ModelEntry, source: Path) -> ModelRecord:
        directory = self.root / entry.id
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / source.name
        if source.resolve() != destination.resolve():
            shutil.copyfile(source, destination)
        record = ModelRecord(
            id=entry.id,
            files=((source.name, destination.stat().st_size),),
            context=entry.context,
            quant=_quant_from_name(source.name),
            installed_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
        )
        self._remember(record)
        return record

    def _remember(self, record: ModelRecord) -> None:
        payload = _read_json(self.manifest_file)
        others = [
            table
            for table in (payload.get("entries") or [])
            if isinstance(table, dict) and table.get("id") != record.id
        ]
        others.append(
            {
                "id": record.id,
                "repo": record.repo,
                "files": [{"path": path, "bytes": size} for path, size in record.files],
                "projector": record.projector,
                "context": record.context,
                "quant": record.quant,
                "installed_at": record.installed_at,
            }
        )
        _write_json(self.manifest_file, {"entries": others})

    def remove(self, identifier: str, *, purge: bool = False) -> int:
        """Forget an entry; ``purge`` also deletes its weights. Returns MB freed."""
        record = self.record(identifier)
        freed = 0
        directory = self.root / identifier
        if purge and directory.is_dir():
            freed = int(
                sum(item.stat().st_size for item in directory.rglob("*") if item.is_file()) / MIB
            )
            shutil.rmtree(directory, ignore_errors=True)
        payload = _read_json(self.manifest_file)
        kept = [
            table
            for table in (payload.get("entries") or [])
            if isinstance(table, dict) and table.get("id") != identifier
        ]
        if record is not None or kept:
            _write_json(self.manifest_file, {"entries": kept})
        return freed

    # ----------------------------------------------------------------- status
    def status(self) -> dict[str, Any]:
        """Return what ``--llamacpp status`` and ``--doctor`` print about the models."""
        payload: dict[str, Any] = {
            "root": str(self.root),
            "entries": [],
            "installed": [],
            "vision": False,
            "ready": False,
            "reason": "",
        }
        records = self.records()
        payload["installed"] = [record.describe() for record in records]
        entries = list(self.entries())
        known = {item.id for item in entries}
        entries.extend(
            ModelEntry(id=record.id, repo=record.repo, context=record.context)
            for record in records
            if record.id not in known
        )
        for entry in entries:
            path = self.model_path(entry)
            detail: dict[str, Any] = {
                "id": entry.id,
                "repo": entry.repo,
                "installed": bool(path),
                "vision": self.vision(entry),
                "text_only": not self.vision(entry),
            }
            info = self.info(entry)  # a file that is not a GGUF is reported, not fatal
            if info is not None:
                projector = self.projector_path(entry)
                cost = estimate(
                    info,
                    context=entry.context,
                    projector_bytes=projector.stat().st_size if projector else 0,
                )
                detail |= {
                    "quant": info.quant,
                    "context": entry.context,
                    "layers": info.layers,
                    "estimate_mb": round(cost.total_mb),
                    "estimate": cost.describe(),
                    "model_card_context": info.context,
                }
            payload["entries"].append(detail)
        first = next((item for item in payload["entries"] if item["installed"]), None)
        if first is None:
            wanted = entries[0].repo if entries else ""
            payload["reason"] = (
                "no model is installed: add one with "
                f"`coachhud --llamacpp add {wanted or '<owner/name>'} "
                "--llamacpp-accept-license`"
            )
            return payload
        payload["ready"] = True
        payload["vision"] = bool(first["vision"])
        payload["active"] = first["id"]
        return payload


def _existing_ancestor(path: Path) -> Path:
    """Return the nearest directory that exists, for a disk-space question."""
    current = path
    while not current.exists() and current != current.parent:
        current = current.parent
    return current


def _quant_from_name(name: str) -> str:
    """Return the quant label a file name advertises, when it advertises one."""
    text = name.upper()
    for label in ("BF16", "Q8_0", "Q6_K", "Q5_K_M", "Q5_K_S", "Q4_K_M", "Q4_K_S", "Q4_0", "Q3_K_M"):
        if label in text:
            return label
    return ""


__all__ = [
    "BUFFERS_MB",
    "DEFAULT_CONTEXT",
    "DEFAULT_ENTRY",
    "DEFAULT_MODEL_REPO",
    "VISION_SUGGESTIONS",
    "DownloadCancelled",
    "GGUFInfo",
    "HfFile",
    "HfModel",
    "HuggingFaceClient",
    "ModelEntry",
    "ModelError",
    "ModelManager",
    "ModelRecord",
    "RepoPlan",
    "choose_shards",
    "default_entry",
    "download",
    "estimate",
    "gguf_sibling",
    "human_size",
    "parse_gguf",
    "repo_key",
    "slug_of",
    "validate_models",
    "vision_suggestions",
]
