"""Windows window enumeration through documented user-mode APIs.

Only metadata is read: title, class, owning process name and the client rectangle.
There is no memory access, no hook and no input of any kind.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from pathlib import Path

from coachhud.capture.base import CaptureUnavailable
from coachhud.capture.targets import MIN_HEIGHT, MIN_WIDTH, Target

#: ``PROCESS_QUERY_LIMITED_INFORMATION``: enough to name the executable, nothing more.
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

#: ``MONITOR_DEFAULTTONEAREST``: the monitor the window is on, without guessing.
_MONITOR_DEFAULTTONEAREST = 2

#: ``DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2``: the same context Qt 6 sets. Without it a
#: command-line process is DPI-unaware, so ``GetClientRect`` reports logical pixels (1588 on
#: a 200% desktop) while the capture API returns the physical surface (3176), and the probe
#: compares two different units.
_DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4

#: ``PROCESS_PER_MONITOR_DPI_AWARE``: the pre-anniversary fallback context.
_PROCESS_PER_MONITOR_DPI_AWARE = 2


def enable_dpi_awareness(load=None) -> bool:
    """Make this process per-monitor DPI aware so window rects match captured pixels.

    Returns True when this call switched the process to per-monitor awareness, False when it
    was already aware (a Qt GUI process), when the platform is not Windows, or when both
    documented APIs are unavailable or refused. Only documented user-mode APIs are used.
    """
    if sys.platform != "win32":
        return False
    loader = load if load is not None else ctypes.WinDLL
    try:
        user32 = loader("user32")
        set_context = user32.SetProcessDpiAwarenessContext
        set_context.argtypes = [ctypes.c_void_p]
        set_context.restype = wintypes.BOOL
        if set_context(_DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2):
            return True
    except (AttributeError, OSError):
        pass
    try:
        shcore = loader("shcore")
        set_awareness = shcore.SetProcessDpiAwareness
        set_awareness.argtypes = [ctypes.c_int]
        set_awareness.restype = ctypes.c_long
        return set_awareness(_PROCESS_PER_MONITOR_DPI_AWARE) == 0
    except (AttributeError, OSError):
        return False


class _MONITORINFO(ctypes.Structure):
    """The part of ``MONITORINFO`` this module reads: the monitor rectangle."""

    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


def classify_window_state(
    *,
    minimized: bool,
    window: tuple[int, int, int, int],
    monitor: tuple[int, int, int, int],
) -> str:
    """Return ``minimized``, ``fullscreen`` or ``ok`` from geometry alone.

    Pure on purpose: the rule that turns a failed grab into a typed pause is proved on
    saved rectangles, because a runner has no window station and no GPU session. A window
    that covers its whole monitor and produced no frame is the exclusive-fullscreen case a
    user-mode grabber cannot read; a window that does not is a plain capture failure.
    """
    if minimized:
        return "minimized"
    width, height = window[2], window[3]
    monitor_width, monitor_height = monitor[2], monitor[3]
    readable = monitor_width > 0 and monitor_height > 0
    if readable and width >= monitor_width and height >= monitor_height:
        return "fullscreen"
    return "ok"


def _api() -> tuple[ctypes.WinDLL, ctypes.WinDLL, type]:
    """Load and type the Win32 functions once, with the callback prototype."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [enum_proc, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetClientRect.restype = wintypes.BOOL
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.ClientToScreen.restype = wintypes.BOOL
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HANDLE
    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MONITORINFO)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL

    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    return user32, kernel32, enum_proc


def _window_text(user32, hwnd) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def _class_name(user32, hwnd) -> str:
    buffer = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buffer, 256)
    return buffer.value


def _process_name(kernel32, pid: int) -> str:
    """Name the executable behind a window, with a limited-information query."""
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return ""
        return Path(buffer.value).name
    finally:
        kernel32.CloseHandle(handle)


def _client_area(user32, hwnd) -> tuple[int, int, int, int]:
    """Return ``left, top, width, height`` of the client area in screen space."""
    rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return (0, 0, 0, 0)
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    point = wintypes.POINT(0, 0)
    if user32.ClientToScreen(hwnd, ctypes.byref(point)):
        return (point.x, point.y, width, height)
    return (0, 0, width, height)


def _window_rect(user32, hwnd) -> tuple[int, int, int, int]:
    """Return ``left, top, width, height`` of the whole window, frame included."""
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return (0, 0, 0, 0)
    return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)


def _monitor_rect(user32, hwnd) -> tuple[int, int, int, int]:
    """Return the rectangle of the monitor the window sits on."""
    monitor = user32.MonitorFromWindow(hwnd, _MONITOR_DEFAULTTONEAREST)
    if not monitor:
        return (0, 0, 0, 0)
    info = _MONITORINFO()
    info.cbSize = ctypes.sizeof(_MONITORINFO)
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return (0, 0, 0, 0)
    rect = info.rcMonitor
    return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)


def window_state(handle: str) -> str:
    """Return the live state of a window handle: ``minimized``, ``fullscreen``, ``ok``/``unknown``.

    Geometry and the iconic flag only, through the same documented user-mode APIs a screen
    recorder uses: no memory access, no hook, no input. ``unknown`` means the handle is not
    a Windows one or the query failed, and the caller falls back to its generic message.
    """
    if sys.platform != "win32" or not handle.startswith("hwnd:"):
        return "unknown"
    try:
        hwnd = int(handle.split(":", 1)[1])
    except (IndexError, ValueError):
        return "unknown"
    enable_dpi_awareness()
    user32, _kernel32, _enum_proc = _api()
    return classify_window_state(
        minimized=bool(user32.IsIconic(hwnd)),
        window=_window_rect(user32, hwnd),
        monitor=_monitor_rect(user32, hwnd),
    )


class Win32Enumerator:
    """Enumerate top-level Windows windows."""

    name = "win32"

    def available(self) -> bool:
        """Return True only on Windows."""
        return sys.platform == "win32"

    def describe(self) -> str:
        """Describe the enumerator for the doctor output."""
        return "Win32 top-level windows (user32), metadata only"

    def list(self) -> list[Target]:
        """Return visible top-level windows with a title and a usable client area."""
        if not self.available():
            raise CaptureUnavailable("Win32 window enumeration needs Windows")

        enable_dpi_awareness()
        user32, kernel32, enum_proc = _api()
        results: list[Target] = []

        def callback(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            title = _window_text(user32, hwnd)
            if not title:
                return True
            left, top, width, height = _client_area(user32, hwnd)
            if width < MIN_WIDTH or height < MIN_HEIGHT:
                return True
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            results.append(
                Target(
                    handle=f"hwnd:{int(hwnd)}",
                    title=title,
                    process=_process_name(kernel32, int(pid.value)),
                    window_class=_class_name(user32, hwnd),
                    left=left,
                    top=top,
                    width=width,
                    height=height,
                    minimized=bool(user32.IsIconic(hwnd)),
                )
            )
            return True

        user32.EnumWindows(enum_proc(callback), 0)
        return results


__all__ = [
    "Win32Enumerator",
    "classify_window_state",
    "enable_dpi_awareness",
    "window_state",
]
