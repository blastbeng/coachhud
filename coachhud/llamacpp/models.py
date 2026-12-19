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
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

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
    #: Set when the source is a local GGUF file rather than a repository: the file to copy
    #: and, when one sits beside it, its projector.
    local_path: str = ""
    local_projector: str = ""
    #: Set when the source is a direct GGUF URL rather than a repository: the URL to fetch.
    url: str = ""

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
    def local_file(self) -> bool:
        return bool(self.local_path)

    @property
    def redirected(self) -> bool:
        return bool(self.origin) and self.origin != self.repo

    @property
    def revision(self) -> str:
        """Return a content revision: the fingerprint of every file in the plan.

        HuggingFace publishes a SHA256 for each large file (``lfs.oid``), which is what a
        change check can compare without downloading anything. Small files without an LFS
        digest fall back to their name and size. Hashing the whole selection gives one
        stable revision string regardless of how many shards the quant has.
        """
        digest = hashlib.sha256()
        for item in sorted(self.files, key=lambda entry: entry.path):
            digest.update(f"{item.path}\0{item.size}\0{item.sha256}\n".encode("utf-8", "replace"))
        return digest.hexdigest()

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


def quant_group(path: str) -> str:
    """Return the group a GGUF path belongs to, with any shard suffix dropped.

    Multi-part quants publish ``Q5_K_M/model-00001-of-00002.gguf`` and its siblings;
    the group name ``Q5_K_M/model`` is what identifies the quantisation whether the
    user typed ``Q5_K_M``, picked a shard path or configured a full file name.
    """
    return _SHARD.sub("", path.strip().replace("\\", "/"))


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
        base = quant_group(item.path)
        groups.setdefault(base, []).append(item)
    wanted = quant_group(prefer).casefold()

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
    text = repo.strip().rstrip("/").rsplit("/", 1)[-1].casefold()
    if text.endswith(".gguf"):
        text = text[: -len(".gguf")]
    if text.endswith("-gguf"):
        text = text[: -len("-gguf")]
    return text.replace(" ", "-")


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


# --------------------------------------------------------------------- sources
#: Hosts whose repository URLs resolve to a HuggingFace repository id.
HF_HOSTS = frozenset({"huggingface.co", "www.huggingface.co", "hf.co"})


@dataclass(frozen=True)
class ModelSource:
    """What the user typed to name a model: a repository, a URL or a local file path."""

    kind: str  # repo | url | path
    value: str


def url_filename(url: str) -> str:
    """Return the file name a direct URL points at, without its query string."""
    text = url.strip()
    if text.casefold().startswith("file://"):
        # A ``file://`` URL names a file on disk; on Windows it reads ``file://C:\dir\a.gguf``
        # and ``urlsplit`` would put the whole drive path in the netloc, leaving no path.
        tail = unquote(text[len("file://") :]).split("?", 1)[0].split("#", 1)[0]
        return tail.replace("\\", "/").rsplit("/", 1)[-1]
    return unquote(urlsplit(text).path).rsplit("/", 1)[-1]


def repo_from_url(url: str) -> str:
    """Return the repository id a HuggingFace URL names, or ``""`` when it is not one.

    Both a repository link and a file link resolve to the repository, because the tree API
    is what knows every file, its published digest and whether an ``mmproj`` ships beside
    the weights: a paste from the browser goes through the same check as a search hit.
    """
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https"):
        return ""
    if (parts.hostname or "").casefold() not in HF_HOSTS:
        return ""
    segments = [segment for segment in parts.path.split("/") if segment]
    if len(segments) < 2:
        return ""
    owner = unquote(segments[0]).strip()
    name = unquote(segments[1]).strip().removesuffix(".git")
    if not owner or not name:
        return ""
    return f"{owner}/{name}"


def parse_source(text: str) -> ModelSource:
    """Classify one user-typed model source: manual repository id, URL or file path.

    The forms are the ones the brief names. A HuggingFace link is reduced to its
    repository id so the tree API can plan it; any other link is a direct GGUF download;
    a path that exists, starts like a path or ends in ``.gguf`` is a local file; anything
    left must look like an ``owner/name`` repository.
    """
    raw = text.strip()
    if not raw:
        raise ModelError("enter a repository, a URL or a .gguf file path")
    if raw.startswith("file://"):
        path = Path(unquote(raw.removeprefix("file://"))).expanduser()
        return ModelSource("path", str(path))
    if raw.startswith(("http://", "https://")):
        repo = repo_from_url(raw)
        if repo:
            return ModelSource("repo", repo)
        if not url_filename(raw).casefold().endswith(".gguf"):
            raise ModelError("a direct URL must point to a .gguf file")
        return ModelSource("url", raw)
    expanded = Path(raw).expanduser()
    windows_path = len(raw) > 2 and raw[1] == ":" and raw[2] in "\\/"
    if (
        raw.startswith(("~", "/", "./", "../"))
        or windows_path
        or expanded.exists()
        or raw.casefold().endswith(".gguf")
    ):
        return ModelSource("path", str(expanded))
    parts = raw.split("/")
    if len(parts) == 2 and all(part.strip() and " " not in part for part in parts):
        return ModelSource("repo", raw)
    raise ModelError(
        "enter an owner/name repository, an https:// URL to a .gguf file, "
        "or the path of a .gguf file"
    )


def sibling_projector(model: Path) -> Path | None:
    """Return an ``mmproj`` GGUF sitting next to a local model file, when there is one."""
    for candidate in sorted(model.parent.glob("*.gguf")):
        if candidate.resolve() == model.resolve() or not candidate.is_file():
            continue
        if "mmproj" in candidate.name.casefold():
            return candidate
    return None


def local_plan(path: str) -> RepoPlan:
    """Plan a local GGUF file: its size and the projector next to it, if any."""
    source = Path(path).expanduser()
    if source.is_dir():
        raise ModelError(f"{source} is a directory: choose a .gguf file, or a repository")
    if not source.is_file():
        raise ModelError(f"the model file does not exist: {source}")
    if not source.name.casefold().endswith(".gguf"):
        raise ModelError(f"{source.name} is not a .gguf file: llama.cpp loads GGUF only")
    projector = sibling_projector(source)
    return RepoPlan(
        repo=source.name,
        shards=(HfFile(path=source.name, size=source.stat().st_size),),
        projector=(
            HfFile(path=projector.name, size=projector.stat().st_size) if projector else None
        ),
        local_path=str(source),
        local_projector=str(projector) if projector else "",
    )


def url_plan(url: str) -> RepoPlan:
    """Plan a direct GGUF URL: the filename is known, the size and projector are not."""
    name = url_filename(url)
    if not name:
        raise ModelError("the URL does not name a file")
    return RepoPlan(repo=name, shards=(HfFile(path=name),), url=url)


# --------------------------------------------------------------------- download
Streamer = Callable[[str, int], Iterator[bytes]]
#: Asked between chunks: True means stop now and leave no ``.part`` behind.
Cancel = Callable[[], bool]
#: Returns the byte size a URL announces before the transfer, or 0 when it announces none.
SizeProbe = Callable[[str], int]


def probe_url_size(url: str) -> int:
    """Return the size a URL announces before the download: a stat or a HEAD request."""
    if url.startswith("file://"):
        source = Path(unquote(url.removeprefix("file://")))
        return source.stat().st_size if source.is_file() else 0
    import httpx

    try:
        with httpx.Client(timeout=15, follow_redirects=True) as client:
            response = client.head(url)
            response.raise_for_status()
            return int(response.headers.get("content-length") or 0)
    except (httpx.HTTPError, ValueError):
        # A server without HEAD or without Content-Length still serves the file: the size is
        # unknown, not a reason to refuse the download.
        return 0


def sha256_file(path: Path) -> str:
    """Return the hex SHA256 of a file on disk, read in blocks."""
    hasher = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(4 * MIB), b""):
            hasher.update(block)
    return hasher.hexdigest()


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
#: The process priorities the pinned llama.cpp build accepts for ``--prio``, in the
#: order the picker shows them: low(-1), normal(0), medium(1), high(2), realtime(3).
PRIORITY_VALUES: dict[str, int] = {
    "low": -1,
    "normal": 0,
    "medium": 1,
    "high": 2,
    "realtime": 3,
}


@dataclass(frozen=True)
class ModelEntry:
    """One launchable model, with every parameter that matters visible here."""

    id: str
    repo: str = ""
    filename: str = ""
    mmproj: str = ""
    path: str = ""
    url: str = ""
    context: int = DEFAULT_CONTEXT
    gpu_layers: int = -1
    threads: int = 0
    batch: int = 512
    flash_attn: bool = False
    chat_template: str = ""
    jinja: bool = False
    priority: str = "normal"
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
        (``on``/``off``/``auto``) instead of a bare switch. ``--jinja`` comes before
        ``--chat-template`` because the build only accepts a custom Jinja template once
        the Jinja engine is enabled, and the default priority emits no flag at all.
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
        if self.jinja:
            argv += ["--jinja"]
        if self.chat_template:
            argv += ["--chat-template", self.chat_template]
        argv += ["--temp", f"{self.temp:g}", "--top-p", f"{self.top_p:g}"]
        if self.top_k > 0:
            argv += ["--top-k", str(int(self.top_k))]
        if self.min_p > 0:
            argv += ["--min-p", f"{self.min_p:g}"]
        if projector:
            argv += ["--mmproj", projector]
        priority = PRIORITY_VALUES.get(self.priority)
        if priority is not None and priority != PRIORITY_VALUES["normal"]:
            argv += ["--prio", str(priority)]
        argv += [str(arg) for arg in self.extra_args]
        return argv

    def to_table(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"id": self.id}
        for name in (
            "repo",
            "filename",
            "mmproj",
            "path",
            "url",
            "context",
            "gpu_layers",
            "threads",
            "batch",
            "chat_template",
            "temp",
            "top_p",
            "top_k",
            "min_p",
            "idle_unload_s",
            "license",
        ):
            value = getattr(self, name)
            # The sampling defaults are written even when they are zero: a temperature of
            # zero is a choice (greedy), not an empty field, and omitting it would read
            # back as the default 0.7 on the next launch.
            if value not in ("", 0) or name in {
                "context",
                "gpu_layers",
                "batch",
                "temp",
                "top_p",
                "top_k",
                "min_p",
            }:
                payload[name] = value
        if self.flash_attn:
            payload["flash_attn"] = True
        if self.jinja:
            payload["jinja"] = True
        if self.priority != "normal":
            payload["priority"] = self.priority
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
            url=str(table.get("url", "") or "").strip(),
            context=int(
                table.get("context", DEFAULT_CONTEXT)
                if table.get("context") is not None
                else DEFAULT_CONTEXT
            ),
            gpu_layers=int(
                table.get("gpu_layers", -1) if table.get("gpu_layers") is not None else -1
            ),
            threads=int(table.get("threads", 0) if table.get("threads") is not None else 0),
            batch=int(table.get("batch", 512) if table.get("batch") is not None else 512),
            flash_attn=bool(table.get("flash_attn", False)),
            chat_template=str(table.get("chat_template", "") or ""),
            jinja=bool(table.get("jinja", False)),
            priority=str(table.get("priority", "normal") or "normal").strip().lower(),
            temp=float(table.get("temp", 0.7) if table.get("temp") is not None else 0.7),
            top_p=float(table.get("top_p", 0.95) if table.get("top_p") is not None else 0.95),
            top_k=int(table.get("top_k", 40) if table.get("top_k") is not None else 40),
            min_p=float(table.get("min_p", 0.05) if table.get("min_p") is not None else 0.05),
            idle_unload_s=int(
                table.get("idle_unload_s", 0) if table.get("idle_unload_s") is not None else 0
            ),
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
            and not str(table.get("url", "") or "").strip()
        ):
            problems.append(f"{path}: either repo, path or url is required")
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
        if "chat_template" in table and not isinstance(table["chat_template"], str):
            problems.append(f"{path}: chat_template must be a string")
        if "jinja" in table and not isinstance(table["jinja"], bool):
            problems.append(f"{path}: jinja must be a boolean")
        if "priority" in table:
            priority = table["priority"]
            if not isinstance(priority, str) or priority.strip().lower() not in PRIORITY_VALUES:
                allowed = ", ".join(PRIORITY_VALUES)
                problems.append(f"{path}: priority must be one of {allowed}")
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
    #: SHA256 the repository published for each file at install time, when it had one.
    digests: tuple[tuple[str, str], ...] = ()
    #: Content revision of the file set the install resolved (see :attr:`RepoPlan.revision`).
    revision: str = ""
    projector: str = ""
    context: int = DEFAULT_CONTEXT
    quant: str = ""
    installed_at: str = ""

    @property
    def total_bytes(self) -> int:
        return sum(size for _, size in self.files)

    def digest(self, path: str) -> str:
        """Return the recorded SHA256 of one installed file, or an empty string."""
        return dict(self.digests).get(path, "")

    def describe(self) -> str:
        detail = f"{self.id}"
        if self.repo:
            detail += f" from {self.repo}"
        if self.quant:
            detail += f", {self.quant}"
        detail += f", {len(self.files)} file(s), {self.total_bytes / MIB:.0f} MB"
        detail += ", vision" if self.projector else ", text-only"
        return detail


@dataclass(frozen=True)
class ModelUpdate:
    """What one read-only model update check found, without touching the weights."""

    id: str
    state: str = ""
    installed: str = ""
    offered: str = ""
    size: int = 0
    files: tuple[str, ...] = ()
    reason: str = ""

    @property
    def due(self) -> bool:
        return self.state == "available"

    def describe(self) -> str:
        if self.state == "available":
            old = self.installed[:12] or "unknown"
            new = self.offered[:12] or "unknown"
            return (
                f"{self.id}: update available ({human_size(self.size)} to download, {old} -> {new})"
            )
        if self.state == "current":
            return f"{self.id}: current ({self.installed[:12] or 'same files'})"
        if self.state == "local":
            return f"{self.id}: installed from a file path, there is no repository to check"
        if self.state == "not-installed":
            return f"{self.id}: not installed"
        if self.state == "error":
            return f"{self.id}: update check failed: {self.reason}"
        return f"{self.id}: {self.state or 'unknown'}"


class ModelManager:
    """Own the weights under ``<data>/models`` and the manifest beside them."""

    def __init__(
        self,
        config: Config,
        root: Path | None = None,
        *,
        client: HuggingFaceClient | None = None,
        streamer: Streamer | None = None,
        probe: SizeProbe | None = None,
    ) -> None:
        self.config = config
        self._root = root
        self._client = client
        self._streamer = streamer
        self._probe = probe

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

    def probe_size(self, url: str) -> int:
        """Return the byte size a direct URL announces, or 0 when the source has none."""
        if self._probe is not None:
            return self._probe(url)
        return probe_url_size(url)

    # ----------------------------------------------------------------- entries
    def entries(self) -> tuple[ModelEntry, ...]:
        """Return the configured entries, with the shipped default when none is set."""
        tables = self.config.get("llamacpp.models") or []
        entries = tuple(ModelEntry.from_table(table) for table in tables if isinstance(table, dict))
        if entries:
            return entries
        return (default_entry(),)

    def _configured_prefer(self, identifier: str) -> str:
        """Return the quantisation preference configured for one entry, when it has one."""
        for entry in self.entries():
            if entry.id == identifier and entry.filename:
                return entry.filename.strip()
        return ""

    @staticmethod
    def _plan_matches_prefer(plan: RepoPlan, prefer: str) -> bool:
        wanted = quant_group(prefer).casefold()
        return not wanted or any(
            wanted in shard.path.casefold() or wanted in quant_group(shard.path).casefold()
            for shard in plan.shards
        )

    def save_entry(self, entry: ModelEntry) -> None:
        """Persist one entry in ``llamacpp.models``: replace the same id, else append.

        This is the write path behind the per-model settings in the Local model page: a
        user changes the context or the sampling values of a row and the table is written
        into the configuration immediately, validated the same way the config gate
        validates it. The entries table is a ``table_list`` in the schema, so ``Config.set``
        refuses it by design and the manager owns the write.
        """
        tables = [
            dict(table)
            for table in (self.config.get("llamacpp.models") or [])
            if isinstance(table, dict)
        ]
        payload = entry.to_table()
        for index, table in enumerate(tables):
            if str(table.get("id", "")).strip() == entry.id:
                tables[index] = payload
                break
        else:
            tables.append(payload)
        problems = validate_models(tables)
        if problems:
            raise ModelError("; ".join(problems))
        self.config.section("llamacpp")["models"] = tables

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
            file_tables = [
                item
                for item in (table.get("files") or [])
                if isinstance(item, dict) and item.get("path")
            ]
            files = tuple(
                (str(item.get("path", "")), int(item.get("bytes", 0) or 0)) for item in file_tables
            )
            digests = tuple(
                (str(item.get("path", "")), str(item.get("sha256", "") or ""))
                for item in file_tables
                if item.get("sha256")
            )
            found.append(
                ModelRecord(
                    id=str(table["id"]),
                    repo=str(table.get("repo", "") or ""),
                    files=files,
                    digests=digests,
                    revision=str(table.get("revision", "") or ""),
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

    def plan_source(self, source: str, *, prefer: str = "") -> RepoPlan:
        """Plan any user-supplied model source: repository id, HuggingFace link, URL or path."""
        parsed = parse_source(source)
        if parsed.kind == "repo":
            return self.plan(parsed.value, prefer=prefer)
        if parsed.kind == "path":
            return local_plan(parsed.value)
        return url_plan(parsed.value)

    def _previous_dir(self, identifier: str) -> Path:
        return self.root / f"{identifier}.previous"

    def has_previous(self, identifier: str) -> bool:
        """Return True when the weights replaced by the last update are still on disk."""
        directory = self._previous_dir(identifier)
        return directory.is_dir() and any(item.is_file() for item in directory.rglob("*"))

    def previous_bytes(self, identifier: str) -> int:
        """Return how many bytes the kept previous weights occupy."""
        directory = self._previous_dir(identifier)
        if not directory.is_dir():
            return 0
        return sum(item.stat().st_size for item in directory.rglob("*") if item.is_file())

    def discard_previous(self, identifier: str) -> int:
        """Delete the weights replaced by the last update; returns the MB freed.

        This is the explicit confirmation the update contract asks for: an update keeps
        the old files beside the new ones until the user asks for them to go.
        """
        directory = self._previous_dir(identifier)
        if not directory.is_dir():
            return 0
        freed = int(self.previous_bytes(identifier) / MIB)
        shutil.rmtree(directory, ignore_errors=True)
        return freed

    # ---------------------------------------------------------------- updates
    @staticmethod
    def _record_signature(record: ModelRecord) -> set[tuple[str, int, str]]:
        return {(path, size, record.digest(path)) for path, size in record.files}

    @staticmethod
    def _plan_signature(plan: RepoPlan) -> set[tuple[str, int, str]]:
        return {(item.path, item.size, item.sha256) for item in plan.files}

    def _same_build(self, record: ModelRecord, plan: RepoPlan) -> bool:
        if record.revision and record.revision == plan.revision:
            return True
        if record.digests:
            return self._record_signature(record) == self._plan_signature(plan)
        # A manifest written before digests were recorded still answers the question the
        # cheap way: the same file names and sizes mean the same build.
        return {(path, size) for path, size in record.files} == {
            (item.path, item.size) for item in plan.files
        }

    def _changed_files(self, record: ModelRecord, plan: RepoPlan) -> tuple[str, ...]:
        installed = {(path, size, record.digest(path)) for path, size in record.files}
        offered = self._plan_signature(plan)
        changed = {item[0] for item in installed ^ offered}
        # A changed digest with the same name shows up above; keep the order HF returned.
        return tuple(item.path for item in plan.files if item.path in changed)

    def check_update(self, identifier: str) -> ModelUpdate:
        """Ask the repository whether it publishes a newer build than the installed one.

        Read-only: one metadata request, no download, no write. Every outcome — current,
        available, a local file with nothing to compare, a repository that cannot be read —
        is a state in the returned value rather than an exception.
        """
        record = self.record(identifier)
        if record is None:
            return ModelUpdate(
                id=identifier, state="not-installed", reason=f"{identifier} is not installed"
            )
        if not record.repo:
            return ModelUpdate(id=identifier, state="local", installed=record.revision)
        try:
            plan = self.plan(record.repo, prefer=self._configured_prefer(identifier))
        except Exception as exc:  # a feed that cannot be read is reported, never raised
            return ModelUpdate(
                id=identifier, state="error", installed=record.revision, reason=str(exc)
            )
        if self._same_build(record, plan):
            return ModelUpdate(
                id=identifier,
                state="current",
                installed=record.revision,
                offered=plan.revision,
            )
        return ModelUpdate(
            id=identifier,
            state="available",
            installed=record.revision,
            offered=plan.revision,
            size=plan.total_bytes,
            files=self._changed_files(record, plan),
        )

    def check_updates(self) -> tuple[ModelUpdate, ...]:
        """Run :meth:`check_update` for every installed entry."""
        return tuple(self.check_update(record.id) for record in self.records())

    def upgrade(
        self,
        identifier: str,
        *,
        accept_license: bool = False,
        progress: Callable[[int, int], None] | None = None,
        cancel: Cancel | None = None,
    ) -> ModelRecord:
        """Download a newer build beside the installed one and switch once it verifies.

        The old weights move to ``<id>.previous`` only after every new file is downloaded
        and checked, so a cancelled or corrupt update leaves the working model exactly as it
        was. They stay there until :meth:`discard_previous` is called: removing them is an
        explicit act, never a side effect of updating.
        """
        record = self.record(identifier)
        if record is None:
            raise ModelError(f"{identifier} is not installed: add it first with --llamacpp add")
        if not accept_license:
            raise ModelError(
                f"updating {identifier} downloads {record.repo or 'new files'} and is covered "
                f"by that model's licence ({record.repo or 'see its model card'}): pass "
                "--llamacpp-accept-license to confirm you read it"
            )
        if not record.repo:
            raise ModelError(
                f"{identifier} was installed from a file path: there is no repository to update"
            )
        previous = self._previous_dir(identifier)
        if previous.exists():
            raise ModelError(
                f"the previous files of {identifier} are still on disk: remove them first "
                f"with `coachhud --llamacpp models cleanup {identifier}`"
            )
        update = self.check_update(identifier)
        if update.state == "current":
            raise ModelError(
                f"{identifier} is already current ({update.installed[:12] or 'same files'})"
            )
        if update.state != "available":
            raise ModelError(
                f"cannot update {identifier}: {update.reason or update.state or 'check failed'}"
            )
        target = self.plan(record.repo, prefer=self._configured_prefer(identifier))
        needed = target.total_bytes
        free = shutil.disk_usage(_existing_ancestor(self.root)).free
        if needed and free < needed * 1.05:
            raise ModelError(
                f"{identifier} needs {needed / MIB:.0f} MB and {free / MIB:.0f} MB are free in "
                f"{self.root}: nothing was replaced"
            )
        self.root.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f".{identifier}.staging-", dir=self.root))
        try:
            files: list[tuple[str, int]] = []
            digests: list[tuple[str, str]] = []
            for item in target.files:
                url = f"{self.client().base_url}/{target.repo}/resolve/main/{quote(item.path)}"
                destination = staging / item.path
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
                if item.sha256:
                    digests.append((item.path, item.sha256))
            new_record = ModelRecord(
                id=identifier,
                repo=target.repo,
                files=tuple(files),
                digests=tuple(digests),
                revision=target.revision,
                projector=target.projector.path if target.projector else "",
                context=record.context,
                quant=_quant_from_name(quant_group(target.shards[0].path)) if target.shards else "",
                installed_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
            )
            current_dir = self.root / identifier
            if current_dir.exists():
                current_dir.rename(previous)
            try:
                staging.rename(current_dir)
            except OSError:
                # Put the working model back if the switch itself cannot complete.
                if previous.exists() and not current_dir.exists():
                    previous.rename(current_dir)
                raise
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
        self._remember(new_record)
        return new_record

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
                f"installing {entry.id} downloads {entry.repo or entry.url or entry.path} and is covered by "
                f"that model's licence ({entry.license or 'see its model card'}): pass "
                "--llamacpp-accept-license to confirm you read it"
            )
        if entry.path:
            source = Path(entry.path).expanduser()
            if not source.is_file():
                raise ModelError(f"the configured model file does not exist: {source}")
            return self._record_local(entry, source)
        if entry.url:
            return self._install_url(entry, progress=progress, cancel=cancel)
        if not entry.repo:
            raise ModelError(f"{entry.id} has neither a repository, a URL nor a file path")
        if cancel is not None and cancel():
            raise DownloadCancelled(f"{entry.id}: the download was cancelled")

        preferred = prefer or entry.filename.strip()
        target = self.plan(entry.repo, prefer=preferred) if plan is None else plan
        if plan is not None and not self._plan_matches_prefer(plan, preferred):
            # The configured or chosen quantisation wins over a plan made without it.
            target = self.plan(entry.repo, prefer=preferred)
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
        digests: list[tuple[str, str]] = []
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
            if item.sha256:
                digests.append((item.path, item.sha256))
        record = ModelRecord(
            id=entry.id,
            repo=target.repo,
            files=tuple(files),
            digests=tuple(digests),
            revision=target.revision,
            projector=target.projector.path if target.projector else "",
            context=entry.context,
            quant=_quant_from_name(quant_group(target.shards[0].path)) if target.shards else "",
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
        projector = self._copy_projector(entry, directory)
        record = ModelRecord(
            id=entry.id,
            files=((source.name, destination.stat().st_size),),
            digests=((source.name, sha256_file(destination)),),
            projector=projector,
            context=entry.context,
            quant=_quant_from_name(source.name),
            installed_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
        )
        self._remember(record)
        return record

    def _install_url(
        self,
        entry: ModelEntry,
        *,
        progress: Callable[[int, int], None] | None = None,
        cancel: Cancel | None = None,
    ) -> ModelRecord:
        """Download one direct GGUF URL into the entry directory, with any bound projector."""
        name = url_filename(entry.url)
        if not name.casefold().endswith(".gguf"):
            raise ModelError(f"{entry.url} does not point to a .gguf file")
        if cancel is not None and cancel():
            raise DownloadCancelled(f"{entry.id}: the download was cancelled")
        # A direct URL publishes no HuggingFace metadata, so the size comes from the source
        # itself (a HEAD for HTTP, a stat for file://): the disk check and the size
        # verification both use it, and an unknown size leaves the transfer unverified.
        needed = self.probe_size(entry.url)
        free = shutil.disk_usage(_existing_ancestor(self.root)).free
        if needed and free < needed * 1.05:
            raise ModelError(
                f"{entry.id} needs {needed / MIB:.0f} MB and {free / MIB:.0f} MB are free in "
                f"{self.root}: nothing was downloaded"
            )
        directory = self.root / entry.id
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / name
        download(
            entry.url,
            destination,
            expected_bytes=needed,
            streamer=self._streamer,
            progress=progress,
            cancel=cancel,
        )
        projector = self._copy_projector(entry, directory)
        record = ModelRecord(
            id=entry.id,
            files=((name, destination.stat().st_size),),
            digests=((name, sha256_file(destination)),),
            projector=projector,
            context=entry.context,
            quant=_quant_from_name(name),
            installed_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
        )
        self._remember(record)
        return record

    @staticmethod
    def _copy_projector(entry: ModelEntry, directory: Path) -> str:
        """Copy a bound local projector beside the weights and return its relative name."""
        if not entry.mmproj:
            return ""
        source = Path(entry.mmproj).expanduser()
        if not source.is_file():
            raise ModelError(f"the bound projector file does not exist: {source}")
        destination = directory / source.name
        if source.resolve() != destination.resolve():
            shutil.copyfile(source, destination)
        return source.name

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
                "files": [
                    {"path": path, "bytes": size, "sha256": record.digest(path)}
                    for path, size in record.files
                ],
                "revision": record.revision,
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
        if purge:
            freed += self.discard_previous(identifier)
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
    "ModelSource",
    "ModelUpdate",
    "RepoPlan",
    "choose_shards",
    "default_entry",
    "download",
    "estimate",
    "gguf_sibling",
    "human_size",
    "local_plan",
    "parse_gguf",
    "parse_source",
    "quant_group",
    "repo_from_url",
    "repo_key",
    "sibling_projector",
    "slug_of",
    "url_filename",
    "url_plan",
    "validate_models",
    "vision_suggestions",
]
