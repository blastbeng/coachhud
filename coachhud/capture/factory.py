"""Capture backends and the factories that pick one from the configuration.

``auto`` means Windows Graphics Capture on Windows, the desktop portal on a Wayland
session (the compositor does not let a client read another window) and ``mss`` on X11;
the ``fake`` backend stays available everywhere for tests, CI and ``--self-test``, and
``replay`` plays a recorded frame directory through the same loop with no display at all.
Platform code (``_win32``, ``_x11``, ``portal``) is imported lazily, so the package
imports on any machine.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from coachhud.capture.base import (
    CaptureError,
    CaptureUnavailable,
    Frame,
    Grabber,
    TargetNotAttached,
)
from coachhud.capture.fake import FakeGrabber
from coachhud.capture.grabbers import (
    DEFAULT_MAX_WIDTH,
    RegionGrabber,
    WindowsCaptureGrabber,
    display_available,
)
from coachhud.capture.portal import PortalError, Region, WaylandPortalGrabber
from coachhud.capture.portal_stream import ScreenCastStream, StreamClient
from coachhud.capture.redaction import RedactingGrabber, parse_masks
from coachhud.capture.replay import ReplayGrabber, frames_directory
from coachhud.capture.targets import (
    EnumerationError,
    FakeEnumerator,
    PortalEnumerator,
    Target,
    WindowEnumerator,
    filter_targets,
)
from coachhud.config import Config

BACKENDS = ("auto", "windows_capture", "mss", "wayland_portal", "fake", "replay")

#: The backend that cannot be built from the configuration alone: a recording has to be
#: named by the caller (``--replay <frames-dir>``, ``scripts/coach-replay.py``).
BACKENDS_NEEDING_A_RECORDING = ("replay",)

_FAKE_WIDTH = 640


def is_wayland_session() -> bool:
    """Return True when this is a Wayland session, where only the portal can capture."""
    return (
        bool(os.environ.get("WAYLAND_DISPLAY"))
        or os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
    )


def platform_backend() -> str:
    """Return the backend ``auto`` means on this platform."""
    if sys.platform == "win32":
        return "windows_capture"
    if sys.platform.startswith("linux") and is_wayland_session():
        return "wayland_portal"
    return "mss"


def resolve_backend(name: str) -> str:
    """Resolve ``auto`` to the platform default and reject unknown names."""
    if name == "auto":
        return platform_backend()
    if name not in BACKENDS:
        raise CaptureError(f"unknown capture backend {name!r} (allowed: {', '.join(BACKENDS)})")
    return name


def _settings(config: Config | None, backend: str | None) -> tuple[str, int, int]:
    config = config or Config.defaults()
    requested = backend or str(config.get("capture.backend", "auto"))
    chosen = resolve_backend(requested)
    max_width = int(config.get("capture.max_width", DEFAULT_MAX_WIDTH))
    quality = int(config.get("capture.jpeg_quality", 80))
    return chosen, max_width, quality


def _region(config: Config) -> Region | None:
    """Return the configured crop of the output, if any."""
    return Region.parse(str(config.get("capture.region", "") or ""))


def _portal_timeout(config: Config) -> float:
    return float(config.get("capture.portal_timeout", 20) or 20)


def _live_stream(config: Config) -> StreamClient | None:
    """Return the ScreenCast stream to prefer on Wayland, or None when it is switched off.

    The client is built lazily: nothing touches the session bus, and nothing imports
    GStreamer, until the first frame is requested. A machine without the optional extra
    therefore pays nothing and falls back to one screenshot per request, with the reason
    reported by :meth:`WaylandPortalGrabber.describe`.
    """
    if not bool(config.get("capture.stream", True)):
        return None
    return ScreenCastStream(timeout=_portal_timeout(config))


def _redacting(config: Config | None, grabber: Grabber) -> Grabber:
    """Wrap ``grabber`` in the redaction masks of the configuration, when there are any.

    The mask is applied here, at the factory, so every consumer — preview, change detector,
    coaching tick, request — reads the same masked frame and there is no second path that
    could send the original.
    """
    masks = parse_masks((config or Config.defaults()).get("capture.redaction", []) or [])
    if not masks:
        return grabber
    return RedactingGrabber(grabber, masks)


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
        return _redacting(config, FakeGrabber(width=width, height=height, quality=quality))

    if chosen == "mss":
        return _redacting(config, RegionGrabber(target, max_width=max_width))

    if chosen == "replay":
        raise CaptureError(
            "the replay backend plays a recorded frame directory: name it with "
            "`coachhud --replay <frames-dir>` or `scripts/coach-replay.py --frames <dir>`"
        )

    if chosen == "wayland_portal":
        settings = config or Config.defaults()
        return _redacting(
            config,
            WaylandPortalGrabber(
                target,
                max_width=max_width,
                region=_region(settings),
                timeout=_portal_timeout(settings),
                stream=_live_stream(settings),
            ),
        )

    if sys.platform != "win32":
        raise CaptureUnavailable(
            "the windows_capture backend needs Windows; use 'mss' or 'fake' instead"
        )

    grabber = WindowsCaptureGrabber(target, max_width=max_width)
    if grabber.available():
        return _redacting(config, grabber)
    return _redacting(
        config, RegionGrabber(target, max_width=max_width, fallback_from="windows_capture")
    )


def create_replay_grabber(
    directory: str | Path,
    *,
    fps: float = 1.0,
    config: Config | None = None,
) -> ReplayGrabber:
    """Build the grabber that plays one recording, downscaled like the live path."""
    config = config or Config.defaults()
    return _redacting(
        config,
        ReplayGrabber(
            frames_directory(directory),
            fps=fps,
            max_width=int(config.get("capture.max_width", DEFAULT_MAX_WIDTH) or 0),
        ),
    )


def create_enumerator(config: Config | None = None, backend: str | None = None) -> WindowEnumerator:
    """Build the window enumerator that matches the selected capture backend."""
    chosen, _, _ = _settings(config, backend)
    if chosen in {"fake", "replay"}:
        # A recording has no windows: a picker over one would be a lie, and the harness
        # never needs a target list — it is attached to the folder it was given.
        return FakeEnumerator()
    if chosen == "wayland_portal":
        return PortalEnumerator(region=_region(config or Config.defaults()))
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
    "BACKENDS_NEEDING_A_RECORDING",
    "CaptureError",
    "CaptureUnavailable",
    "EnumerationError",
    "FakeEnumerator",
    "Frame",
    "Grabber",
    "PortalEnumerator",
    "PortalError",
    "RegionGrabber",
    "Target",
    "TargetNotAttached",
    "WindowEnumerator",
    "WindowsCaptureGrabber",
    "create_enumerator",
    "create_grabber",
    "create_replay_grabber",
    "display_available",
    "enumerate_windows",
    "is_wayland_session",
    "platform_backend",
    "resolve_backend",
]
