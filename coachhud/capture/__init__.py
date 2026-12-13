"""Capture backends and the factory that picks one from the configuration.

This milestone ships the ``fake`` backend (tests, CI, ``--self-test``) and the
resolution rules; ``windows_capture`` and ``mss`` are wired in the capture
milestone and refuse to pretend until then.
"""

from __future__ import annotations

import sys

from coachhud.capture.base import (
    CaptureError,
    CaptureUnavailable,
    Frame,
    Grabber,
    TargetNotAttached,
)
from coachhud.capture.fake import FakeGrabber
from coachhud.config import Config

BACKENDS = ("auto", "windows_capture", "mss", "fake")

#: Backends that exist as an interface but not as an implementation yet.
PENDING_BACKENDS = {
    "windows_capture": "lands with the capture milestone (M4)",
    "mss": "lands with the capture milestone (M4)",
}


def platform_backend() -> str:
    """Return the backend ``auto`` means on this platform."""
    return "windows_capture" if sys.platform == "win32" else "mss"


def resolve_backend(name: str) -> str:
    """Resolve ``auto`` to the platform default and reject unknown names."""
    if name == "auto":
        return platform_backend()
    if name not in BACKENDS:
        raise CaptureError(
            f"unknown capture backend {name!r} (allowed: {', '.join(BACKENDS)})"
        )
    return name


def create_grabber(config: Config | None = None, backend: str | None = None) -> Grabber:
    """Build the grabber selected by ``capture.backend``."""
    config = config or Config.defaults()
    chosen = resolve_backend(backend or str(config.get("capture.backend", "auto")))

    if chosen == "fake":
        width = int(config.get("capture.max_width", 640))
        quality = int(config.get("capture.jpeg_quality", 80))
        return FakeGrabber(width=min(width, 640), height=max(2, min(width, 640) * 9 // 16), quality=quality)

    pending = PENDING_BACKENDS.get(chosen)
    if pending:
        raise CaptureUnavailable(
            f"capture backend {chosen!r} is not implemented yet: {pending}; "
            "select the 'fake' backend to try the app without a real window"
        )
    raise CaptureError(f"unknown capture backend {chosen!r}")


__all__ = [
    "BACKENDS",
    "PENDING_BACKENDS",
    "CaptureError",
    "CaptureUnavailable",
    "FakeGrabber",
    "Frame",
    "Grabber",
    "TargetNotAttached",
    "create_grabber",
    "platform_backend",
    "resolve_backend",
]
