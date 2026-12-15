"""What llama.cpp publishes, and which asset this machine should take.

The build table in :mod:`coachhud.llamacpp.binary` knows one asset name per platform
and backend, which is a guess written into the source. The release itself is the
authority: its GitHub API entry lists every asset, its size and — since the releases
publish them — the SHA256 of each file. This module reads that list, picks the asset
that matches the machine, and hands back the digest to verify the download against.

Nothing here runs a download or touches the disk: it is the decision, and
``BinaryManager.install_from_release`` is the action.
"""

from __future__ import annotations

import json
import os
import platform as platform_module
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

#: Where the release metadata lives. The tag is the only variable.
RELEASE_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/{tag}"

#: The token the GitHub token is read from, when the user has one: it only raises the
#: rate limit, and it is never stored, never logged.
TOKEN_ENV = "GITHUB_TOKEN"

#: Backends spelled as the asset names spell them.
BACKEND_TOKENS = {
    "cuda": "cuda",
    "vulkan": "vulkan",
    "rocm": "rocm",
    "metal": "macos",
    "openvino": "openvino",
    "sycl": "sycl",
}

_X64 = {"x86_64", "amd64", "x64"}
_ARM64 = {"arm64", "aarch64"}


class ReleaseError(RuntimeError):
    """The release could not be read, or holds no asset for this machine."""


@dataclass(frozen=True)
class ReleaseAsset:
    """One file attached to a release, with the digest the download must match."""

    name: str
    size: int
    sha256: str
    url: str

    @property
    def megabytes(self) -> float:
        return self.size / (1024 * 1024)

    def describe(self) -> str:
        return f"{self.name} ({self.megabytes:.0f} MB, sha256 {self.sha256[:12]}…)"


Fetch = Callable[[str], Mapping[str, Any]]


def _http_json(url: str) -> Mapping[str, Any]:
    """Read one GitHub API document."""
    import httpx

    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get(TOKEN_ENV, "")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    response = httpx.get(url, headers=headers, timeout=30, follow_redirects=True)
    if response.status_code == 404:
        raise ReleaseError(f"{url} does not exist: the pinned release tag is wrong")
    response.raise_for_status()
    return response.json()


def parse_release(payload: Mapping[str, Any]) -> tuple[ReleaseAsset, ...]:
    """Return every server archive a release publishes, in the order it lists them."""
    assets: list[ReleaseAsset] = []
    for item in payload.get("assets") or []:
        if not isinstance(item, Mapping):
            continue
        name = str(item.get("name", ""))
        # The CUDA runtime ships as ``cudart-…`` and is part of a CUDA install: the server
        # archive is built against it but does not contain it, so dropping it here would
        # leave a CUDA build that silently finds no device.
        if not name.startswith(("llama-", "cudart-")):
            continue
        if name.endswith("-ui.tar.gz") or "xcframework" in name:
            continue
        digest = str(item.get("digest", "") or "")
        if not digest.startswith("sha256:"):
            continue  # a file without a published digest is never installed silently
        assets.append(
            ReleaseAsset(
                name=name,
                size=int(item.get("size", 0) or 0),
                sha256=digest.removeprefix("sha256:"),
                url=str(item.get("browser_download_url", "") or ""),
            )
        )
    return tuple(assets)


def list_assets(tag: str, *, fetch: Fetch | None = None) -> tuple[ReleaseAsset, ...]:
    """Return the assets of ``tag``; ``fetch`` is the seam the tests use."""
    reader = fetch or _http_json
    payload = reader(RELEASE_API.format(tag=tag))
    return parse_release(payload)


def _arch_of(machine: str) -> str:
    value = machine.casefold()
    if value in _X64:
        return "x64"
    if value in _ARM64:
        return "arm64"
    raise ReleaseError(
        f"llama.cpp publishes no build for {machine}: use llamacpp.binary_mode = external"
    )


def _platform_token(platform: str) -> str:
    return {"windows": "-win-", "linux": "-ubuntu-", "macos": "-macos-"}.get(
        platform, f"-{platform}-"
    )


def choice_for(
    assets: tuple[ReleaseAsset, ...],
    *,
    platform: str,
    backend: str = "auto",
    machine: str | None = None,
    system: str | None = None,
) -> ReleaseAsset:
    """Return the one asset this machine and backend should download.

    ``auto`` takes Vulkan when the release has it (the backend that works on every
    vendor), then the CPU build, which always exists. An unknown backend is the CPU
    build, never an error: a machine without a driver still has to work.
    """
    from coachhud.llamacpp.binary import platform_key

    key = platform or platform_key(system)
    arch = _arch_of(machine or platform_module.machine())
    token = _platform_token(key)
    wanted = (backend or "auto").strip().lower()
    candidates = [
        asset
        for asset in assets
        if token in asset.name and f"-{arch}" in asset.name and "cudart" not in asset.name
    ]
    if not candidates:
        raise ReleaseError(f"this release publishes no {key} {arch} build")

    def extension_rank(asset: ReleaseAsset) -> int:
        return 0 if asset.name.endswith(".zip") else 1

    if wanted == "auto":
        order = ("vulkan", "cpu")
    elif wanted in BACKEND_TOKENS and wanted != "metal":
        order = (BACKEND_TOKENS[wanted], "cpu")
    else:
        order = ("cpu",)
    for name in order:
        if name == "cpu":
            hits = [
                asset
                for asset in candidates
                if not re.search(r"-(cuda|vulkan|rocm|metal|openvino|sycl)", asset.name)
            ]
        else:
            hits = [asset for asset in candidates if f"-{name}-" in asset.name]
        if hits:
            return sorted(hits, key=extension_rank)[0]
    raise ReleaseError(
        "no usable server archive in this release: " + ", ".join(asset.name for asset in candidates)
    )


def cudart_for(
    assets: tuple[ReleaseAsset, ...], server: ReleaseAsset, *, machine: str = ""
) -> ReleaseAsset | None:
    """Return the CUDA runtime archive the server build needs, when the release ships one.

    A ``llama-…-cuda-12.4-x64`` archive is built against CUDA but does not carry its
    runtime: without ``cublas``/``cudart`` next to it, ``llama-server`` starts, finds no
    device and runs on the CPU — which looks like "the GPU is used" until you read the
    device list. The release publishes the matching ``cudart-…-cuda-12.4-x64`` file, and
    this is what pairs the two: same CUDA version token, same platform, same architecture,
    and the tag is left out because that asset name does not carry one.
    """
    lowered = server.name.casefold()
    token = re.search(r"cuda-\d+(?:\.\d+)*", lowered)
    if token is None:
        return None
    platform_token = next(
        (marker for marker in ("-win-", "-ubuntu-", "-macos-") if marker in lowered), ""
    )
    arch = _arch_of(machine or platform_module.machine())
    for candidate in assets:
        name = candidate.name.casefold()
        if not name.startswith("cudart-"):
            continue
        if token.group(0) not in name or f"-{arch}" not in name:
            continue
        if platform_token and platform_token not in name:
            continue
        return candidate
    return None


def backend_of(asset_name: str, platform: str = "") -> str:
    """Return the backend an asset is built for; an asset without a token is the CPU one.

    ``choice_for`` decides by name, and its answer is the only trustworthy one: a release
    may rename, add or drop a backend, and the archive that was actually downloaded is what
    the installed build has to be called. Labelling it from a guess instead is how a Vulkan
    download ends up in a directory called ``…-windows-cpu``.
    """
    name = asset_name.casefold()
    for backend, token in sorted(BACKEND_TOKENS.items(), key=lambda item: -len(item[1])):
        if f"-{token}-" in name:
            return backend
    if (platform or "").casefold() == "macos":
        # macOS has one published server build and it is Metal: no token to read.
        return "metal"
    return "cpu"


def json_dumps(payload: Mapping[str, Any]) -> str:  # pragma: no cover - debugging aid
    return json.dumps(payload, indent=2, sort_keys=True)


__all__ = [
    "BACKEND_TOKENS",
    "RELEASE_API",
    "TOKEN_ENV",
    "ReleaseAsset",
    "ReleaseError",
    "backend_of",
    "choice_for",
    "cudart_for",
    "list_assets",
    "parse_release",
]
