"""The one module in the app allowed to start a process.

Fair play is a property of the shape of the code here, not of a grep: every child the
product can start is a named helper with an argv the app builds itself, and the model
never chooses what runs. The list is deliberately short and it is the whole allowlist:

* the managed ``llama-server``, whose path comes from the binary manager;
* ``nvidia-smi`` (and ``vulkaninfo`` when a caller parses it), read-only GPU
  enumeration with a fixed argument list;
* the clipboard helper (``xclip``/``xsel``/``wl-copy``/``clip``) on an explicit user
  request — there is no background clipboard monitor;
* the speech engine (``spd-say``, SAPI) and the audio player (``paplay``/``aplay``/
  ``ffplay``), only when the user enabled the voice;
* a stale ``llama-server`` left by a crash, reaped by pid;
* a user-configured stdio MCP server, whose command must be one of the commands parsed
  from the validated ``[[mcp.servers]]`` table (:func:`allow_mcp_commands`).

Every helper validates its program against the allowlist before a child exists: the
fixed helpers match their executable basename, and a stdio MCP command must be an exact
entry in the registered user configuration. Two mechanical gates keep the chokepoint
true: ``tests/test_security.py`` fails when any other module under ``coachhud/`` imports
:mod:`subprocess`, and ``scripts/check-hygiene.py`` fails on a spawn call outside this
file. A new caller adds a function here and an entry to that test, or it does not spawn.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TextIO

#: What every helper raises: ``OSError`` when the binary is missing, and the
#: ``subprocess`` family for a timeout or a broken pipe. Call sites catch the tuple and
#: turn it into a sentence the user can act on.
HELPER_ERRORS: tuple[type[BaseException], ...] = (OSError, subprocess.SubprocessError)

#: The type call sites annotate a running child with.
Process = subprocess.Popen

#: The allowlist above, checked by the import test so the documentation and the code
#: cannot drift apart silently.
ALLOWED_CHILDREN: tuple[str, ...] = (
    "llama-server",
    "nvidia-smi",
    "vulkaninfo",
    "clipboard helper",
    "speech engine",
    "audio player",
    "reap",
    "mcp server",
)


class SpawnDenied(PermissionError):
    """A child outside the runtime allowlist was requested; nothing is started."""


#: Fixed executable basenames (lowercase) each helper kind may start. ``mcp server`` is
#: absent on purpose: its command is whatever the user put in ``[[mcp.servers]]`` and is
#: checked against :func:`allow_mcp_commands` instead.
HELPER_PROGRAMS: dict[str, frozenset[str]] = {
    "llama-server": frozenset({"llama-server", "llama-server.exe"}),
    "nvidia-smi": frozenset({"nvidia-smi", "nvidia-smi.exe"}),
    "vulkaninfo": frozenset({"vulkaninfo", "vulkaninfo.exe"}),
    "clipboard helper": frozenset(
        {"xclip", "xsel", "wl-copy", "wl-paste", "clip", "clip.exe", "pbpaste", "pbcopy"}
    ),
    "speech engine": frozenset({"spd-say", "powershell", "powershell.exe", "pwsh", "pwsh.exe"}),
    "audio player": frozenset(
        {"paplay", "aplay", "ffplay", "paplay.exe", "aplay.exe", "ffplay.exe"}
    ),
    "reap": frozenset({"taskkill", "taskkill.exe"}),
}

_mcp_lock = threading.Lock()
_mcp_commands: frozenset[str] = frozenset()


def allow_mcp_commands(commands: Iterable[str]) -> None:
    """Replace the allowlist of user-configured stdio MCP commands.

    Called with the parsed ``[[mcp.servers]]`` table: the only stdio process the app may
    start is a command the user actually configured. An empty set refuses every launch.
    """
    global _mcp_commands
    with _mcp_lock:
        _mcp_commands = frozenset(str(command) for command in commands if str(command).strip())


def _program_name(program: str) -> str:
    return os.path.basename(program.replace("\\", "/")).lower()


def _require_allowed(argv: Sequence[str], *, kind: str | None = None) -> list[str]:
    """Validate the executable against the allowlist and return a plain argv copy."""
    command = [str(part) for part in argv]
    if not command or not command[0].strip() or "\x00" in command[0]:
        raise SpawnDenied("no executable was named for the child process")
    if kind is not None and kind not in ALLOWED_CHILDREN:
        raise SpawnDenied(f"{kind!r} is not on the spawn allowlist")
    program = command[0]
    if kind == "mcp server":
        with _mcp_lock:
            allowed_commands = _mcp_commands
        if program not in allowed_commands:
            raise SpawnDenied(
                f"MCP server command {program!r} is not in the user's configured allowlist"
            )
        return command
    allowed_names = (
        HELPER_PROGRAMS.get(kind, frozenset())
        if kind is not None
        else frozenset().union(*HELPER_PROGRAMS.values())
    )
    name = _program_name(program)
    if name not in allowed_names:
        label = kind or "helper"
        raise SpawnDenied(
            f"{name!r} is not an allowed {label} "
            f"(allowed: {', '.join(sorted(allowed_names)) or 'none'})"
        )
    return command


@dataclass(frozen=True)
class Result:
    """What a short helper returned, with the output still as bytes."""

    argv: tuple[str, ...]
    returncode: int
    stdout: bytes
    stderr: bytes

    @property
    def ok(self) -> bool:
        """Return True when the helper exited with zero."""
        return self.returncode == 0

    def out(self) -> str:
        """Return stdout decoded the way the clipboard helpers write it."""
        return self.stdout.decode("utf-8", "replace")

    def err(self) -> str:
        """Return stderr decoded and stripped, ready to go into an error message."""
        return self.stderr.decode("utf-8", "replace").strip()


def run(
    argv: Sequence[str],
    *,
    payload: bytes | None = None,
    timeout: float = 5.0,
    kind: str | None = None,
) -> Result:
    """Run a short, read-only helper to completion with its output captured.

    ``payload`` goes to the helper's stdin (the clipboard writers read from there); the
    child never inherits our stdin, so a helper that would wait for input cannot hang the
    app. A timeout raises :class:`subprocess.TimeoutExpired`, which is part of
    :data:`HELPER_ERRORS`. The executable must match the helper allowlist; ``kind``
    narrows the check to one helper group when the caller knows it.
    """
    command = _require_allowed(argv, kind=kind)
    completed = subprocess.run(
        command,
        input=payload,
        stdin=subprocess.DEVNULL if payload is None else None,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    return Result(
        argv=tuple(command),
        returncode=int(completed.returncode),
        stdout=completed.stdout or b"",
        stderr=completed.stderr or b"",
    )


def _no_window() -> int:
    """Return the flag that keeps a console from flashing on Windows, or 0."""
    if sys.platform != "win32":
        return 0
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0))


#: How far below normal the coexistence preset drops the server on POSIX. ``nice`` values
#: are a hint to the scheduler, which is exactly the intent: the game keeps its frames,
#: the server keeps working.
LOW_PRIORITY_NICE = 10

#: Windows spells the same intent as a creation flag instead of an argv prefix.
_LOW_PRIORITY_CLASS = int(getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000))


def prioritised(argv: Sequence[str], low_priority: bool) -> list[str]:
    """Return ``argv`` arranged to run below normal priority.

    On POSIX that is the ``nice`` wrapper, so the child is lowered by the kernel before it
    runs; when ``nice`` is not on the machine the argv comes back untouched, because a
    server that will not start is a worse outcome than one at normal priority. On Windows
    nothing is prefixed: :func:`start_server` passes the priority class instead.
    """
    command = [str(part) for part in argv]
    if not low_priority or sys.platform == "win32":
        return command
    wrapper = shutil.which("nice")
    if not wrapper:
        return command
    return [wrapper, "-n", str(LOW_PRIORITY_NICE), *command]


def start_server(argv: Sequence[str], *, low_priority: bool = False) -> Process:
    """Start the managed ``llama-server`` with its log merged into one pipe.

    The caller reads the pipe line by line into the ring buffer; ``text`` and ``bufsize``
    make that a line at a time instead of a block. ``low_priority`` is the coexistence
    preset's request that the game keep the scheduler's attention.
    """
    command = _require_allowed(argv, kind="llama-server")
    flags = _no_window()
    if low_priority and sys.platform == "win32":  # pragma: no cover - platform specific
        flags |= _LOW_PRIORITY_CLASS
    return subprocess.Popen(
        prioritised(command, low_priority),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        creationflags=flags,
    )


def start_speaker(argv: Sequence[str], text: str | None) -> Process:
    """Start the speech engine, handing it the sentence on stdin when it reads one.

    SAPI reads ``[Console]::In.ReadToEnd()``; ``spd-say`` takes the text as an argument.
    Both are silent: nothing the voice prints may end up in the app's own output.
    """
    process = subprocess.Popen(
        _require_allowed(argv, kind="speech engine"),
        stdin=subprocess.PIPE if text is not None else subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    if text is not None and process.stdin is not None:
        with contextlib.suppress(BrokenPipeError, OSError):
            process.stdin.write(text)
            process.stdin.close()
    return process


def start_player(argv: Sequence[str]) -> Process:
    """Start the audio player for a file the caller already wrote."""
    return subprocess.Popen(
        _require_allowed(argv, kind="audio player"),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _resolve_windows_command(command: str) -> str:
    """Resolve a configured command to an executable path the way the MCP SDK does.

    ``shutil.which`` honours ``PATHEXT``; the extension loop covers a command written
    without one whose executable is a script wrapper (``npx`` → ``npx.cmd``).
    """
    try:
        if found := shutil.which(command):
            return found
        for extension in (".cmd", ".bat", ".exe", ".ps1"):
            if found := shutil.which(f"{command}{extension}"):
                return found
    except OSError:
        pass
    return command


def start_mcp_server(
    argv: Sequence[str],
    *,
    env: Mapping[str, str] | None = None,
    cwd: str | None = None,
    stderr: int | TextIO | None = None,
) -> Process:
    """Start a user-configured stdio MCP server for the MCP client session.

    The command must be one of the commands parsed from the user's validated
    ``[[mcp.servers]]`` table (see :func:`allow_mcp_commands`); a command built anywhere
    else is refused before a child exists. Binary pipes belong to the session, which
    speaks JSON-RPC over them; ``stderr`` goes to the server's log file or is discarded.
    The allowlist check runs on the configured command; only the resolved executable
    path differs on Windows.
    """
    command = _require_allowed(argv, kind="mcp server")
    if sys.platform == "win32":  # pragma: no cover - platform specific
        command[0] = _resolve_windows_command(command[0])
    return subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL if stderr is None else stderr,
        env=dict(env) if env is not None else None,
        cwd=cwd or None,
        creationflags=_no_window(),
    )


def stop_process(process: Process, *, timeout: float = 5.0) -> None:
    """Close a child's stdin, wait briefly, then terminate and kill if it hangs."""
    if process.stdin is not None:
        with contextlib.suppress(OSError, ValueError):
            process.stdin.close()
    with contextlib.suppress(subprocess.TimeoutExpired, OSError):
        process.wait(timeout=timeout)
    if process.poll() is None:
        with contextlib.suppress(OSError):
            process.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired, OSError):
            process.wait(timeout=timeout)
    if process.poll() is None:
        with contextlib.suppress(OSError):
            process.kill()
        with contextlib.suppress(subprocess.TimeoutExpired, OSError):
            process.wait(timeout=1.0)
    for pipe in (process.stdin, process.stdout, process.stderr):
        if pipe is not None:
            with contextlib.suppress(OSError, ValueError):
                pipe.close()


def reap(pid: int, *, timeout: float = 10.0) -> bool:
    """Kill a child left behind by a previous run; True when it was signalled.

    Windows needs ``taskkill /T`` to take the server's children with it; elsewhere
    ``SIGTERM`` is enough and the server has already had its own shutdown path.
    """
    if pid <= 0:
        return False
    if sys.platform == "win32":  # pragma: no cover - platform specific
        completed = run(["taskkill", "/PID", str(pid), "/T", "/F"], timeout=timeout)
        return completed.ok
    os.kill(pid, 15)
    return True
