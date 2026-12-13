"""Capture backends and the factories that pick one from the configuration.

``auto`` means Windows Graphics Capture on Windows and ``mss`` elsewhere; the
``fake`` backend stays available everywhere for tests, CI and ``--self-test``.
Platform code (``_win32``, ``_x11``) is imported lazily, so the package imports on
any machine.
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
from coachhud.capture.grabbers import RegionGrabber, WindowsCaptureGrabber, display_available
from coachhud.capture.targets import (
    EnumerationError,
    FakeEnumerator,
    Target,
    WindowEnumerator,
    filter_targets,
)
from coachhud.config import Config

BACKENDS = ("auto", "windows_capture", "mss", "fake")

_FAKE_WIDTH = 640


def platform_backend() -> str:
    """Return the backend ``auto`` means on this platform."""
    return "windows_capture" if sys.platform == "win32" else "mss"


def resolve_backend(name: str) -> str:
    """Resolve ``auto`` to the platform default and reject unknown names."""
    if name == "auto":
        return platform_backend()
    if name not in BACKENDS:
        raise CaptureError(f"unknown capture backend {name!r} (allowed: {', '.join(BACKENDS)})")
    return name


def _settings(config: Config | None, backend: str | None) -> tuple[str, int, int]:
    config = config or Config.defaults()
    chosen = resolve_backend(backend or str(config.get("capture.backend", "auto")))
    max_width = int(config.get("capture.max_width", 1280))
    quality = int(config.get("capture.jpeg_quality", 80))
    return chosen, max_width, quality


def create_grabber(
    config: Config | None = None,
    backend: str | None = None,
    target: Target | None = None,
) -> Grabber:
    """Build the grabber selected by ``capture.backend``."""
    chosen, max_width, quality = _settings(config, backend)

    if chosen == "fake":
        width = min(max_width, target.width if target else _FAKE_WIDTH)
        height = target.height if target else max(2, width * 9 // 16)
        return FakeGrabber(width=width, height=height, quality=quality)

    if chosen == "mss":
        return RegionGrabber(target, max_width=max_width)

    if sys.platform != "win32":
        raise CaptureUnavailable(
            "the windows_capture backend needs Windows; use 'mss' or 'fake' instead"
        )

    grabber = WindowsCaptureGrabber(target, max_width=max_width)
    if grabber.available():
        return grabber
    return RegionGrabber(target, max_width=max_width, fallback_from="windows_capture")


def create_enumerator(config: Config | None = None, backend: str | None = None) -> WindowEnumerator:
    """Build the window enumerator that matches the selected capture backend."""
    chosen, _, _ = _settings(config, backend)
    if chosen == "fake":
        return FakeEnumerator()
    if sys.platform == "win32":
        from coachhud.capture._win32 import Win32Enumerator

        return Win32Enumerator()
    from coachhud.capture._x11 import X11Enumerator

    return X11Enumerator()


def enumerate_windows(
    config: Config | None = None,
    backend: str | None = None,
    *,
    include_minimized: bool = False,
) -> list[Target]:
    """Return attachable windows, or explain why none can be listed."""
    enumerator = create_enumerator(config, backend)
    if not enumerator.available():
        display, reason = display_available()
        del display
        raise CaptureUnavailable(
            f"{enumerator.name}: {reason}; the picker needs a capturable desktop session"
        )
    try:
        targets = enumerator.list()
    except CaptureError:
        raise
    except Exception as exc:  # platform API failures are data, not a traceback
        raise EnumerationError(f"{enumerator.name} could not list windows: {exc}") from exc
    return filter_targets(targets, include_minimized=include_minimized)


__all__ = [
    "BACKENDS",
    "CaptureError",
    "CaptureUnavailable",
    "EnumerationError",
    "FakeEnumerator",
    "Frame",
    "Grabber",
    "RegionGrabber",
    "Target",
    "TargetNotAttached",
    "WindowEnumerator",
    "WindowsCaptureGrabber",
    "create_enumerator",
    "create_grabber",
    "display_available",
    "enumerate_windows",
    "platform_backend",
    "resolve_backend",
]
