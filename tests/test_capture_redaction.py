"""Redaction regions: a chat overlay or a webcam never reaches the model.

The contract asks for redaction regions before anything sees a frame, and the important
part is not the rectangle: it is that the masked pixels are the only ones that exist after
capture, so the preview, the change detector and the request cannot disagree.
"""

from __future__ import annotations

from PIL import Image

from coachhud.capture import FakeGrabber, create_grabber
from coachhud.capture.redaction import (
    Mask,
    RedactingGrabber,
    apply_masks,
    parse_mask,
    parse_masks,
)
from coachhud.capture.replay import ReplayGrabber
from coachhud.config import Config


def test_parse_mask_accepts_a_fraction_and_round_trips() -> None:
    mask = parse_mask("0.72, 0, 0.28, 0.20")
    assert mask == Mask(0.72, 0.0, 0.28, 0.2)
    assert parse_mask(mask.describe()) == mask


def test_parse_mask_rejects_malformed_entries() -> None:
    assert parse_mask("0.1,0.1,0.2") is None  # three numbers
    assert parse_mask("a,b,c,d") is None  # not numbers
    assert parse_mask("0,0,0,0") is None  # empty rectangle
    assert parse_mask("-0.1,0,0.5,0.5") is None  # negative
    assert parse_mask("0.6,0,0.5,0.5") is None  # runs past the right edge
    assert parse_mask("") is None


def test_parse_masks_keeps_the_valid_ones_and_drops_the_rest() -> None:
    masks = parse_masks(["0,0,0.5,0.5", "nonsense", "0.5,0.5,0.5,0.5"])
    assert [mask.describe() for mask in masks] == [
        "0.000,0.000,0.500,0.500",
        "0.500,0.500,0.500,0.500",
    ]


def test_apply_masks_blackens_the_region_and_leaves_the_rest() -> None:
    image = Image.new("RGB", (100, 50), (255, 255, 255))
    masked = apply_masks(image, [Mask(0.0, 0.0, 0.5, 1.0)])

    # The original is untouched: a caller that kept a reference still has the pixels.
    assert image.getpixel((10, 10)) == (255, 255, 255)
    # Everything in the left half is black; the right half is what it was.
    assert masked.getpixel((10, 10)) == (0, 0, 0)
    assert masked.getpixel((60, 10)) == (255, 255, 255)


def test_mask_box_clamps_to_the_frame() -> None:
    # A mask drawn for a larger window still paints something in a smaller frame.
    assert Mask(0.5, 0.5, 0.5, 0.5).box(100, 100) == (50, 50, 100, 100)


def test_factory_wraps_the_backend_when_regions_are_configured() -> None:
    config = Config.defaults()
    config.set("capture.backend", "fake")
    config.set("capture.redaction", ["0,0,1,1"])

    grabber = create_grabber(config)

    assert isinstance(grabber, RedactingGrabber)
    assert "redaction region" in grabber.describe()
    frame = grabber.grab()
    # The whole frame is masked, so every pixel the model could see is black.
    assert frame.image.getextrema() == ((0, 0), (0, 0), (0, 0))


def test_factory_leaves_the_backend_alone_without_regions() -> None:
    config = Config.defaults()
    config.set("capture.backend", "fake")
    grabber = create_grabber(config)
    assert isinstance(grabber, FakeGrabber)


def test_replay_grabber_is_masked_too(tmp_path) -> None:
    # A recording of a real session can hold a chat overlay just like the live window.
    Image.new("RGB", (64, 36), (200, 200, 200)).save(tmp_path / "frame-0000.png")
    config = Config.defaults()
    config.set("capture.redaction", ["0,0,1,1"])

    from coachhud.capture.factory import create_replay_grabber

    grabber = create_replay_grabber(tmp_path, config=config)

    assert isinstance(grabber, RedactingGrabber)
    assert isinstance(grabber.inner, ReplayGrabber)
    assert grabber.grab().image.getextrema() == ((0, 0), (0, 0), (0, 0))
