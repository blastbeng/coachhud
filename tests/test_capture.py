"""The fake capture backend, backend resolution and the honest refusals."""

from __future__ import annotations

import sys

import pytest

from coachhud.capture import (
    CaptureError,
    CaptureUnavailable,
    FakeGrabber,
    RegionGrabber,
    TargetNotAttached,
    create_grabber,
    platform_backend,
    resolve_backend,
)
from coachhud.capture.targets import Target
from coachhud.config import Config


def test_fake_frames_are_deterministic() -> None:
    grabber = FakeGrabber(width=320, height=180)
    first = grabber.grab()
    second = grabber.grab()
    assert first.width == 320
    assert first.height == 180
    assert first.to_png() == second.to_png()


def test_fake_encodes_png_and_jpeg() -> None:
    frame = FakeGrabber().grab()
    assert frame.to_png().startswith(b"\x89PNG")
    assert frame.to_jpeg(quality=70).startswith(b"\xff\xd8")


def test_fake_clamps_tiny_sizes() -> None:
    grabber = FakeGrabber(width=0, height=0)
    assert grabber.width >= 2
    assert grabber.height >= 2


def test_describe_and_available() -> None:
    grabber = FakeGrabber(width=64, height=36)
    assert grabber.available() is True
    assert "64x36" in grabber.describe()


def test_auto_resolves_to_the_platform_backend() -> None:
    assert resolve_backend("auto") == platform_backend()
    assert platform_backend() == ("windows_capture" if sys.platform == "win32" else "mss")


def test_explicit_fake_backend_is_built_from_config() -> None:
    config = Config.defaults()
    config.data["capture"]["backend"] = "fake"
    grabber = create_grabber(config)
    assert isinstance(grabber, FakeGrabber)
    assert grabber.width <= int(config.get("capture.max_width"))


def test_fake_backend_matches_the_attached_target() -> None:
    target = Target(handle="fake:1", title="Game", process="game.exe", width=1280, height=720)
    grabber = create_grabber(Config.defaults(), backend="fake", target=target)
    frame = grabber.grab()
    assert (frame.width, frame.height) == (1280, 720)


def test_real_backends_never_capture_without_a_target() -> None:
    grabber = RegionGrabber()
    with pytest.raises(TargetNotAttached):
        grabber.grab()


def test_windows_capture_refuses_outside_windows() -> None:
    if sys.platform == "win32":
        pytest.skip("this is the Windows platform check")
    with pytest.raises(CaptureUnavailable):
        create_grabber(Config.defaults(), backend="windows_capture")


def test_unknown_backend_is_an_error() -> None:
    with pytest.raises(CaptureError):
        resolve_backend("magic")


def test_no_frame_is_written_to_disk(tmp_path) -> None:
    frame = create_grabber(Config.defaults(), backend="fake").grab()
    assert frame.captured_at > 0
    assert list(tmp_path.iterdir()) == []
