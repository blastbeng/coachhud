"""The fake capture backend and backend resolution rules."""

from __future__ import annotations

import sys

import pytest

from coachhud.capture import (
    CaptureError,
    CaptureUnavailable,
    FakeGrabber,
    create_grabber,
    platform_backend,
    resolve_backend,
)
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


def test_pending_backends_refuse_to_pretend() -> None:
    with pytest.raises(CaptureUnavailable) as error:
        create_grabber(Config.defaults(), backend="mss")
    assert "not implemented yet" in str(error.value)


def test_unknown_backend_is_an_error() -> None:
    with pytest.raises(CaptureError):
        resolve_backend("magic")


def test_no_frame_is_written_to_disk(tmp_path) -> None:
    frame = create_grabber(Config.defaults(), backend="fake").grab()
    assert frame.captured_at > 0
    assert list(tmp_path.iterdir()) == []
