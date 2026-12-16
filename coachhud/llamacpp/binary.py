"""The ``llama-server`` binary manager: pinned builds, verified installs, rollback.

Weights and binaries are never shipped in the release archive: the first use
downloads them, with explicit consent. What ships here is the *knowledge* of what to
download — one table, one asset name per platform and backend, and the SHA256 the
build must have — and the procedure that installs it without ever overwriting a
running tree:

    verify the archive
        -> extract into ``<root>/bin/<build-id>.partial-<pid>``
        -> rename to ``<root>/bin/<build-id>``      (atomic on one filesystem)
        -> write ``current.json`` through a temporary file + replace

``previous.json`` keeps the build that was current before the switch, so one command
rolls back to it. ``external`` mode points at a user-provided binary and skips all of
this, which is what someone who already builds llama.cpp wants.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform as platform_module
import shutil
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from coachhud.config import Config
from coachhud.config.paths import data_dir

#: The llama.cpp release this build knows how to fetch. Bumping it is a deliberate
#: change: the asset names below are the ones that release publishes, and every
#: download is checked against the checksums that come with it.
PINNED_RELEASE = "b13269"

#: Where the releases live. The tag is substituted into the asset name, never guessed.
RELEASE_URL = "https://github.com/ggml-org/llama.cpp/releases/download/{tag}/{asset}"

SERVER_NAMES = ("llama-server.exe", "llama-server")


class BinaryError(RuntimeError):
    """No usable ``llama-server``: missing, unverified, or a mode that forbids one."""


@dataclass(frozen=True)
class Build:
    """One published ``llama-server`` build for a platform and a backend."""

    platform: str
    backend: str
    tag: str
    asset: str

    @property
    def id(self) -> str:
        return f"{self.tag}-{self.platform}-{self.backend}"

    @property
    def url(self) -> str:
        return RELEASE_URL.format(tag=self.tag, asset=self.asset)

    def describe(self) -> str:
        return f"{self.id} ({self.asset})"


def platform_key(system: str | None = None) -> str:
    """Return the platform name the release assets use."""
    name = system or sys.platform
    if name.startswith("win"):
        return "windows"
    if name == "darwin":
        return "macos"
    return "linux"


#: asset names per platform, following the naming scheme of the published releases.
_ASSETS: dict[str, dict[str, str]] = {
    "windows": {
        "cuda": "llama-{tag}-bin-win-cuda-13.5-x64.zip",
        "vulkan": "llama-{tag}-bin-win-vulkan-x64.zip",
        "cpu": "llama-{tag}-bin-win-cpu-x64.zip",
    },
    "linux": {
        "cuda": "llama-{tag}-bin-ubuntu-cuda-13.5-x64.tar.gz",
        "vulkan": "llama-{tag}-bin-ubuntu-vulkan-x64.tar.gz",
        "rocm": "llama-{tag}-bin-ubuntu-rocm-10.0-x64.tar.gz",
        "cpu": "llama-{tag}-bin-ubuntu-x64.tar.gz",
    },
    "macos": {
        "metal": "llama-{tag}-bin-macos-arm64.tar.gz",
    },
}

#: A machine without a usable GPU still works, on the CPU build: it is the fallback of
#: every backend choice, never an error.
_CPU_BACKEND = {"windows": "cpu", "linux": "cpu", "macos": "metal"}


def available_backends(system: str | None = None) -> tuple[str, ...]:
    """Return the backends this platform has a build for, CPU last."""
    key = platform_key(system)
    builds = _ASSETS.get(key, {})
    ordered = [backend for backend in builds if backend != _CPU_BACKEND.get(key)]
    if _CPU_BACKEND.get(key) in builds:
        ordered.append(_CPU_BACKEND[key])
    return tuple(ordered)


#: The architectures the pinned assets are published for. A 32-bit or ARM Linux box
#: has no x64 build, and pretending otherwise would end in a download that 404s: the
#: honest answer is "use external mode".
_X64_MACHINES = {"x86_64", "amd64", "x64"}


def resolve_build(
    backend: str = "auto",
    system: str | None = None,
    tag: str = PINNED_RELEASE,
    machine: str | None = None,
) -> Build:
    """Return the build to fetch; ``auto`` and an unknown backend end on the CPU one.

    ``auto`` is resolved by the caller with the detected devices (the UI shows the
    recommendation); on its own it must still produce something that runs, so it never
    fails over a missing GPU.
    """
    key = platform_key(system)
    builds = _ASSETS.get(key)
    if not builds:
        raise BinaryError(f"no llama-server build is published for {key}")
    architecture = (machine or platform_module.machine()).strip()
    if key in {"linux", "windows"} and architecture.casefold() not in _X64_MACHINES:
        raise BinaryError(
            f"the pinned llama-server builds are x64 and this machine is {architecture}: "
            "point llamacpp.binary_mode at external and use your own build"
        )
    wanted = (backend or "auto").strip().lower()
    if wanted == "auto":
        # ``auto`` on its own has no hardware to look at, and a build that runs everywhere is
        # the CPU one. The vendor-aware answer is ``policy.resolve_backend``, which is what
        # the CLI, the doctor and the local model page call before they get here.
        wanted = _CPU_BACKEND.get(key, "cpu")
    if wanted not in builds:
        wanted = _CPU_BACKEND.get(key, "cpu")
    return Build(
        platform=key,
        backend=wanted,
        tag=tag,
        asset=builds[wanted].format(tag=tag),
    )


@dataclass(frozen=True)
class Update:
    """The answer to one update check: the offer, or the reason there is none.

    ``llamacpp.binary.update`` is a policy, not a promise: this is what the check found,
    and it never installs anything by itself. The four states are the whole vocabulary the
    CLI and the window have to speak, so neither of them invents its own wording.
    """

    state: str
    installed: str = ""
    offered: str = ""
    tag: str = ""
    size: int = 0
    reason: str = ""

    @property
    def due(self) -> bool:
        """Return True when a different build than the installed one is published."""
        return self.state == "available"

    @property
    def megabytes(self) -> float:
        return self.size / (1024 * 1024)

    def describe(self) -> str:
        """Return one full sentence the CLI prints and the window shows."""
        if self.state == "available":
            return (
                f"{self.offered} is available ({self.megabytes:.0f} MB); "
                f"you have {self.installed} installed"
            )
        if self.state == "current":
            return f"{self.installed} is the published build: nothing to update"
        if self.state == "not-installed":
            return "llama-server is not installed: run `coachhud --llamacpp install`"
        if self.state == "external":
            return "llamacpp.binary_mode is external: there is nothing to update"
        if self.state == "off":
            return "llamacpp.binary_update is off: no check is made"
        return self.reason


@dataclass(frozen=True)
class Installed:
    """A build that is installed and current."""

    build_id: str
    directory: Path
    executable: Path
    sha256: str = ""
    tag: str = ""
    backend: str = ""

    def describe(self) -> str:
        return f"{self.build_id} ({self.executable})"


def sha256_of(path: Path) -> str:
    """Return the SHA256 hex digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_sha256(path: Path, expected: str) -> None:
    """Raise :class:`BinaryError` when a file does not match its published digest."""
    if not expected:
        raise BinaryError("a SHA256 is required: an unverified build is not installed")
    actual = sha256_of(path)
    if actual.casefold() != expected.strip().casefold():
        raise BinaryError(
            f"{path.name} does not match its published SHA256: expected {expected}, got {actual}"
        )


def find_server(directory: Path) -> Path | None:
    """Return the ``llama-server`` executable inside an extracted build."""
    for name in SERVER_NAMES:
        candidate = directory / name
        if candidate.is_file():
            return candidate
    for name in SERVER_NAMES:
        for candidate in sorted(directory.rglob(name)):
            if candidate.is_file():
                return candidate
    return None


Fetcher = Callable[[str, Path], None]


class BinaryManager:
    """Install, resolve and roll back the managed ``llama-server``."""

    def __init__(
        self,
        config: Config,
        root: Path | None = None,
        *,
        system: str | None = None,
        fetcher: Fetcher | None = None,
        release_fetcher: Callable[[str], Mapping[str, object]] | None = None,
    ) -> None:
        self.config = config
        self._root = root
        self._system = system or sys.platform
        self._fetcher = fetcher
        # The release feed is one seam, not two: the update check and the install read the
        # same document, and a test binds it to the saved answer once.
        self._release_fetcher = release_fetcher

    # ------------------------------------------------------------------ layout
    @property
    def root(self) -> Path:
        return self._root or data_dir() / "llamacpp"

    @property
    def bin_dir(self) -> Path:
        return self.root / "bin"

    @property
    def current_file(self) -> Path:
        return self.root / "current.json"

    @property
    def previous_file(self) -> Path:
        return self.root / "previous.json"

    # ------------------------------------------------------------------- mode
    def mode(self) -> str:
        """Return ``managed`` or ``external``."""
        mode = str(self.config.get("llamacpp.binary_mode", "managed") or "managed").strip()
        return mode if mode in {"managed", "external"} else "managed"

    def update_policy(self) -> str:
        """Return ``off``, ``notify`` or ``auto``."""
        policy = str(self.config.get("llamacpp.binary_update", "notify") or "notify").strip()
        return policy if policy in {"off", "notify", "auto"} else "notify"

    def check_update(
        self,
        *,
        backend: str = "auto",
        machine: str = "",
        fetch_json: Callable[[str], Mapping[str, object]] | None = None,
        tag: str = "",
    ) -> Update:
        """Compare the installed build with the one the pinned release publishes.

        This is the decision ``llamacpp.binary.update`` was written for: it reads the
        release metadata (one document, no download), names the archive this machine would
        take with its size, and compares it with the build that is installed. It never
        fetches an archive and never touches ``current.json``; ``notify`` shows this, and
        ``auto`` is what installs it — only when the server is not running, which is the
        caller's business because only the caller knows the server.

        A machine in ``external`` mode, an empty install and a policy of ``off`` are states
        rather than errors: each one is a sentence, not an exception.
        """
        from coachhud.llamacpp.releases import (
            ReleaseError,
            backend_of,
            choice_for,
            cudart_for,
            list_assets,
        )

        if self.mode() == "external":
            return Update(state="external")
        installed = self.installed()
        if installed is None:
            return Update(state="not-installed")
        if self.update_policy() == "off":
            return Update(state="off", installed=installed.build_id)
        # The comparison is against the release *this* build pins, not the one that happens
        # to be installed: asking the installed tag would always answer "current".
        wanted_tag = (tag or PINNED_RELEASE).strip()
        try:
            assets = list_assets(wanted_tag, fetch=fetch_json or self._release_fetcher)
            asset = choice_for(
                assets,
                platform=platform_key(self._system),
                backend=backend,
                machine=machine or None,
                system=self._system,
            )
        except ReleaseError as exc:
            return Update(state="error", installed=installed.build_id, reason=str(exc))
        except Exception as exc:  # a feed that cannot be read is reported, never raised
            return Update(
                state="error",
                installed=installed.build_id,
                reason=f"the release list could not be read: {exc}",
            )
        offered = Build(
            platform=platform_key(self._system),
            backend=backend_of(asset.name, platform_key(self._system)),
            tag=wanted_tag,
            asset=asset.name,
        )
        size = asset.size
        if offered.backend == "cuda":
            # A CUDA build without its runtime runs on the CPU while every line says GPU:
            # the update offer has to carry both files, so its size is both sizes.
            runtime = cudart_for(assets, asset, machine=machine or "")
            if runtime is not None:
                size += runtime.size
        if offered.id == installed.build_id:
            return Update(
                state="current",
                installed=installed.build_id,
                offered=offered.id,
                tag=wanted_tag,
                size=size,
            )
        return Update(
            state="available",
            installed=installed.build_id,
            offered=offered.id,
            tag=wanted_tag,
            size=size,
        )

    # ------------------------------------------------------------ the binary
    def executable(self) -> Path:
        """Return the binary to launch, or raise a typed error saying what is missing."""
        if self.mode() == "external":
            configured = str(self.config.get("llamacpp.binary_path", "") or "").strip()
            if not configured:
                raise BinaryError(
                    "llamacpp.binary_mode is external but llamacpp.binary_path is empty"
                )
            path = Path(configured).expanduser()
            if not path.is_file():
                raise BinaryError(f"the configured llama-server does not exist: {path}")
            return path
        installed = self.installed()
        if installed is None:
            raise BinaryError(
                "llama-server is not installed: run `coachhud --llamacpp install` "
                "(or switch llamacpp.binary_mode to external)"
            )
        return installed.executable

    def installed(self) -> Installed | None:
        """Return the current managed build, or None when nothing is installed."""
        payload = _read_json(self.current_file)
        if not payload:
            return None
        directory = self.bin_dir / str(payload.get("build_id", ""))
        executable = directory / str(payload.get("executable", ""))
        if not executable.is_file():
            return None
        return Installed(
            build_id=str(payload.get("build_id", "")),
            directory=directory,
            executable=executable,
            sha256=str(payload.get("sha256", "")),
            tag=str(payload.get("tag", "")),
            backend=str(payload.get("backend", "")),
        )

    def install(self, archive: Path, *, build: Build, expected_sha256: str) -> Installed:
        """Verify, extract and switch to ``archive`` without ever overwriting a build."""
        archive = Path(archive)
        if not archive.is_file():
            raise BinaryError(f"the archive does not exist: {archive}")
        verify_sha256(archive, expected_sha256)
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f"{build.id}.partial-", dir=self.bin_dir))
        try:
            try:
                shutil.unpack_archive(str(archive), str(staging))
            except (shutil.ReadError, OSError) as exc:
                raise BinaryError(f"{archive.name} could not be extracted: {exc}") from exc
            executable = find_server(staging)
            if executable is None:
                raise BinaryError(
                    f"{archive.name} contains no llama-server binary; the asset is not what "
                    "this build expected"
                )
            target = self.bin_dir / build.id
            if target.exists():
                # A different archive for the same build id is a re-install: move the
                # old tree aside first, then drop it once the switch succeeded.
                retired = self.bin_dir / f"{build.id}.old-{int(time.time())}"
                target.rename(retired)
            staging.rename(target)
        finally:
            shutil.rmtree(staging, ignore_errors=True)

        installed = Installed(
            build_id=build.id,
            directory=target,
            executable=target / executable.relative_to(staging),
            sha256=sha256_of(archive),
            tag=build.tag,
            backend=build.backend,
        )
        current = _read_json(self.current_file)
        if current:
            _write_json(self.previous_file, current)
        _write_json(
            self.current_file,
            {
                "build_id": installed.build_id,
                "executable": str(installed.executable.relative_to(installed.directory)),
                "sha256": installed.sha256,
                "tag": installed.tag,
                "backend": installed.backend,
                "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            },
        )
        self.cleanup()
        return Installed(
            build_id=installed.build_id,
            directory=installed.directory,
            executable=installed.executable,
            sha256=installed.sha256,
            tag=installed.tag,
            backend=installed.backend,
        )

    def rollback(self) -> Installed:
        """Switch back to the build that was current before the last install."""
        previous = _read_json(self.previous_file)
        if not previous:
            raise BinaryError("there is no previous build to roll back to")
        executable = (
            self.bin_dir / str(previous.get("build_id", "")) / str(previous.get("executable", ""))
        )
        if not executable.is_file():
            raise BinaryError("the previous build is gone: install a build again")
        current = _read_json(self.current_file) or {}
        _write_json(self.current_file, previous)
        _write_json(self.previous_file, current)
        return Installed(
            build_id=str(previous.get("build_id", "")),
            directory=executable.parent,
            executable=executable,
            sha256=str(previous.get("sha256", "")),
            tag=str(previous.get("tag", "")),
            backend=str(previous.get("backend", "")),
        )

    def cleanup(self) -> int:
        """Remove the trees retired by an install or left behind by a crash."""
        removed = 0
        if not self.bin_dir.is_dir():
            return 0
        for entry in self.bin_dir.iterdir():
            if not entry.is_dir():
                continue
            retired = ".old-" in entry.name or ".partial-" in entry.name
            if retired:
                shutil.rmtree(entry, ignore_errors=True)
                removed += 1
        return removed

    # --------------------------------------------------------------- download
    def fetch(
        self,
        url: str,
        destination: Path,
        *,
        progress: Callable[[int, int], None] | None = None,
    ) -> Path:
        """Download ``url`` into ``destination``; a ``file://`` source is copied.

        ``progress`` receives ``(bytes_written, total_bytes)`` while the body arrives, so
        the interface can show a bar instead of a frozen window: the server archive is
        hundreds of megabytes and a silent wait reads as a hang.
        """
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if self._fetcher is not None:
            self._fetcher(url, destination)
            if progress is not None:
                size = destination.stat().st_size
                progress(size, size)
            return destination
        if url.startswith("file://"):
            shutil.copyfile(Path(url.removeprefix("file://")), destination)
            if progress is not None:
                size = destination.stat().st_size
                progress(size, size)
            return destination
        import httpx

        part = destination.with_suffix(destination.suffix + ".part")
        written = 0
        with httpx.stream("GET", url, follow_redirects=True, timeout=60) as response:
            response.raise_for_status()
            total = int(response.headers.get("content-length", 0) or 0)
            with part.open("wb") as handle:
                for chunk in response.iter_bytes():
                    handle.write(chunk)
                    written += len(chunk)
                    if progress is not None:
                        progress(written, total)
        part.replace(destination)
        return destination

    def install_runtime(
        self, archive: Path, *, directory: Path, expected_sha256: str
    ) -> tuple[Path, ...]:
        """Verify a runtime archive and lay its files beside an installed build.

        The CUDA runtime archive holds DLLs that ``llama-server.exe`` loads from its own
        folder: they are copied flat, name by name, because a nested ``bin/`` inside the
        archive is not a path the loader follows. Everything is verified first, so a
        mismatched download never touches an installed build.
        """
        archive = Path(archive)
        if not archive.is_file():
            raise BinaryError(f"the archive does not exist: {archive}")
        verify_sha256(archive, expected_sha256)
        staging = Path(tempfile.mkdtemp(prefix="runtime-", dir=self.bin_dir))
        try:
            try:
                shutil.unpack_archive(str(archive), str(staging))
            except (shutil.ReadError, OSError) as exc:
                raise BinaryError(f"{archive.name} could not be extracted: {exc}") from exc
            placed: list[Path] = []
            for entry in sorted(staging.rglob("*")):
                if entry.is_file():
                    target = directory / entry.name
                    shutil.copy2(entry, target)
                    placed.append(target)
            return tuple(placed)
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def install_from_release(
        self,
        *,
        backend: str = "auto",
        progress: Callable[[int, int], None] | None = None,
        tag: str = "",
        fetch_json: Callable[[str], Mapping[str, object]] | None = None,
        machine: str = "",
        keep_archive: bool = False,
    ) -> Installed:
        """Download the pinned build for this machine, verify it and switch to it.

        The asset name and its SHA256 come from the release metadata, never from a name
        this code guesses, and the digest is checked before anything is extracted.
        """
        from coachhud.llamacpp.releases import (
            ReleaseError,
            backend_of,
            choice_for,
            cudart_for,
            list_assets,
        )

        wanted_tag = (tag or PINNED_RELEASE).strip()
        try:
            build = resolve_build(backend, self._system, tag=wanted_tag, machine=machine or None)
            assets = list_assets(wanted_tag, fetch=fetch_json or self._release_fetcher)
            asset = choice_for(
                assets,
                platform=build.platform,
                backend=backend,
                machine=machine or None,
                system=self._system,
            )
        except ReleaseError as exc:
            raise BinaryError(str(exc)) from exc
        # The asset that was chosen names the install: the release decides which backend
        # it built, and ``auto`` may have fallen back to another one than it asked for.
        build = Build(
            platform=build.platform,
            backend=backend_of(asset.name, build.platform),
            tag=wanted_tag,
            asset=asset.name,
        )
        archive = self.fetch(asset.url, self.root / asset.name, progress=progress)
        installed = self.install(archive, build=build, expected_sha256=asset.sha256)
        if not keep_archive:
            archive.unlink(missing_ok=True)
        if build.backend == "cuda":
            # A CUDA build is linked against a runtime it does not ship: without it the
            # server starts, lists no device and answers from the CPU while every status
            # line says "GPU". The matching cudart archive is therefore part of the same
            # install, and its digest is verified like the server's own.
            runtime = cudart_for(assets, asset, machine=machine or "")
            if runtime is not None:
                extra = self.fetch(runtime.url, self.root / runtime.name, progress=progress)
                # The folder the loader searches is the executable's own, which is not the
                # build root when an archive nests its files.
                self.install_runtime(
                    extra,
                    directory=installed.executable.parent,
                    expected_sha256=runtime.sha256,
                )
                if not keep_archive:
                    extra.unlink(missing_ok=True)
        return installed

    # ----------------------------------------------------------------- status
    def status(self) -> dict[str, object]:
        """Return everything one command has to say about the binary."""
        payload: dict[str, object] = {
            "mode": self.mode(),
            "update": self.update_policy(),
            "root": str(self.root),
            "platform": platform_key(self._system),
            "machine": platform_module.machine(),
            "backends": list(available_backends(self._system)),
        }
        installed = self.installed()
        if self.mode() == "external":
            configured = str(self.config.get("llamacpp.binary_path", "") or "").strip()
            payload["external"] = configured
            payload["ready"] = bool(configured) and Path(configured).expanduser().is_file()
        else:
            payload["installed"] = installed.build_id if installed else ""
            payload["executable"] = str(installed.executable) if installed else ""
            payload["ready"] = installed is not None
        previous = _read_json(self.previous_file)
        if previous:
            payload["previous"] = str(previous.get("build_id", ""))
        return payload


def _read_json(path: Path) -> dict[str, object]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _write_json(path: Path, payload: Mapping[str, object]) -> None:
    """Write a small JSON file atomically: a crash never leaves half a pointer."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = tempfile.NamedTemporaryFile(  # noqa: SIM115 - closed before the replace
        "w", encoding="utf-8", dir=path.parent, delete=False, prefix=path.name + "."
    )
    with temporary as handle:
        json.dump(dict(payload), handle, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    Path(temporary.name).replace(path)


__all__ = [
    "PINNED_RELEASE",
    "BinaryError",
    "BinaryManager",
    "Build",
    "Installed",
    "Update",
    "available_backends",
    "find_server",
    "platform_key",
    "resolve_build",
    "sha256_of",
    "verify_sha256",
]
