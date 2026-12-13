"""Candidate windows: attachment starts from an explicit list, never a guess.

Enumeration reads window metadata only — title, class, process name and the
client rectangle — through the same user-mode APIs a screen recorder uses. It
never reads process memory, never inspects game files and never synthesises
input: see ``docs/fair-play.md``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from coachhud.capture.base import CaptureError

#: Windows smaller than this are taskbar buttons, tooltips and other noise.
MIN_WIDTH = 160
MIN_HEIGHT = 120


@dataclass(frozen=True)
class Target:
    """One window the user could attach.

    ``handle`` is the native identifier, prefixed with its origin
    (``hwnd:1234``, ``x11:0x3a00007``, ``fake:1001``), so it can be cached in the
    configuration without pretending to be portable across backends.
    """

    handle: str
    title: str = ""
    process: str = ""
    window_class: str = ""
    left: int = 0
    top: int = 0
    width: int = 0
    height: int = 0
    minimized: bool = False

    @property
    def size(self) -> tuple[int, int]:
        """Return the client area size in pixels."""
        return (self.width, self.height)

    @property
    def label(self) -> str:
        """Return the best human name available: title, then process, then handle."""
        return self.title or self.process or self.handle

    def describe(self) -> str:
        """Return a one-line description for the CLI and the picker."""
        state = " (minimized)" if self.minimized else ""
        return (
            f"{self.label} [{self.process or 'unknown process'}] {self.width}x{self.height}{state}"
        )

    def to_dict(self) -> dict[str, object]:
        """Return the target as plain data (CLI output, logs)."""
        return {
            "handle": self.handle,
            "title": self.title,
            "process": self.process,
            "window_class": self.window_class,
            "left": self.left,
            "top": self.top,
            "width": self.width,
            "height": self.height,
            "minimized": self.minimized,
        }


class EnumerationError(CaptureError):
    """The window list cannot be produced on this machine."""


@runtime_checkable
class WindowEnumerator(Protocol):
    """Anything that can list candidate windows."""

    name: str

    def available(self) -> bool:
        """Return True when enumeration can run on the current machine."""

    def describe(self) -> str:
        """Return a short human description of the enumerator."""

    def list(self) -> list[Target]:
        """Return the candidate windows, newest state first."""


class FakeEnumerator:
    """Deterministic windows for tests, CI and ``--self-test``.

    It never touches the display: the list is fixed, so the picker and the CLI
    can be exercised headless.
    """

    name = "fake"

    def __init__(self) -> None:
        self._targets = (
            Target(
                handle="fake:1001",
                title="Fake Game — Practice Arena",
                process="fakegame.exe",
                window_class="FakeGameWindow",
                left=0,
                top=0,
                width=1280,
                height=720,
            ),
            Target(
                handle="fake:1002",
                title="Fake Launcher",
                process="launcher.exe",
                window_class="FakeLauncher",
                left=0,
                top=0,
                width=800,
                height=600,
            ),
            Target(
                handle="fake:1003",
                title="Fake Chat (minimized)",
                process="chat.exe",
                window_class="FakeChat",
                left=0,
                top=0,
                width=420,
                height=300,
                minimized=True,
            ),
        )

    def available(self) -> bool:
        """Always available: this enumerator needs nothing at all."""
        return True

    def describe(self) -> str:
        """Describe the synthetic enumerator for the doctor output."""
        return f"fake enumerator, {len(self._targets)} deterministic windows"

    def list(self) -> list[Target]:
        """Return the fixed windows."""
        return list(self._targets)


def filter_targets(
    targets: list[Target],
    *,
    include_minimized: bool = False,
    min_width: int = MIN_WIDTH,
    min_height: int = MIN_HEIGHT,
) -> list[Target]:
    """Drop minimized windows and noise, keeping what a user could attach."""
    return [
        target
        for target in targets
        if (include_minimized or not target.minimized)
        and target.width >= min_width
        and target.height >= min_height
    ]


__all__ = [
    "MIN_HEIGHT",
    "MIN_WIDTH",
    "EnumerationError",
    "FakeEnumerator",
    "Target",
    "WindowEnumerator",
    "filter_targets",
]
