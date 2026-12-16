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
* a stale ``llama-server`` left by a crash, reaped by pid.

Two mechanical gates keep this true: ``tests/test_security.py`` fails when any other
module under ``coachhud/`` imports :mod:`subprocess`, and ``scripts/check-hygiene.py``
fails on a spawn call outside this file. A new caller adds a function here and an entry
to that test, or it does not spawn.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass

#: What every helper raises: ``OSError`` when the binary is missing, and the
#: ``subprocess`` family for a timeout or a broken pipe. Call sites catch the tuple and
#: turn it into a sentence the user can act on.
HELPER_ERRORS: tuple[type[BaseException], ...] = (OSError, subprocess.SubprocessError)

#: The type call sites annotate a running child with.
Process = subprocess.Popen

#: Hash of the allowlist above, checked by the import test so the documentation and the
#: code cannot drift apart silently.
ALLOWED_CHILDREN: tuple[str, ...] = (
    "llama-server",
    "nvidia-smi",
    "vulkaninfo",
    "clipboard helper",
    "speech engine",
    "audio player",
    "reap",
)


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
) -> Result:
    """Run a short, read-only helper to completion with its output captured.

    ``payload`` goes to the helper's stdin (the clipboard writers read from there); the
    child never inherits our stdin, so a helper that would wait for input cannot hang the
    app. A timeout raises :class:`subprocess.TimeoutExpired`, which is part of
    :data:`HELPER_ERRORS`.
    """
    command = [str(part) for part in argv]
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
    flags = _no_window()
    if low_priority and sys.platform == "win32":  # pragma: no cover - platform specific
        flags |= _LOW_PRIORITY_CLASS
    return subprocess.Popen(
        prioritised(argv, low_priority),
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
        [str(part) for part in argv],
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
        [str(part) for part in argv],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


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
