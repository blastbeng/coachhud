"""Capture backends: window enumeration, identity and pixel grabbing.

This package is read-only towards the game. It lists window metadata through the
documented user-mode APIs of the desktop, grabs the client area of the window the
user attached explicitly, and never synthesises input or inspects a game process.

``FakeGrabber`` and ``FakeEnumerator`` keep tests, CI and ``--self-test`` fully
offline and headless. The real backends are imported lazily, so importing this
package pulls neither ``mss`` nor ``windows_capture`` nor any platform module.
"""

from __future__ import annotations

from coachhud.capture.base import (
    CaptureError,
    CaptureUnavailable,
    Frame,
    Grabber,
    TargetNotAttached,
)
from coachhud.capture.factory import (
    BACKENDS,
    RegionGrabber,
    WindowsCaptureGrabber,
    create_enumerator,
    create_grabber,
    display_available,
    enumerate_windows,
    platform_backend,
    resolve_backend,
)
from coachhud.capture.fake import FakeGrabber
from coachhud.capture.identity import (
    Identity,
    IdentityError,
    attach,
    resolve_target,
    store_target,
)
from coachhud.capture.targets import (
    EnumerationError,
    FakeEnumerator,
    Target,
    WindowEnumerator,
    filter_targets,
)

__all__ = [
    "BACKENDS",
    "CaptureError",
    "CaptureUnavailable",
    "EnumerationError",
    "FakeEnumerator",
    "FakeGrabber",
    "Frame",
    "Grabber",
    "Identity",
    "IdentityError",
    "RegionGrabber",
    "Target",
    "TargetNotAttached",
    "WindowEnumerator",
    "WindowsCaptureGrabber",
    "attach",
    "create_enumerator",
    "create_grabber",
    "display_available",
    "enumerate_windows",
    "filter_targets",
    "platform_backend",
    "resolve_backend",
    "resolve_target",
    "store_target",
]
