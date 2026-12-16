"""Capture contract: a grabber returns one :class:`Frame`, nothing else.

A frame is pixels of the attached window plus its size and timestamp. It is never
written to disk unless ``--debug-capture`` was passed, and it never leaves the
machine except as an image sent to the configured provider.
"""

from __future__ import annotations

import io
import time
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from PIL import Image


@dataclass(frozen=True)
class Frame:
    """One captured image of the attached window."""

    image: Image.Image
    captured_at: float = 0.0
    source: str = "unknown"

    @property
    def width(self) -> int:
        """Frame width in pixels."""
        return self.image.width

    @property
    def height(self) -> int:
        """Frame height in pixels."""
        return self.image.height

    def to_png(self) -> bytes:
        """Encode the frame as PNG, losslessly (used by tests and previews)."""
        buffer = io.BytesIO()
        self.image.save(buffer, format="PNG")
        return buffer.getvalue()

    def to_jpeg(self, quality: int = 80) -> bytes:
        """Encode the frame as JPEG for a vision request."""
        buffer = io.BytesIO()
        self.image.convert("RGB").save(buffer, format="JPEG", quality=quality)
        return buffer.getvalue()

    def describe(self) -> str:
        """One-line description for the doctor and the log."""
        return f"{self.source} {self.width}x{self.height} at {self.captured_at:.3f}"


@runtime_checkable
class Grabber(Protocol):
    """Anything that can produce frames of the attached window."""

    name: str

    def available(self) -> bool:
        """Return True when this backend can run on the current machine."""

    def describe(self) -> str:
        """Return a short human description of the backend."""

    def grab(self) -> Frame:
        """Capture one frame."""


class CaptureError(RuntimeError):
    """The capture subsystem cannot produce a frame."""


class CaptureUnavailable(CaptureError):
    """No usable backend: a headless session, Wayland, or a missing dependency."""


class TargetNotAttached(CaptureError):
    """Nothing is attached, so nothing may be captured."""


class ExclusiveFullscreen(CaptureUnavailable):
    """The window is drawn by an exclusive-fullscreen swapchain.

    A documented user-mode grabber cannot read it, so the product asks for borderless
    windowed instead of reporting a capture failure nobody can act on. This is a typed
    condition, not a message: the coaching loop maps it to the pause the UI promises.
    """

    def __init__(self, message: str = "") -> None:
        super().__init__(
            message
            or "the window is in exclusive fullscreen: switch the game to borderless windowed"
        )


def now() -> float:
    """Monotonic-ish capture timestamp (wall clock, for logs)."""
    return time.time()


__all__ = [
    "CaptureError",
    "CaptureUnavailable",
    "Frame",
    "Grabber",
    "TargetNotAttached",
    "now",
]
