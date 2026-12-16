"""The managed ``llama-server`` process: spawn, health, logs, restart, unload.

Rules this module exists to keep:

* the server listens on ``127.0.0.1`` and nowhere else, with an ephemeral API key
  generated per start and never written to a log;
* one instance at a time, tracked by a lock file naming its pid, so a second start
  says which process it found instead of fighting over the port;
* readiness is observed on ``/health`` with a timeout, never assumed;
* the child is reaped on exit — including an unhandled exception — so closing the app
  never leaves a model resident;
* a crash is restarted with backoff up to a cap, and the reason is visible in the log
  ring buffer the UI shows.

The process is spawned by :func:`coachhud.security.spawn.start_server` against the
binary the :class:`~coachhud.llamacpp.binary.BinaryManager` resolved: that module is the
only source of an executable path, and :mod:`coachhud.security.spawn` is the only module
allowed to start a child at all.
"""

from __future__ import annotations

import atexit
import contextlib
import os
import secrets
import socket
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from coachhud import applog
from coachhud.config import Config
from coachhud.config.paths import data_dir
from coachhud.llamacpp.binary import BinaryError, BinaryManager
from coachhud.llamacpp.device import (
    COEXISTENCE,
    Choice,
    Coexistence,
    choose_device,
    enumerate_devices,
)
from coachhud.llamacpp.models import ModelEntry
from coachhud.security import spawn

LOOPBACK = "127.0.0.1"
#: Lines kept per server for the viewer: enough to explain a crash, small enough to
#: hand to a widget without thinking about it.
LOG_LINES = 400
MAX_RESTARTS = 3
#: ``-ngl`` when nothing else says how many layers to move: every one of them, and
#: llama.cpp keeps on the CPU only what the card cannot hold.
OFFLOAD_ALL_LAYERS = 99


@dataclass(frozen=True)
class ServerDevice:
    """One device as ``llama-server`` itself names it."""

    name: str
    label: str = ""

    def describe(self) -> str:
        return f"{self.name}: {self.label}" if self.label else self.name


def parse_devices(text: str) -> tuple[ServerDevice, ...]:
    """Return the devices from ``llama-server --list-devices`` output.

    The shape is ``  Vulkan0: NVIDIA GeForce RTX 3060 (12113 MiB, 11345 MiB free)``; a
    line that does not look like that is skipped instead of becoming a device.
    """
    found: list[ServerDevice] = []
    for line in text.splitlines():
        head, separator, rest = line.partition(":")
        if not separator:
            continue
        name = head.strip()
        if not name or " " in name or not name[-1:].isdigit():
            continue
        label = rest.split("(", 1)[0].strip()
        found.append(ServerDevice(name=name, label=label))
    return tuple(found)


def match_device(name: str, devices: Sequence[ServerDevice]) -> str:
    """Return the ``llama-server`` device name for the adapter ``name``, or an empty string.

    The two enumerations come from different places — DXGI, ``nvidia-smi``, sysfs — and
    they spell a card differently: ``NVIDIA GeForce RTX 3060`` is described as
    ``Vulkan0: NVIDIA GeForce RTX 3060 (…)``. Matching on the description ties them
    together without inventing an ordinal table that would be wrong on the next machine.
    """
    wanted = " ".join((name or "").casefold().split())
    if not wanted:
        return ""
    for device in devices:
        label = " ".join(device.label.casefold().split())
        if label and (label == wanted or wanted in label or label in wanted):
            return device.name
    return ""


class ServerError(RuntimeError):
    """The server could not start, is not running, or another one holds the lock."""


@dataclass(frozen=True)
class ServerState:
    """What the app knows about the process right now."""

    running: bool = False
    pid: int = 0
    port: int = 0
    base_url: str = ""
    api_key: str = ""
    ready: bool = False
    model: str = ""
    device: str = ""
    restarts: int = 0
    last_error: str = ""

    def describe(self) -> str:
        if not self.running:
            return f"stopped{': ' + self.last_error if self.last_error else ''}"
        health = "ready" if self.ready else "starting"
        where = f"{self.base_url} (pid {self.pid})" if self.pid else self.base_url
        detail = f"{health} at {where}"
        if self.device:
            detail += f"; {self.device}"
        if self.model:
            detail += f"; model {self.model}"
        if self.restarts:
            detail += f"; restarted {self.restarts} time(s)"
        return detail


Probe = Callable[[str, float], bool]
Spawner = Callable[[Sequence[str]], Any]


def _free_port() -> int:
    """Return a port the kernel hands out on the loopback interface."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((LOOPBACK, 0))
        return int(sock.getsockname()[1])


def _probe_health(url: str, timeout: float) -> bool:
    """Ask ``/health`` once; any answer other than 200 is "not ready yet"."""
    import httpx

    try:
        response = httpx.get(f"{url}/health", timeout=timeout)
    except Exception:  # a refused connection is the normal case while it loads
        return False
    return response.status_code == 200


class ServerManager:
    """Own the ``llama-server`` child process for one configuration."""

    def __init__(
        self,
        config: Config,
        *,
        binary: BinaryManager | None = None,
        root: Path | None = None,
        probe: Probe | None = None,
        spawner: Spawner | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config
        self.binary = binary or BinaryManager(config, root=root)
        self._root = root
        self._probe = probe or _probe_health
        self._spawner = spawner
        self._clock = clock
        self._sleep = sleep
        self._process: Any = None
        self._thread: threading.Thread | None = None
        self._logs: deque[str] = deque(maxlen=LOG_LINES)
        self._state = ServerState()
        self._started_at = 0.0
        self._last_used = 0.0
        self._registered = False
        self._holds_lock = False
        self._devices: tuple[ServerDevice, ...] | None = None

    # ------------------------------------------------------------------ layout
    @property
    def root(self) -> Path:
        return self._root or data_dir() / "llamacpp"

    @property
    def lock_file(self) -> Path:
        return self.root / "server.lock"

    @property
    def state(self) -> ServerState:
        return self._state

    def logs(self, limit: int = 0) -> tuple[str, ...]:
        """Return the ring buffer, oldest first, optionally the last ``limit`` lines."""
        lines = tuple(self._logs)
        return lines[-limit:] if limit > 0 else lines

    # ------------------------------------------------------------------ lock
    def _lock(self) -> None:
        """Take the single-instance lock, naming the process that holds it."""
        self.root.mkdir(parents=True, exist_ok=True)
        if not self._holds_lock and self.lock_file.exists():
            holder = _read_pid(self.lock_file)
            if holder and _alive(holder):
                raise ServerError(
                    f"another CoachHUD server is running (pid {holder}); stop it first"
                )
            # A dead pid is the signature of a crash: the lock is stale, not a conflict.
            self.lock_file.unlink(missing_ok=True)
        self.lock_file.write_text(str(os.getpid()), encoding="utf-8")
        self._holds_lock = True

    def _unlock(self) -> None:
        if self._holds_lock or _read_pid(self.lock_file) in {os.getpid(), 0}:
            self.lock_file.unlink(missing_ok=True)
        self._holds_lock = False

    # --------------------------------------------------------------- commands
    def command(
        self,
        model: str = "",
        *,
        choice: Choice | None = None,
        entry: ModelEntry | None = None,
        projector: str = "",
    ) -> list[str]:
        """Return the argv for the next start; nothing is spawned here.

        ``entry`` adds the parameters the model manager resolved (context, layers,
        sampling, projector); ``model`` alone still works, which is what the CLI and
        the tests use for a one-off file.
        """
        executable = self.binary.executable()
        chosen = choice or self.choose_device()
        port = int(self.config.get("llamacpp.port", 0) or 0) or _free_port()
        argv = [
            str(executable),
            "--host",
            LOOPBACK,
            "--port",
            str(port),
            "--api-key",
            self._new_key(),
            "--no-webui",
        ]
        if model:
            argv += ["-m", model]
        effective, _preset = self.effective(entry, chosen)
        if effective is not None:
            argv += effective.server_args(projector)
        argv += self._reasoning_flags()
        argv += self._device_flags(chosen, effective)
        argv += [str(arg) for arg in (self.config.get("llamacpp.extra_args") or [])]
        return argv

    def coexistence(self, choice: Choice) -> Coexistence | None:
        """Return the preset this start has to apply, or None when it does not apply.

        Sharing the only GPU is the case the preset exists for; two cards, a CPU-only
        machine or a user who switched it off each answer None, and nothing is rewritten.
        """
        if not choice.coexistence:
            return None
        if not bool(self.config.get("llamacpp.coexistence", True)):
            return None
        return COEXISTENCE

    def effective(
        self, entry: ModelEntry | None, choice: Choice
    ) -> tuple[ModelEntry | None, Coexistence | None]:
        """Return the entry the server will really launch and the preset behind it.

        One place decides it, so the argv, the log line and the status cannot disagree
        about which context or layer count a start used.
        """
        preset = self.coexistence(choice)
        if entry is None or preset is None:
            return entry, preset
        return preset.apply(entry), preset

    def list_devices(self) -> tuple[ServerDevice, ...]:
        """Return the device names this ``llama-server`` reports, in its own order.

        ``--device`` takes the names the binary prints (``Vulkan0``, ``CUDA0``), never the
        index a DXGI or ``nvidia-smi`` probe returned: those are two different lists, and
        passing our index made the server exit at startup printing its usage. The answer
        is read once and cached, because it is a property of the binary, not of a start.
        """
        if self._devices is not None:
            return self._devices
        try:
            result = spawn.run([str(self.binary.executable()), "--list-devices"], timeout=30)
        except (*spawn.HELPER_ERRORS, BinaryError) as exc:
            self._log(f"devices: the binary did not list them: {exc}")
            return ()
        self._devices = parse_devices(result.out())
        return self._devices

    def pinned_devices(self, chosen: Choice) -> tuple[str, ...]:
        """Return the ``llama-server`` names of the GPUs ``chosen`` selects, in its order."""
        if chosen.cpu_only or not chosen.devices:
            return ()
        listing = self.list_devices()
        pinned: list[str] = []
        for device in chosen.devices:
            match = match_device(device.name, listing)
            if match and match not in pinned:
                pinned.append(match)
        if not pinned and listing:
            # Nothing matched: a server that refuses to start over a device name is worse
            # than one that takes the backend's default card, so the flag is left out and
            # the log says why.
            names = ", ".join(device.describe() for device in listing)
            self._log(f"devices: none of {names} matches {chosen.describe()}")
        return tuple(pinned)

    def reasoning_mode(self) -> str:
        """Return ``off``, ``auto`` or ``on``: what the server does with thinking tokens.

        The coach wants an answer on the panel, not the transcript of a reasoning model:
        left alone, a vision-language model spends the whole token budget thinking out loud
        and the request ends with an empty ``content`` and a truncated chain of thought.
        """
        mode = str(self.config.get("llamacpp.reasoning", "off") or "off").strip().lower()
        return mode if mode in {"off", "auto", "on"} else "off"

    def _reasoning_flags(self) -> list[str]:
        """Return the flag that pins the thinking mode, or nothing when the build has none."""
        return ["--reasoning", self.reasoning_mode()]

    def _device_flags(self, chosen: Choice, entry: ModelEntry | None) -> list[str]:
        """Return the flags that make the selected GPU actually do the work.

        ``--device`` only names the backend; the weights move with ``-ngl``, and without it
        ``llama-server`` stays on the CPU while the status line talks about a GPU. Every
        layer is offloaded by default, which is what llama.cpp degrades from on its own when
        the card cannot hold them; an entry that set its own layer count keeps it.
        """
        if chosen.cpu_only:
            return []
        pinned = self.pinned_devices(chosen)
        flags: list[str] = []
        if pinned:
            flags += ["--device", ",".join(pinned)]
            if len(pinned) > 1 and chosen.tensor_split:
                split = ",".join(f"{weight:g}" for weight in chosen.tensor_split)
                flags += ["--tensor-split", split]
        if entry is not None and entry.gpu_layers >= 0:
            # The entry already spoke: a second ``-ngl`` would fight the first one.
            return flags
        return [*flags, "-ngl", str(OFFLOAD_ALL_LAYERS)]

    def choose_device(self) -> Choice:
        """Return the device the configuration asks for, with the reason for it."""
        report = enumerate_devices()
        return choose_device(
            report,
            policy=str(self.config.get("llamacpp.device_policy", "auto") or "auto"),
            index=int(self.config.get("llamacpp.device_index", -1) or -1),
            tensor_split=[
                float(weight) for weight in (self.config.get("llamacpp.tensor_split") or [])
            ],
        )

    def start(
        self,
        model: str = "",
        *,
        wait: bool = True,
        entry: ModelEntry | None = None,
        projector: str = "",
    ) -> ServerState:
        """Spawn the server and, by default, wait until ``/health`` answers."""
        if self._process is not None and self._process.poll() is None:
            return self._state
        self._lock()
        try:
            choice = self.choose_device()
            argv = self.command(model, choice=choice, entry=entry, projector=projector)
            _effective, preset = self.effective(entry, choice)
        except BaseException:
            self._unlock()
            raise
        low = bool(preset is not None and preset.low_priority)
        if preset is not None:
            self._log(f"coexistence preset: {preset.describe()}")
        port = int(argv[argv.index("--port") + 1])
        key = argv[argv.index("--api-key") + 1]
        try:
            self._process = self._launch(argv, low_priority=low)
        except (BinaryError, OSError) as exc:
            self._unlock()
            raise ServerError(f"llama-server could not start: {exc}") from exc
        self._state = ServerState(
            running=True,
            pid=int(getattr(self._process, "pid", 0) or 0),
            port=port,
            base_url=f"http://{LOOPBACK}:{port}/v1",
            api_key=key,
            model=model,
            device=choice.describe(),
        )
        self._started_at = self._clock()
        self._last_used = self._started_at
        self._watch()
        if not self._registered:
            atexit.register(self.stop)
            self._registered = True
        self._log(f"started: {self._state.describe()}")
        if wait and not self.wait_ready():
            self._log("health check did not answer in time")
        return self._state

    def _launch(self, argv: Sequence[str], *, low_priority: bool = False) -> Any:
        """Start the child; an injected spawner keeps the priority decision out of a test.

        The flag is only ever about the child's scheduling class, never about what runs.
        """
        if self._spawner is not None:
            return self._spawner(argv)
        return spawn.start_server(argv, low_priority=low_priority)

    def _watch(self) -> None:
        """Copy the child's output into the ring buffer without blocking the caller."""
        process = self._process
        if process is None or getattr(process, "stdout", None) is None:
            return

        def drain() -> None:
            try:
                for line in process.stdout:
                    self._log(line.rstrip())
            except Exception:  # a closed pipe while stopping is not an error
                return

        self._thread = threading.Thread(target=drain, name="llamacpp-log", daemon=True)
        self._thread.start()

    def wait_ready(self, timeout: float | None = None) -> bool:
        """Poll ``/health`` until it answers or the configured timeout expires."""
        if not self._state.running:
            return False
        budget = float(
            timeout if timeout is not None else self.config.get("llamacpp.startup_timeout_s", 60)
        )
        deadline = self._clock() + budget
        while self._clock() <= deadline:
            if self._probe(f"http://{LOOPBACK}:{self._state.port}", 2.0):
                self._state = ServerState(
                    **{**_as_dict(self._state), "ready": True, "last_error": ""}
                )
                self._last_used = self._clock()
                return True
            if self._process is not None and self._process.poll() is not None:
                self._log("the process exited before it became ready")
                break
            self._sleep(0.2)
        self._state = ServerState(**{**_as_dict(self._state), "ready": False})
        return False

    def touch(self) -> None:
        """Record that the model was just used, for the idle unload."""
        self._last_used = self._clock()

    def unload_if_idle(self, idle_s: float | None = None) -> bool:
        """Stop the server when it has been unused for ``idle_s``; return whether it did."""
        limit = float(
            idle_s if idle_s is not None else self.config.get("llamacpp.idle_unload_s", 0)
        )
        if limit <= 0 or not self._state.running:
            return False
        if self._clock() - self._last_used < limit:
            return False
        self._log(f"unloading after {int(limit)}s of inactivity")
        self.stop()
        return True

    def stop(self, timeout: float = 10.0) -> None:
        """Terminate the child and release the lock; safe to call twice."""
        process = self._process
        if process is not None:
            with contextlib.suppress(Exception):  # already gone
                process.terminate()
            try:
                process.wait(timeout=timeout)
            except Exception:
                with contextlib.suppress(Exception):
                    process.kill()
        self._process = None
        self._state = ServerState(restarts=self._state.restarts, last_error=self._state.last_error)
        self._unlock()

    def status(self) -> ServerState:
        """Return the live state, noticing a child that died on its own."""
        process = self._process
        if process is not None and process.poll() is not None:
            code = process.returncode
            self._log(f"the process exited with code {code}")
            self._process = None
            self._unlock()
            self._state = ServerState(
                restarts=self._state.restarts, last_error=f"llama-server exited ({code})"
            )
        return self._state

    def ensure_running(self, model: str = "") -> ServerState:
        """Restart a server that died, up to the cap, with backoff between attempts."""
        state = self.status()
        if state.running:
            return state
        if state.restarts >= MAX_RESTARTS:
            raise ServerError(
                f"llama-server stopped {state.restarts} times; not restarting it again "
                f"({state.last_error or 'no reason recorded'})"
            )
        attempt = state.restarts + 1
        self._sleep(min(0.5 * 2**attempt, 5.0))
        self._log(f"restarting (attempt {attempt} of {MAX_RESTARTS})")
        restarted = self.start(model or self._state.model)
        self._state = ServerState(
            **{**_as_dict(restarted), "restarts": attempt, "last_error": state.last_error}
        )
        return self._state

    def reap_orphan(self) -> bool:
        """Kill a server left behind by a previous crash, if the lock names one."""
        holder = _read_pid(self.lock_file)
        if not holder or holder == os.getpid() or not _alive(holder):
            self.lock_file.unlink(missing_ok=True)
            return False
        with contextlib.suppress(*spawn.HELPER_ERRORS):
            spawn.reap(holder)
        self.lock_file.unlink(missing_ok=True)
        return True

    # ------------------------------------------------------------------- logs
    def _log(self, line: str) -> None:
        stamped = f"{time.strftime('%H:%M:%S')} {line}"
        self._logs.append(stamped)
        # The same line goes to the application log, which is where a user looks
        # when the model does not answer: the server ring buffer alone is a secret.
        applog.logger(__name__).info(line)

    def _new_key(self) -> str:
        # Hex only: a urlsafe token may start with "-", and "--api-key -W1I9…" is parsed
        # by the server's argparse as a missing value, so the server never becomes ready.
        return secrets.token_hex(24)


def _as_dict(state: ServerState) -> dict[str, Any]:
    return {
        field_name: getattr(state, field_name) for field_name in ServerState.__dataclass_fields__
    }


def _read_pid(path: Path) -> int:
    try:
        return int(path.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return 0


def _alive(pid: int) -> bool:
    """Return True when a process with this pid exists (read-only check)."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


__all__ = [
    "LOOPBACK",
    "MAX_RESTARTS",
    "ServerError",
    "ServerManager",
    "ServerState",
]
