"""Clipboard delivery: the last answer on the clipboard.

Copying is an explicit action, never a background monitor: the app writes text the
model produced for the user and it never reads the clipboard back. The platform
clipboard is reached through Qt when a GUI is running, otherwise through the small
command-line helper the desktop already ships.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Sequence
from typing import Protocol

from coachhud.delivery.base import DeliveryError

COMMAND_TIMEOUT_S = 5


class ClipboardBackend(Protocol):
    """Anything that can put text on the system clipboard."""

    name: str

    def copy(self, text: str) -> None: ...


class NullClipboard:
    """No clipboard available: say why instead of pretending it worked."""

    name = "none"

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def copy(self, text: str) -> None:
        """Fail with the reason collected at creation time."""
        raise DeliveryError(self.reason)


class CommandClipboard:
    """Copy through a small platform command that reads stdin."""

    def __init__(self, command: Sequence[str], name: str | None = None) -> None:
        self.command = tuple(command)
        self.name = name or self.command[0]

    def copy(self, text: str) -> None:
        """Run the helper with the answer on stdin."""
        try:
            completed = subprocess.run(
                self.command,
                input=text.encode("utf-8"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=COMMAND_TIMEOUT_S,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise DeliveryError(f"{self.name}: cannot copy to the clipboard: {exc}") from exc
        if completed.returncode != 0:
            detail = completed.stderr.decode("utf-8", "replace").strip() or "no output"
            raise DeliveryError(f"{self.name}: clipboard command failed: {detail}")


class QtClipboard:
    """Copy through QGuiApplication, the clipboard the running app already owns."""

    name = "qt"

    def copy(self, text: str) -> None:
        """Use the Qt clipboard, refusing politely when no application exists."""
        try:
            from PySide6.QtGui import QGuiApplication
        except ImportError as exc:  # pragma: no cover - Qt is a runtime dependency
            raise DeliveryError("Qt is not available for clipboard writes") from exc
        application = QGuiApplication.instance()
        if application is None:
            raise DeliveryError("the Qt clipboard needs a running application")
        clipboard = application.clipboard()
        clipboard.setText(text)


def command_candidates() -> list[tuple[tuple[str, ...], str]]:
    """Return the copy helpers for this platform, in preference order."""
    if sys.platform == "win32":
        return [(("clip",), "clip")]
    if sys.platform == "darwin":
        return [(("pbcopy",), "pbcopy")]
    return [
        (("wl-copy",), "wl-copy"),
        (("xclip", "-selection", "clipboard"), "xclip"),
        (("xsel", "--clipboard", "--input"), "xsel"),
    ]


def create_clipboard(prefer: str = "auto") -> ClipboardBackend:
    """Return a working clipboard backend, or a null one that explains itself."""
    if prefer in {"auto", "qt"}:
        try:
            from PySide6.QtGui import QGuiApplication
        except ImportError:
            application = None
        else:
            application = QGuiApplication.instance()
        if application is not None:
            return QtClipboard()
        if prefer == "qt":
            return NullClipboard("the Qt clipboard needs a running application")

    for command, name in command_candidates():
        if shutil.which(command[0]):
            return CommandClipboard(command, name)
    return NullClipboard(
        "no clipboard helper found: install wl-clipboard, xclip or xsel "
        "(the GUI build uses the Qt clipboard instead)"
    )


__all__ = [
    "ClipboardBackend",
    "CommandClipboard",
    "NullClipboard",
    "QtClipboard",
    "command_candidates",
    "create_clipboard",
]
