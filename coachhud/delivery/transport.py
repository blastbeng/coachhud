"""How the overlay reaches the screen, named honestly instead of hoped for.

The panel, the toast and the picker are frameless windows flagged click-through and
no-activate, and that is the whole contract on Windows and X11. On Wayland the contract
adds one thing: anchor the surface to the compositor's layer shell *when it is
available*, and otherwise leave placement to the compositor and say so.

Qt's Wayland plugin exposes no ``zwlr_layer_shell_v1`` surface, and the optional client
binding is not a dependency of this project, so today every session lands on the
frameless window. This module is the single place that answers the question, which is
what lets ``--doctor`` print the path a session really uses instead of calling the
overlay "Wayland" and leaving the rest to the reader.

It imports nothing from Qt on purpose: the doctor and the log read it headless.
"""

from __future__ import annotations

import os
import sys
from importlib.util import find_spec

#: The optional extra that would make anchoring possible, named once so the message and
#: the docs cannot drift apart.
LAYER_SHELL_EXTRA = "layer-shell"


def wayland_session(display: str | None = None) -> bool:
    """Return True when this process is running on a Wayland compositor.

    ``WAYLAND_DISPLAY`` is what the client library sets, and ``XDG_SESSION_TYPE`` covers a
    session whose socket is named differently. The parameter exists so a test can ask the
    question for a session it is not running in.
    """
    if display is not None:
        return display.strip().lower() == "wayland"
    if sys.platform != "linux":
        return False
    if os.environ.get("WAYLAND_DISPLAY", "").strip():
        return True
    return os.environ.get("XDG_SESSION_TYPE", "").strip().lower() == "wayland"


def layer_shell_available() -> bool:
    """Return True only when a ``wlr-layer-shell`` binding is really importable.

    Deliberately strict: the Wayland client binding *and* its protocol package both have
    to resolve, because a half-installed extra cannot anchor anything. Anything that goes
    wrong while probing counts as "not available" — a missing optional extra is a
    reported fallback, never a crash on start-up.
    """
    try:
        return find_spec("pywayland") is not None and find_spec("pywayland.protocol") is not None
    except (ImportError, ValueError):
        return False


def overlay_transport(display: str | None = None) -> str:
    """Describe the overlay path this session uses, in one clause for the doctor."""
    anchored = layer_shell_available()
    if not wayland_session(display):
        return "frameless click-through window"
    if anchored:
        return "frameless click-through window, anchored to the compositor's layer shell"
    return (
        "frameless click-through window, placement decided by the compositor "
        f"(no [{LAYER_SHELL_EXTRA}] binding installed)"
    )


__all__ = [
    "LAYER_SHELL_EXTRA",
    "layer_shell_available",
    "overlay_transport",
    "wayland_session",
]
