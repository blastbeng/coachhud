"""Capture backends: window enumeration, identity and pixel grabbing.

This package is read-only towards the game. It lists window metadata through the
documented user-mode APIs of the desktop, grabs the client area of the window the
user attached explicitly, and never synthesises input or inspects a game process.

``FakeGrabber`` and ``FakeEnumerator`` keep tests, CI and ``--self-test`` fully
offline and headless; ``ReplayGrabber`` plays a recorded frame directory through the
same loop, which is how real footage is validated with no display and no game. The real backends are imported lazily, so importing this
package pulls neither ``mss`` nor ``windows_capture`` nor any platform module.
"""

from __future__ import annotations

from coachhud.capture.base import (
    CaptureError,
    CaptureUnavailable,
    ExclusiveFullscreen,
    Frame,
    Grabber,
    TargetNotAttached,
)
from coachhud.capture.factory import (
    BACKENDS,
    BACKENDS_NEEDING_A_RECORDING,
    RegionGrabber,
    WindowsCaptureGrabber,
    create_enumerator,
    create_grabber,
    create_replay_grabber,
    display_available,
    enumerate_windows,
    is_wayland_session,
    platform_backend,
    resolve_backend,
)
from coachhud.capture.fake import FakeGrabber
from coachhud.capture.file import FileGrabber
from coachhud.capture.identity import (
    Identity,
    IdentityError,
    attach,
    clear_target,
    is_own_window,
    resolve_target,
    store_target,
)
from coachhud.capture.portal import (
    FakeScreenshotClient,
    PortalDenied,
    PortalError,
    PortalScreenshotClient,
    PortalTimeout,
    PortalUnavailable,
    Region,
    WaylandPortalGrabber,
)
from coachhud.capture.replay import (
    ReplayError,
    ReplayExhausted,
    ReplayGrabber,
    frame_paths,
    frames_directory,
)
from coachhud.capture.targets import (
    EnumerationError,
    FakeEnumerator,
    PortalEnumerator,
    Target,
    WindowEnumerator,
    filter_targets,
    is_portal_target,
)

__all__ = [
    "BACKENDS",
    "BACKENDS_NEEDING_A_RECORDING",
    "CaptureError",
    "CaptureUnavailable",
    "EnumerationError",
    "ExclusiveFullscreen",
    "FakeEnumerator",
    "FakeGrabber",
    "FakeScreenshotClient",
    "FileGrabber",
    "Frame",
    "Grabber",
    "Identity",
    "IdentityError",
    "PortalDenied",
    "PortalEnumerator",
    "PortalError",
    "PortalScreenshotClient",
    "PortalTimeout",
    "PortalUnavailable",
    "Region",
    "RegionGrabber",
    "ReplayError",
    "ReplayExhausted",
    "ReplayGrabber",
    "Target",
    "TargetNotAttached",
    "WaylandPortalGrabber",
    "WindowEnumerator",
    "WindowsCaptureGrabber",
    "attach",
    "clear_target",
    "create_enumerator",
    "create_grabber",
    "create_replay_grabber",
    "display_available",
    "enumerate_windows",
    "filter_targets",
    "frame_paths",
    "frames_directory",
    "is_own_window",
    "is_portal_target",
    "is_wayland_session",
    "platform_backend",
    "resolve_backend",
    "resolve_target",
    "store_target",
]
