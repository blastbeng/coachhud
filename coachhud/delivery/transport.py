"""How the overlay reaches the screen, named honestly instead of hoped for.

The panel, the toast and the picker are frameless windows flagged click-through and
no-activate, and that is the whole contract on Windows and X11. On Wayland the contract
adds one thing: anchor the surface to the compositor's layer shell *when it is
available*, and otherwise leave placement to the compositor and say so.

Qt's Wayland plugin exposes no ``zwlr_layer_shell_v1`` surface, so the anchored path
is optional by construction: the ``[layer-shell]`` extra brings the ``pywayland``
client and the protocol module, and the compositor has to advertise the global. When
both hold, :mod:`coachhud.delivery.layer_shell` opens its own layer surface with a
shared-memory buffer; when either is missing, the panel stays the frameless window and
this module says which of the two reasons applied — which is what lets ``--doctor``
print the path a session really uses instead of calling the overlay "Wayland" and
leaving the rest to the reader.

It imports nothing from Qt on purpose: the doctor and the log read it headless.
"""

from __future__ import annotations

import importlib
import os
import sys
from importlib.util import find_spec
from types import ModuleType

#: The optional extra that makes anchoring possible, named once so the message and
#: the docs cannot drift apart.
LAYER_SHELL_EXTRA = "layer-shell"

#: The protocol interface a compositor has to advertise; wlroots, sway, Hyprland, river
#: and KDE's KWin all expose it.
LAYER_SHELL_GLOBAL = "zwlr_layer_shell_v1"

#: Where the generated protocol bindings have lived in pywayland releases.
_PROTOCOL_MODULES = (
    "pywayland.protocol.wlr_layer_shell_unstable_v1",
    "pywayland.protocol.zwlr_layer_shell_unstable_v1",
    "pywayland.protocol.wlr_layer_shell_v1",
)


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


def layer_shell_protocol() -> ModuleType | None:
    """Return the module carrying the layer-shell protocol bindings, or ``None``.

    Both halves are required: the ``pywayland`` client and a generated protocol module
    that defines ``ZwlrLayerShellV1`` and ``ZwlrLayerSurfaceV1``. A half-installed extra
    cannot anchor anything, so it is reported as "not available" instead of failing on
    the first answer.
    """
    try:
        if find_spec("pywayland") is None:
            return None
    except (ImportError, ValueError):
        return None
    for name in _PROTOCOL_MODULES:
        try:
            module = importlib.import_module(name)
        except Exception:  # optional extra: any import failure means "not available"
            continue
        if hasattr(module, "ZwlrLayerShellV1") and hasattr(module, "ZwlrLayerSurfaceV1"):
            return module
    return None


def layer_shell_available() -> bool:
    """Return True only when the ``wlr-layer-shell`` binding is really importable.

    Deliberately strict: the Wayland client binding *and* its protocol package both have
    to resolve, because a half-installed extra cannot anchor anything. Anything that goes
    wrong while probing counts as "not available" — a missing optional extra is a
    reported fallback, never a crash on start-up.
    """
    try:
        if find_spec("pywayland") is None:
            return False
        if find_spec("pywayland.protocol") is None:
            return False
    except (ImportError, ValueError):
        return False
    try:
        return layer_shell_protocol() is not None
    except Exception:
        return False


def compositor_advertises_layer_shell() -> bool:
    """Return True when the running compositor's registry lists the layer-shell global.

    The probe opens a short-lived Wayland connection of its own, reads the registry and
    disconnects; any failure (no socket, denied, old binding API) means "not advertised"
    rather than an exception on the doctor or panel path.
    """
    try:
        from pywayland.client import Display
    except Exception:
        return False
    display = None
    try:
        display = Display()
        display.connect()
        registry = display.get_registry()
        found: list[bool] = []

        def _on_global(_registry, _name: int, interface: str, _version: int) -> None:
            if interface == LAYER_SHELL_GLOBAL:
                found.append(True)

        registry.dispatcher["global"] = _on_global
        display.roundtrip()
        return bool(found)
    except Exception:
        return False
    finally:
        if display is not None:
            try:
                display.disconnect()
            except Exception:
                pass


def overlay_backend(display: str | None = None) -> str:
    """Return ``"layer-shell"`` when the anchored path can run, else ``"frameless"``."""
    if not wayland_session(display):
        return "frameless"
    if not layer_shell_available():
        return "frameless"
    try:
        if compositor_advertises_layer_shell():
            return "layer-shell"
    except Exception:
        return "frameless"
    return "frameless"


def overlay_transport(display: str | None = None) -> str:
    """Describe the overlay path this session uses, in one clause for the doctor."""
    if not wayland_session(display):
        return "frameless click-through window"
    if overlay_backend(display) == "layer-shell":
        return "frameless click-through window, anchored to the compositor's layer shell"
    if not layer_shell_available():
        return (
            "frameless click-through window, placement decided by the compositor "
            f"(no [{LAYER_SHELL_EXTRA}] binding installed)"
        )
    return (
        "frameless click-through window, placement decided by the compositor "
        f"(the compositor does not advertise {LAYER_SHELL_GLOBAL})"
    )


__all__ = [
    "LAYER_SHELL_EXTRA",
    "LAYER_SHELL_GLOBAL",
    "compositor_advertises_layer_shell",
    "layer_shell_available",
    "layer_shell_protocol",
    "overlay_backend",
    "overlay_transport",
    "wayland_session",
]
