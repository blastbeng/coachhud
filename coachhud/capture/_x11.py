"""X11 window enumeration with libX11 through ctypes.

Only metadata is read: the window title, the ``WM_CLASS`` hint, the owning process
id and the geometry. The pixels come later, from ``mss``, and only for a window the
user attached explicitly. Wayland is refused with an explanation: an ordinary
client cannot read another window's pixels there.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import sys
from pathlib import Path

from coachhud.capture.base import CaptureUnavailable
from coachhud.capture.targets import MIN_HEIGHT, MIN_WIDTH, Target

_IS_VIEWABLE = 2
_XA_CARDINAL = 6


class _XWindowAttributes(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
        ("border_width", ctypes.c_int),
        ("depth", ctypes.c_int),
        ("visual", ctypes.c_void_p),
        ("root", ctypes.c_ulong),
        ("c_class", ctypes.c_int),
        ("bit_gravity", ctypes.c_int),
        ("win_gravity", ctypes.c_int),
        ("backing_store", ctypes.c_int),
        ("backing_planes", ctypes.c_ulong),
        ("backing_pixel", ctypes.c_ulong),
        ("save_under", ctypes.c_int),
        ("colormap", ctypes.c_ulong),
        ("map_installed", ctypes.c_int),
        ("map_state", ctypes.c_int),
        ("all_event_masks", ctypes.c_long),
        ("your_event_mask", ctypes.c_long),
        ("do_not_propagate_mask", ctypes.c_long),
        ("override_redirect", ctypes.c_int),
        ("screen", ctypes.c_void_p),
    ]


class _XClassHint(ctypes.Structure):
    # Keep the pointers: a ``c_char_p`` field would hand back a Python ``bytes``
    # object, and freeing that address with XFree corrupts the heap.
    _fields_ = [
        ("res_name", ctypes.POINTER(ctypes.c_char)),
        ("res_class", ctypes.POINTER(ctypes.c_char)),
    ]


def wayland_reason() -> str | None:
    """Return why capture is impossible, when this is a Wayland session."""
    if sys.platform.startswith("linux") and os.environ.get("WAYLAND_DISPLAY"):
        if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
            return (
                "Wayland session: window capture is not supported; log in with an X11 "
                "session (see docs/window-targeting.md)"
            )
    return None


def xwayland_reason() -> str | None:
    """Return why an Xwayland display cannot be captured, or None for a real X11 server.

    Xwayland only reads back the windows it owns: a root ``XGetImage`` fails with a
    protocol error. Detecting the ``XWAYLAND`` extension turns that into an actionable
    "use the portal" report instead of an X error, because on a Wayland session the
    ``wayland_portal`` backend is the supported path.
    """
    if not sys.platform.startswith("linux") or not os.environ.get("DISPLAY"):
        return None
    try:
        lib = _library()
    except (CaptureUnavailable, OSError):
        return None
    display = lib.XOpenDisplay(None)
    if not display:
        return None
    try:
        opcode = ctypes.c_int()
        first_event = ctypes.c_int()
        first_error = ctypes.c_int()
        present = lib.XQueryExtension(
            display,
            b"XWAYLAND",
            ctypes.byref(opcode),
            ctypes.byref(first_event),
            ctypes.byref(first_error),
        )
    finally:
        lib.XCloseDisplay(display)
    if not present:
        return None
    return (
        "Xwayland display: the X server only reads back its own windows, so mss cannot "
        "capture another application here; use the wayland_portal backend, which asks the "
        "desktop portal (see docs/capture/wayland.md)"
    )


def _library() -> ctypes.CDLL:
    """Load libX11 with explicit signatures."""
    name = ctypes.util.find_library("X11")
    if not name:
        raise CaptureUnavailable("libX11 is not available on this machine")
    lib = ctypes.CDLL(name)
    lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
    lib.XOpenDisplay.restype = ctypes.c_void_p
    lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
    lib.XCloseDisplay.restype = ctypes.c_int
    lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    lib.XDefaultRootWindow.restype = ctypes.c_ulong
    lib.XQueryTree.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
        ctypes.POINTER(ctypes.c_uint),
    ]
    lib.XQueryTree.restype = ctypes.c_int
    lib.XGetWindowAttributes.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.POINTER(_XWindowAttributes),
    ]
    lib.XGetWindowAttributes.restype = ctypes.c_int
    lib.XFetchName.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_void_p)]
    lib.XFetchName.restype = ctypes.c_int
    lib.XGetClassHint.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_XClassHint)]
    lib.XGetClassHint.restype = ctypes.c_int
    lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    lib.XInternAtom.restype = ctypes.c_ulong
    lib.XGetWindowProperty.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.c_long,
        ctypes.c_long,
        ctypes.c_int,
        ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte)),
    ]
    lib.XGetWindowProperty.restype = ctypes.c_int
    lib.XFree.argtypes = [ctypes.c_void_p]
    lib.XFree.restype = ctypes.c_int
    lib.XQueryExtension.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int),
    ]
    lib.XQueryExtension.restype = ctypes.c_int
    lib.XTranslateCoordinates.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_ulong),
    ]
    lib.XTranslateCoordinates.restype = ctypes.c_int
    lib.XDefaultScreen.argtypes = [ctypes.c_void_p]
    lib.XDefaultScreen.restype = ctypes.c_int
    lib.XDisplayWidth.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.XDisplayWidth.restype = ctypes.c_int
    lib.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.XDisplayHeight.restype = ctypes.c_int
    return lib


def _property(lib: ctypes.CDLL, display: int, window: int, name: str) -> tuple[int, bytes]:
    """Return ``(format, value)`` for one window property; ``(0, b'')`` when unset.

    The type is requested as ``AnyPropertyType``: asking for ``CARDINAL`` for
    ``_NET_WM_NAME`` (which is ``UTF8_STRING``) made the server return nothing.
    A 32-bit property comes back as C ``long`` items, so it is re-encoded as
    little-endian 4-byte words before being handed to the caller.
    """
    atom = lib.XInternAtom(display, name.encode(), False)
    if not atom:
        return (0, b"")
    actual_type = ctypes.c_ulong()
    actual_format = ctypes.c_int()
    count = ctypes.c_ulong()
    remaining = ctypes.c_ulong()
    data = ctypes.POINTER(ctypes.c_ubyte)()
    status = lib.XGetWindowProperty(
        display,
        window,
        atom,
        0,
        1024,
        False,
        0,  # AnyPropertyType
        ctypes.byref(actual_type),
        ctypes.byref(actual_format),
        ctypes.byref(count),
        ctypes.byref(remaining),
        ctypes.byref(data),
    )
    # Read the address out of the pointer's storage: truth-testing a ctypes pointer
    # instance is not a reliable "is it NULL" test, an explicit cast is.
    address = ctypes.cast(data, ctypes.c_void_p).value if status == 0 else None
    if not address or not actual_type.value:
        return (0, b"")
    try:
        if actual_format.value == 8:
            return (8, bytes(ctypes.cast(data, ctypes.POINTER(ctypes.c_ubyte))[: count.value]))
        if actual_format.value == 32:
            values = ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))
            raw = b"".join(int(values[index]).to_bytes(4, "little") for index in range(count.value))
            return (32, raw)
        return (actual_format.value, b"")
    finally:
        lib.XFree(ctypes.c_void_p(address))


def _title(lib: ctypes.CDLL, display: int, window: int) -> str:
    """Return the window title: ``_NET_WM_NAME`` (UTF-8) first, ``WM_NAME`` after."""
    actual_format, raw = _property(lib, display, window, "_NET_WM_NAME")
    if actual_format == 8 and raw:
        return raw.decode("utf-8", "replace")
    name = ctypes.c_void_p()
    if lib.XFetchName(display, window, ctypes.byref(name)) and name.value:
        try:
            return ctypes.string_at(name.value).decode("latin-1", "replace")
        finally:
            lib.XFree(name)
    return ""


def _window_class(lib: ctypes.CDLL, display: int, window: int) -> str:
    """Return the ``WM_CLASS`` class name, freeing the hint Xlib allocated."""
    hint = _XClassHint()
    if not lib.XGetClassHint(display, window, ctypes.byref(hint)):
        return ""
    try:
        if not hint.res_class:
            return ""
        return ctypes.string_at(hint.res_class).decode("utf-8", "replace")
    finally:
        if hint.res_name:
            lib.XFree(hint.res_name)
        if hint.res_class:
            lib.XFree(hint.res_class)


def _window_pid(lib: ctypes.CDLL, display: int, window: int) -> int:
    """Return the owning pid from ``_NET_WM_PID``, or 0 when the window has none."""
    actual_format, raw = _property(lib, display, window, "_NET_WM_PID")
    if actual_format != 32 or len(raw) < 4:
        return 0
    return int.from_bytes(raw[:4], "little")


def _cardinals(raw: bytes) -> list[int]:
    """Decode a 32-bit X property into the list of its values."""
    return [int.from_bytes(raw[index : index + 4], "little") for index in range(0, len(raw) - 3, 4)]


def _client_list(lib: ctypes.CDLL, display: int, root: int) -> list[int]:
    """Return ``_NET_CLIENT_LIST``: the clients a reparenting window manager owns.

    Asking the window manager beats walking ``XQueryTree``: on a desktop whose
    windows are reparented into decoration frames the root's children are the
    frames, and their class and pid belong to the window manager, not the game.
    """
    actual_format, raw = _property(lib, display, root, "_NET_CLIENT_LIST")
    if actual_format != 32:
        return []
    return _cardinals(raw)


def _client_window(lib: ctypes.CDLL, display: int, window: int) -> int:
    """Return ``window`` or, when it is a frame, its first child that has a class."""
    if _window_class(lib, display, window):
        return window
    for child in _children(lib, display, window):
        if _window_class(lib, display, child):
            return child
    return window


def _absolute_origin(lib: ctypes.CDLL, display: int, window: int, root: int) -> tuple[int, int]:
    """Translate a client's top-left corner into root coordinates."""
    x = ctypes.c_int()
    y = ctypes.c_int()
    child = ctypes.c_ulong()
    if not lib.XTranslateCoordinates(
        display, window, root, 0, 0, ctypes.byref(x), ctypes.byref(y), ctypes.byref(child)
    ):
        return (0, 0)
    return (int(x.value), int(y.value))


def _screen_size(lib: ctypes.CDLL, display: int) -> tuple[int, int]:
    """Return the pixel size of the default screen."""
    screen = lib.XDefaultScreen(display)
    return (int(lib.XDisplayWidth(display, screen)), int(lib.XDisplayHeight(display, screen)))


def _process_name(pid: int) -> str:
    """Name the executable behind a pid, reading only ``/proc/<pid>/comm``."""
    if pid <= 0:
        return ""
    try:
        return (Path("/proc") / str(pid) / "comm").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _children(lib: ctypes.CDLL, display: int, root: int) -> list[int]:
    root_return = ctypes.c_ulong()
    parent_return = ctypes.c_ulong()
    children = ctypes.POINTER(ctypes.c_ulong)()
    count = ctypes.c_uint()
    status = lib.XQueryTree(
        display,
        root,
        ctypes.byref(root_return),
        ctypes.byref(parent_return),
        ctypes.byref(children),
        ctypes.byref(count),
    )
    if not status:
        raise CaptureUnavailable("XQueryTree failed: the X11 server did not answer")
    address = ctypes.cast(children, ctypes.c_void_p).value
    if not address:
        return []
    try:
        values = ctypes.cast(ctypes.c_void_p(address), ctypes.POINTER(ctypes.c_ulong))
        return [int(values[index]) for index in range(count.value)]
    finally:
        lib.XFree(ctypes.c_void_p(address))


class X11Enumerator:
    """Enumerate top-level X11 windows through libX11."""

    name = "x11"

    def available(self) -> bool:
        """Return True in an X11 session with libX11 reachable."""
        if not sys.platform.startswith("linux") or wayland_reason() is not None:
            return False
        if not os.environ.get("DISPLAY"):
            return False
        try:
            _library()
        except (CaptureUnavailable, OSError):
            return False
        return True

    def describe(self) -> str:
        """Describe the enumerator for the doctor output."""
        return "X11 top-level windows (libX11), metadata only"

    def list(self) -> list[Target]:
        """Return viewable top-level windows with a usable client area."""
        reason = wayland_reason()
        if reason is not None:
            raise CaptureUnavailable(reason)
        if not os.environ.get("DISPLAY"):
            raise CaptureUnavailable("no X11 display (DISPLAY is unset): headless session")

        lib = _library()
        display = lib.XOpenDisplay(None)
        if not display:
            raise CaptureUnavailable(f"cannot open X11 display {os.environ.get('DISPLAY')!r}")
        try:
            root = lib.XDefaultRootWindow(display)
            screen_width, screen_height = _screen_size(lib, display)
            candidates = _client_list(lib, display, root)
            if not candidates:
                candidates = [
                    _client_window(lib, display, w) for w in _children(lib, display, root)
                ]
            targets: list[Target] = []
            for window in candidates:
                attributes = _XWindowAttributes()
                if not lib.XGetWindowAttributes(display, window, ctypes.byref(attributes)):
                    continue
                if attributes.map_state != _IS_VIEWABLE or attributes.override_redirect:
                    continue
                if attributes.width < MIN_WIDTH or attributes.height < MIN_HEIGHT:
                    continue
                title = _title(lib, display, window)
                window_class = _window_class(lib, display, window)
                if not title and not window_class:
                    continue
                # Client coordinates are relative to the decoration frame: translate
                # them to the root, then keep the grab inside the screen.
                origin_x, origin_y = _absolute_origin(lib, display, window, root)
                left = max(0, min(origin_x, screen_width - 1))
                top = max(0, min(origin_y, screen_height - 1))
                width = min(int(attributes.width), screen_width - left)
                height = min(int(attributes.height), screen_height - top)
                if width < MIN_WIDTH or height < MIN_HEIGHT:
                    continue
                pid = _window_pid(lib, display, window)
                targets.append(
                    Target(
                        handle=f"x11:0x{window:x}",
                        title=title,
                        process=_process_name(pid),
                        window_class=window_class,
                        left=left,
                        top=top,
                        width=width,
                        height=height,
                    )
                )
            return targets
        finally:
            lib.XCloseDisplay(display)


__all__ = ["X11Enumerator", "wayland_reason"]
