"""Real capture backends: a window region through ``mss`` or ``windows-capture``.

Both read pixels through the documented, user-mode APIs a screen recorder uses,
in the same session and at the same privilege level: no elevation, no hooking, no
process inspection. ``mss`` grabs the client rectangle of the attached window;
``windows-capture`` uses Windows Graphics Capture. Nothing is captured without an
explicitly attached target.
"""

from __future__ import annotations

import contextlib
import os
import sys
import threading
from typing import TYPE_CHECKING, Any

from PIL import Image

from coachhud.capture.base import (
    CaptureError,
    CaptureUnavailable,
    ExclusiveFullscreen,
    Frame,
    TargetNotAttached,
    now,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from coachhud.capture.targets import Target

#: Longest edge requested from the model, never upscaled. 1920 because the frame is
#: evidence: at 1280 the quest tracker and the item names of a 1440p window blur into
#: shapes and the model answers "check the screen for the objective". Anything wider than
#: this is a token bill with no readability left to buy, and nothing is ever upscaled.
DEFAULT_MAX_WIDTH = 1920


def display_available() -> tuple[bool, str]:
    """Return whether ``mss`` can read a display here, and why not when it cannot.

    This answers for the ``mss`` backend only. A Wayland compositor does not let an
    ordinary client read another window's pixels, so the answer there is "no, use the
    portal": the ``wayland_portal`` backend is the supported path on that session, and
    ``docs/capture/wayland.md`` explains it.
    """
    if sys.platform == "win32":
        return (True, "windows session")
    if sys.platform.startswith("linux"):
        session = os.environ.get("XDG_SESSION_TYPE", "").lower()
        if session == "wayland" and os.environ.get("WAYLAND_DISPLAY"):
            return (
                False,
                "Wayland session: mss cannot read another application's window; use the "
                "wayland_portal backend, which asks the desktop portal (see "
                "docs/capture/wayland.md)",
            )
        display = os.environ.get("DISPLAY", "")
        if not display:
            return (False, "no X11 display (DISPLAY is unset): headless session")
        reason = _xwayland_reason()
        if reason:
            return (False, reason)
        return (True, f"X11 display {display}")
    return (False, f"unsupported platform {sys.platform!r}")


def _xwayland_reason() -> str | None:
    """Ask the X server whether it is Xwayland; probing it must never raise."""
    try:
        from coachhud.capture import _x11

        return _x11.xwayland_reason()
    except Exception:  # a broken probe must not hide a real X11 display
        return None


def downscale(image: Image.Image, max_width: int = DEFAULT_MAX_WIDTH) -> Image.Image:
    """Shrink an image to ``max_width`` keeping the aspect ratio; never upscale."""
    if max_width <= 0 or image.width <= max_width:
        return image
    height = max(1, round(image.height * max_width / image.width))
    return image.resize((max_width, height), Image.Resampling.LANCZOS)


def bgra_to_image(raw: bytes | memoryview, width: int, height: int) -> Image.Image:
    """Convert a BGRA buffer (Windows Graphics Capture, mss) into an RGB image."""
    expected = width * height * 4
    if width <= 0 or height <= 0:
        raise CaptureError(f"invalid frame size {width}x{height}")
    if len(raw) < expected:
        raise CaptureError(
            f"frame buffer is {len(raw)} bytes, expected {expected} for {width}x{height} BGRA"
        )
    return Image.frombytes("RGB", (width, height), bytes(raw[:expected]), "raw", "BGRX")


def _region_box(target: Target) -> dict[str, int]:
    """Return the ``mss`` box for a target's client area."""
    if target.width <= 0 or target.height <= 0:
        raise CaptureError(f"{target.label!r} reports an empty client area")
    return {
        "left": int(target.left),
        "top": int(target.top),
        "width": int(target.width),
        "height": int(target.height),
    }


class RegionGrabber:
    """Grab a window's client rectangle with ``mss`` (X11 and Windows)."""

    name = "mss"

    def __init__(
        self,
        target: Target | None = None,
        *,
        max_width: int = DEFAULT_MAX_WIDTH,
        fallback_from: str = "",
        sct_factory: Any = None,
    ) -> None:
        self.target = target
        self.max_width = int(max_width)
        self.fallback_from = fallback_from
        self._sct_factory = sct_factory

    def available(self) -> bool:
        """Return True when ``mss`` imports and a display is reachable."""
        if self._sct_factory is not None:
            return True
        display, _ = display_available()
        if not display:
            return False
        try:
            import mss  # noqa: F401
        except ImportError:
            return False
        return True

    def describe(self) -> str:
        """Describe the backend, the target and the resolution rule."""
        where = self.target.describe() if self.target else "no window attached"
        note = f" (fallback from {self.fallback_from})" if self.fallback_from else ""
        detail = f"mss region, {where}, downscaled to {self.max_width}px wide at most{note}"
        if not self.available():
            _, reason = display_available()
            detail += f"; unavailable: {reason}"
        return detail

    def grab(self) -> Frame:
        """Capture one frame of the attached target."""
        if self.target is None:
            raise TargetNotAttached(
                "no window is attached: choose one from the picker or with --list-windows"
            )
        if self._sct_factory is None:
            display, reason = display_available()
            if not display:
                raise CaptureUnavailable(reason)
        box = _region_box(self.target)

        try:
            session = self._session()
        except ImportError as exc:
            raise CaptureUnavailable(f"mss is not installed: {exc}") from exc

        try:
            with session as sct:
                shot = sct.grab(box)
                image = bgra_to_image(shot.bgra, int(shot.size[0]), int(shot.size[1]))
        except CaptureError:
            raise
        except Exception as exc:  # backend-specific failures, reported not hidden
            raise CaptureError(f"mss could not capture {self.target.label!r}: {exc}") from exc

        image = downscale(image, self.max_width)
        return Frame(image=image, captured_at=now(), source=self.name)

    def _session(self) -> Any:
        if self._sct_factory is not None:
            return self._sct_factory()
        import mss

        factory = getattr(mss, "MSS", None) or mss.mss
        return factory()


def failed_grab_error(target: Target, timeout_s: float) -> CaptureError:
    """Return the typed error a grab that produced no frame deserves.

    The backend knows the window's state, so the reason is never guessed from a message:
    a minimized window is a lost target, a window that covers its whole monitor is the
    exclusive-fullscreen case a user-mode grabber cannot read, and only the rest is a plain
    capture failure. On a platform where the state cannot be read, the generic error stands.
    """
    state = "unknown"
    if sys.platform == "win32":
        from coachhud.capture._win32 import window_state as read_state

        state = read_state(target.handle)
    if state == "minimized":
        return TargetNotAttached(
            f"{target.label!r} is minimized: restore the window and the coach resumes"
        )
    if state == "fullscreen":
        return ExclusiveFullscreen(
            f"{target.label!r} is in exclusive fullscreen: switch the game to borderless "
            "windowed and the coach resumes"
        )
    return CaptureError(
        f"no frame from {target.label!r} within {timeout_s:.1f}s: the window may be "
        "minimized or showing a protected surface"
    )


class WindowsCaptureGrabber:
    """Grab a window with Windows Graphics Capture (``windows-capture``).

    The library is callback-driven, so the grabber starts one capture session per
    grab and waits briefly for the first frame. The library is imported lazily:
    it exists only on Windows, and the fake/``mss`` paths stay usable without it.
    """

    name = "windows_capture"

    def __init__(
        self,
        target: Target | None = None,
        *,
        max_width: int = DEFAULT_MAX_WIDTH,
        timeout_s: float = 3.0,
        capture_factory: Any = None,
    ) -> None:
        self.target = target
        self.max_width = int(max_width)
        self.timeout_s = float(timeout_s)
        self._capture_factory = capture_factory

    def available(self) -> bool:
        """Return True on Windows when the capture library imports."""
        if self._capture_factory is not None:
            return True
        if sys.platform != "win32":
            return False
        try:
            import windows_capture  # noqa: F401
        except ImportError:
            return False
        return True

    def describe(self) -> str:
        """Describe the backend and the window it would capture."""
        where = self.target.describe() if self.target else "no window attached"
        return (
            f"windows-capture (Windows Graphics Capture), {where}, "
            f"downscaled to {self.max_width}px wide at most"
        )

    def grab(self) -> Frame:
        """Capture one frame, waiting at most ``timeout_s`` for it."""
        if self.target is None:
            raise TargetNotAttached(
                "no window is attached: choose one from the picker or with --list-windows"
            )
        if not self.available():
            raise CaptureUnavailable(
                "windows-capture needs Windows; use the mss backend or the fake backend"
            )

        state: dict[str, Any] = {"image": None, "error": None}
        arrived = threading.Event()

        def on_frame_arrived(frame: Any, _control: Any = None) -> None:
            # Copy the pixels here, inside the callback: windows_capture maps the frame
            # buffer only for the duration of the callback, and keeping the numpy view
            # until after the callback returned corrupted the heap and crashed later in
            # windows_capture.pyd (0xC0000005) during a live session.
            if state["image"] is None and state["error"] is None:
                try:
                    state["image"] = _windows_frame_to_image(frame)
                except Exception as exc:  # kept for the caller thread to raise
                    state["error"] = exc
            arrived.set()

        def on_closed() -> None:
            state["closed"] = True

        capture = self._new_capture()
        capture.event(on_frame_arrived)
        capture.event(on_closed)
        control = None
        try:
            control = capture.start_free_threaded()
            if not arrived.wait(self.timeout_s):
                raise failed_grab_error(self.target, self.timeout_s)
            if state["error"] is not None:
                raise state["error"]
            image = state["image"]
            if image is None:
                raise failed_grab_error(self.target, self.timeout_s)
        finally:
            _stop_capture(capture, control)

        image = downscale(image, self.max_width)
        return Frame(image=image, captured_at=now(), source=self.name)

    def _new_capture(self) -> Any:
        if self._capture_factory is not None:
            return self._capture_factory(self.target)
        import windows_capture

        handle = self.target.handle
        if handle.startswith("hwnd:"):
            return windows_capture.WindowsCapture(
                window_hwnd=int(handle.split(":", 1)[1]),
                cursor_capture=False,
                draw_border=False,
            )
        return windows_capture.WindowsCapture(
            window_name=self.target.title,
            cursor_capture=False,
            draw_border=False,
        )


def _stop_capture(capture: Any, control: Any) -> None:
    """Stop a capture session without letting a backend error mask the real one."""
    for candidate in (control, capture):
        stop = getattr(candidate, "stop", None)
        if callable(stop):
            with contextlib.suppress(Exception):  # backend teardown must not mask errors
                stop()
            return


def _windows_frame_to_image(frame: Any) -> Image.Image:
    """Convert a ``windows_capture`` frame into an RGB image.

    ``frame_buffer`` is a numpy array of shape ``(height, width, 4)`` in BGRA in
    the 2.x series; ``tobytes()`` copies it without touching the native buffer.
    """
    raw = getattr(frame, "frame_buffer", None)
    width = int(getattr(frame, "width", 0) or 0)
    height = int(getattr(frame, "height", 0) or 0)
    if raw is None:
        raise CaptureError("the capture backend returned a frame without pixels")
    if not width or not height:
        size = getattr(frame, "size", None)
        if size:
            width, height = int(size[0]), int(size[1])
    copy = getattr(raw, "tobytes", None)
    data = copy() if callable(copy) else bytes(raw)
    return bgra_to_image(data, width, height)


__all__ = [
    "DEFAULT_MAX_WIDTH",
    "RegionGrabber",
    "WindowsCaptureGrabber",
    "bgra_to_image",
    "display_available",
    "downscale",
]
