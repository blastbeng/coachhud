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
    _fields_ = [("res_name", ctypes.c_char_p), ("res_class", ctypes.c_char_p)]


def wayland_reason() -> str | None:
    """Return why capture is impossible, when this is a Wayland session."""
    if sys.platform.startswith("linux") and os.environ.get("WAYLAND_DISPLAY"):
        if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
            return (
                "Wayland session: window capture is not supported; log in with an X11 "
                "session (see docs/window-targeting.md)"
            )
    return None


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
    lib.XFetchName.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_char_p)]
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
    return lib


def _property(lib: ctypes.CDLL, display: int, window: int, name: str) -> bytes:
    """Return one window property as bytes, or b'' when unset."""
    atom = lib.XInternAtom(display, name.encode(), False)
    if not atom:
        return b""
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
        _XA_CARDINAL,
        ctypes.byref(actual_type),
        ctypes.byref(actual_format),
        ctypes.byref(count),
        ctypes.byref(remaining),
        ctypes.byref(data),
    )
    if status != 0 or not data:
        return b""
    try:
        if actual_format.value == 32 and count.value:
            values = ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))
            return b"%d" % values[0]
        return bytes(ctypes.cast(data, ctypes.POINTER(ctypes.c_ubyte))[: count.value])
    finally:
        lib.XFree(data)


def _title(lib: ctypes.CDLL, display: int, window: int) -> str:
    name = ctypes.c_char_p()
    if lib.XFetchName(display, window, ctypes.byref(name)) and name.value:
        try:
            return name.value.decode("utf-8", "replace")
        finally:
            lib.XFree(name)
    raw = _property(lib, display, window, "_NET_WM_NAME")
    return raw.decode("utf-8", "replace")


def _window_class(lib: ctypes.CDLL, display: int, window: int) -> str:
    hint = _XClassHint()
    if not lib.XGetClassHint(display, window, ctypes.byref(hint)):
        return ""
    try:
        return (hint.res_class or b"").decode("utf-8", "replace")
    finally:
        if hint.res_name:
            lib.XFree(hint.res_name)
        if hint.res_class:
            lib.XFree(hint.res_class)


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
    if not lib.XQueryTree(
        display,
        root,
        ctypes.byref(root_return),
        ctypes.byref(parent_return),
        ctypes.byref(children),
        ctypes.byref(count),
    ):
        raise CaptureUnavailable("XQueryTree failed: the X11 server did not answer")
    try:
        return [int(children[index]) for index in range(count.value)]
    finally:
        if children:
            lib.XFree(children)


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
            targets: list[Target] = []
            for window in _children(lib, display, root):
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
                pid = int(_property(lib, display, window, "_NET_WM_PID") or b"0")
                targets.append(
                    Target(
                        handle=f"x11:0x{window:x}",
                        title=title,
                        process=_process_name(pid),
                        window_class=window_class,
                        left=int(attributes.x),
                        top=int(attributes.y),
                        width=int(attributes.width),
                        height=int(attributes.height),
                    )
                )
            return targets
        finally:
            lib.XCloseDisplay(display)


__all__ = ["X11Enumerator", "wayland_reason"]
