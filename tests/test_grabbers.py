"""Grabbers: region maths, pixel conversion, downscaling and injected backends."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest
from PIL import Image

from coachhud.capture import (
    CaptureError,
    CaptureUnavailable,
    RegionGrabber,
    TargetNotAttached,
    WindowsCaptureGrabber,
)
from coachhud.capture.grabbers import (
    DEFAULT_MAX_WIDTH,
    bgra_to_image,
    display_available,
    downscale,
)
from coachhud.capture.targets import Target

TARGET = Target(
    handle="fake:1",
    title="Game",
    process="game.exe",
    window_class="GameWindow",
    left=40,
    top=20,
    width=640,
    height=360,
)


class _FakeScreen:
    """A minimal stand-in for ``mss`` that returns a known BGRA buffer."""

    def __init__(self, width: int, height: int, colour: tuple[int, int, int]) -> None:
        self.width = width
        self.height = height
        self.colour = colour
        self.requested: dict[str, int] | None = None

    def __enter__(self) -> _FakeScreen:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def grab(self, box: dict[str, int]) -> SimpleNamespace:
        self.requested = box
        red, green, blue = self.colour
        pixel = bytes((blue, green, red, 255))
        return SimpleNamespace(
            bgra=pixel * (self.width * self.height), size=(self.width, self.height)
        )


class _FakeControl:
    """The session control ``windows-capture`` returns from ``start_free_threaded``."""

    def __init__(self, stopped: list[str]) -> None:
        self.stopped = stopped

    def stop(self) -> None:
        self.stopped.append("stopped")


class _FakeCapture:
    """A stand-in for a ``windows_capture`` 2.x session (decorator-based API)."""

    def __init__(self, frame: object | None, stop_called: list[str]) -> None:
        self.frame = frame
        self.stop_called = stop_called
        self.handlers: dict[str, object] = {}

    def event(self, handler):
        self.handlers[handler.__name__] = handler
        return handler

    def start_free_threaded(self) -> _FakeControl:
        control = _FakeControl(self.stop_called)
        frame_handler = self.handlers.get("on_frame_arrived")
        if self.frame is not None and callable(frame_handler):
            frame_handler(self.frame, control)
        return control


def test_downscale_never_upscales() -> None:
    image = Image.new("RGB", (200, 100))
    assert downscale(image, 640) is image


def test_downscale_keeps_the_aspect_ratio() -> None:
    image = Image.new("RGB", (1920, 1080))
    scaled = downscale(image, 960)
    assert scaled.size == (960, 540)


def test_the_default_frame_keeps_a_1440p_window_readable() -> None:
    """The frame is the evidence the coach reasons about, so its default is not cosmetic.

    A 1280-wide cap turned a 2560x1440 quest tracker into shapes and the model answered
    "check the screen for the current objective"; 1920 gives a full 1080p frame instead.
    The schema default and the constant are the same decision, so they are asserted together.
    """
    from coachhud.config.schema import SECTIONS

    field = next(
        f for s in SECTIONS if s.name == "capture" for f in s.fields if f.name == "max_width"
    )
    assert DEFAULT_MAX_WIDTH == 1920
    assert field.default == DEFAULT_MAX_WIDTH
    frame = downscale(Image.new("RGB", (2560, 1440)), DEFAULT_MAX_WIDTH)
    assert frame.size == (1920, 1080)


def test_bgra_conversion_produces_the_expected_pixel() -> None:
    # BGRA for pure red is 00 00 FF FF.
    image = bgra_to_image(bytes((0, 0, 255, 255)) * 4, 2, 2)
    assert image.getpixel((0, 0)) == (255, 0, 0)


def test_bgra_conversion_rejects_a_short_buffer() -> None:
    with pytest.raises(CaptureError):
        bgra_to_image(b"\x00\x00\x00", 2, 2)


def test_region_grabber_uses_the_client_area_and_downscales() -> None:
    screen = _FakeScreen(width=1280, height=720, colour=(0, 128, 255))
    grabber = RegionGrabber(TARGET, max_width=320, sct_factory=lambda: screen)
    frame = grabber.grab()
    assert screen.requested == {"left": 40, "top": 20, "width": 640, "height": 360}
    assert frame.width == 320
    assert frame.height == 180
    assert frame.source == "mss"
    assert frame.image.getpixel((0, 0)) == (0, 128, 255)


def test_region_grabber_reports_an_empty_client_area() -> None:
    grabber = RegionGrabber(Target(handle="x", width=0, height=0), sct_factory=lambda: None)
    with pytest.raises(CaptureError):
        grabber.grab()


def test_region_grabber_marks_a_fallback_visibly() -> None:
    grabber = RegionGrabber(TARGET, fallback_from="windows_capture")
    assert "fallback from windows_capture" in grabber.describe()


def test_windows_capture_converts_a_frame_and_stops_the_session() -> None:
    pixel = bytes((255, 0, 0, 255))  # BGRA blue
    frame = SimpleNamespace(frame_buffer=pixel * 4, width=2, height=2)
    stopped: list[str] = []
    grabber = WindowsCaptureGrabber(
        TARGET, capture_factory=lambda _target: _FakeCapture(frame, stopped)
    )
    captured = grabber.grab()
    assert captured.image.getpixel((0, 0)) == (0, 0, 255)
    assert stopped == ["stopped"]


def test_windows_capture_copies_the_frame_before_stopping_the_session() -> None:
    """Reading the native frame after the session stopped crashed windows_capture."""
    events: list[str] = []
    stopped: list[str] = []

    class Frame:
        width, height = 2, 2

        @property
        def frame_buffer(self):
            # A native view that is only safe to read while the session is alive.
            assert events == ["started"], "the session must still be alive when copied"
            events.append("copied")
            return bytes((255, 0, 0, 255)) * 4

    class Control:
        def stop(self) -> None:
            stopped.append("stopped")
            events.append("stopped")

    class Capture(_FakeCapture):
        def start_free_threaded(self) -> Control:
            events.append("started")
            control = Control()
            self.handlers["on_frame_arrived"](Frame(), control)
            return control

    grabber = WindowsCaptureGrabber(
        TARGET, capture_factory=lambda _target: Capture(Frame(), stopped)
    )
    captured = grabber.grab()

    assert captured.image.getpixel((0, 0)) == (0, 0, 255)
    assert events == ["started", "copied", "stopped"]
    assert stopped == ["stopped"]


def test_windows_capture_reports_a_frame_conversion_failure() -> None:
    """A conversion error raised in the callback surfaces on the caller thread."""
    broken = SimpleNamespace(frame_buffer=None, width=2, height=2)
    grabber = WindowsCaptureGrabber(
        TARGET, capture_factory=lambda _target: _FakeCapture(broken, [])
    )
    with pytest.raises(CaptureError, match="without pixels"):
        grabber.grab()


def test_windows_capture_times_out_with_a_message_that_names_the_window() -> None:
    """A grab that produced no frame says which window and how long it waited.

    The cause is no longer guessed from the wording: a minimized window and an exclusive
    fullscreen one are typed by the backend from the real geometry (``failed_grab_error``),
    and this fake handle is neither, so what remains is the honest generic sentence.
    """
    grabber = WindowsCaptureGrabber(
        TARGET, timeout_s=0.01, capture_factory=lambda _target: _FakeCapture(None, [])
    )
    with pytest.raises(CaptureError) as error:
        grabber.grab()
    message = str(error.value)
    assert "no frame from 'Game'" in message
    assert "0.0s" in message


def test_windows_capture_needs_a_target() -> None:
    with pytest.raises(TargetNotAttached):
        WindowsCaptureGrabber(None).grab()


def test_windows_capture_is_unavailable_off_windows() -> None:
    if sys.platform == "win32":
        pytest.skip("this is the Windows platform check")
    assert WindowsCaptureGrabber(TARGET).available() is False
    with pytest.raises(CaptureUnavailable):
        WindowsCaptureGrabber(TARGET).grab()


def test_display_probe_is_explicit_about_wayland(monkeypatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    available, reason = display_available()
    assert available is False
    assert "Wayland" in reason
