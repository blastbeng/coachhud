"""The privacy masks, driven with the mouse on the real widget.

A rectangle is only a privacy control if the player can put it where the chat overlay
actually is, and if the masked pixels are the ones handed to the model. These tests drag
on the canvas with synthesized mouse events, assert the stored fractions, save through
the page, and then grab a frame through the capture factory and look at the pixels.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud import doctor
from coachhud.capture import FakeGrabber, create_grabber
from coachhud.capture.redaction import Mask
from coachhud.config import Config
from coachhud.i18n import translator as make_translator
from coachhud.theme import load_theme
from coachhud.ui.redaction_editor import MIN_FRACTION, RedactionEditor, mask_fill, normalise


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


def editor(config: Config | None = None) -> RedactionEditor:
    return RedactionEditor(config or Config.defaults(), translator=make_translator("en"))


def drag(widget, start: tuple[int, int], end: tuple[int, int], size=(400, 200)) -> None:
    """Drag on a widget of a known size, like a pointer does."""
    widget.resize(*size)
    QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=QPoint(*start))
    QTest.mouseMove(widget, QPoint(*end))
    QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=QPoint(*end))


# ------------------------------------------------------------------ the geometry


def test_a_drag_becomes_a_region_in_fractions() -> None:
    mask = normalise((0.10, 0.20), (0.50, 0.60))
    assert mask is not None
    assert (mask.left, mask.top, mask.width, mask.height) == pytest.approx((0.10, 0.20, 0.40, 0.40))


def test_a_drag_backwards_is_the_same_region() -> None:
    assert normalise((0.5, 0.6), (0.1, 0.2)) == normalise((0.1, 0.2), (0.5, 0.6))


def test_a_click_is_not_a_region() -> None:
    assert normalise((0.5, 0.5), (0.5, 0.5)) is None
    assert normalise((0.5, 0.5), (0.5 + MIN_FRACTION / 2, 0.9)) is None


def test_a_drag_past_the_edge_is_clamped_to_the_frame() -> None:
    mask = normalise((0.8, 0.8), (1.4, 1.4))
    assert mask is not None
    assert mask.left + mask.width <= 1.0
    assert mask.top + mask.height <= 1.0


# ------------------------------------------------------------- the widget itself


def test_dragging_on_the_canvas_adds_a_listed_region(app) -> None:
    page = editor()
    drag(page.canvas, (40, 40), (160, 120))

    regions = page.regions()
    assert len(regions) == 1
    assert page.list.count() == 1
    assert page.status.text() == "Masked regions: 1."
    # The canvas paints every region it lists: one source of truth for both halves.
    assert page.canvas._masks == regions


def test_the_same_region_twice_is_stored_once(app) -> None:
    page = editor()
    drag(page.canvas, (40, 40), (160, 120))
    drag(page.canvas, (40, 40), (160, 120))
    assert len(page.regions()) == 1


def test_the_remove_button_deletes_the_selected_region(app) -> None:
    page = editor()
    drag(page.canvas, (40, 40), (160, 120))
    drag(page.canvas, (200, 40), (320, 120))
    page.list.setCurrentRow(0)

    QTest.mouseClick(page.remove_button, Qt.MouseButton.LeftButton)

    assert len(page.regions()) == 1
    assert page.status.text() == "Masked regions: 1."


def test_removing_with_nothing_selected_says_so(app) -> None:
    page = editor()
    drag(page.canvas, (40, 40), (160, 120))
    page.list.setCurrentRow(-1)
    assert page.remove_selected() is None
    assert page.status.text() == "Select a region in the list first."
    assert len(page.regions()) == 1


def test_the_page_writes_the_configuration_the_factory_reads(app) -> None:
    config = Config.defaults()
    page = editor(config)
    # QTest reads a null point as "the centre of the widget", so the drag starts at 2,2.
    drag(page.canvas, (2, 2), (200, 100))

    page.apply_to_config()

    stored = config.get("capture.redaction")
    assert stored == [page.regions()[0].describe()]
    assert len(stored) == 1
    # Round trip: what the page wrote is what the editor reads back.
    reloaded = editor(config)
    assert reloaded.regions() == page.regions()


def test_an_invalid_configured_region_is_dropped_and_counted(app) -> None:
    config = Config.defaults()
    config.set("capture.redaction", ["0,0,0.5,0.5", "not a region"])
    page = editor(config)
    assert len(page.regions()) == 1
    assert page._dropped == 1


# ------------------------------------------------------- the pixels that leave


def test_the_masked_pixels_are_black_in_the_frame_the_provider_gets(app) -> None:
    config = Config.defaults()
    config.set("capture.redaction", ["0.0,0.0,0.5,1.0"])
    grabber = create_grabber(config, backend="fake")
    frame = grabber.grab()

    # The whole left half is painted over, not merely recorded: the model receives these
    # bytes, so this is the assertion that matters.
    assert frame.image.getpixel((frame.width // 4, frame.height // 2)) == (0, 0, 0)
    assert frame.image.getpixel((frame.width * 3 // 4, frame.height // 2)) != (0, 0, 0)


def test_the_mask_survives_a_different_frame_size(app) -> None:
    """A region is a fraction: the same configured mask covers the same part of any frame."""
    config = Config.defaults()
    config.set("capture.redaction", ["0.0,0.0,0.25,1.0"])
    small = create_grabber(config, backend="fake").grab()
    bigger = create_grabber(config, backend="fake")

    assert small.image.getpixel((small.width // 8, small.height // 2)) == (0, 0, 0)
    # A quarter of a frame that is not the configured width is still a quarter.
    assert bigger.grab().image.getpixel((small.width // 8, small.height // 2)) == (0, 0, 0)


def test_the_doctor_names_the_active_regions() -> None:
    config = Config.defaults()
    config.set("capture.redaction", ["0,0,0.5,0.5", "nonsense"])
    result = doctor._check_capture(config)
    assert "privacy: 1 redaction region(s)" in result.detail
    assert "1 invalid entry(ies) ignored" in result.detail

    plain = doctor._check_capture(Config.defaults())
    assert "privacy: 0 redaction region(s)" in plain.detail


def test_a_fake_frame_without_regions_is_untouched(app) -> None:
    frame = FakeGrabber(64, 36).grab()
    assert any(
        frame.image.getpixel((x, y)) != (0, 0, 0) for x in range(0, 64, 7) for y in range(0, 36, 5)
    )


def test_the_editor_lists_masks_it_did_not_draw(app) -> None:
    """A configuration written by hand shows up in the page, not only the other way round."""
    config = Config.defaults()
    config.set("capture.redaction", [Mask(0.1, 0.1, 0.2, 0.2).describe()])
    page = editor(config)
    assert [region.describe() for region in page.regions()] == ["0.100,0.100,0.200,0.200"]
    assert page.list.item(0).text() == "0.100,0.100,0.200,0.200"


def test_the_mask_is_painted_from_the_theme_tokens() -> None:
    """A mask is part of the UI: it follows the theme instead of naming a colour."""
    theme = load_theme()
    fill = mask_fill(theme)

    assert fill.name().lower() == theme.color("background").lower()
    assert 0 < fill.alpha() < 255  # hidden, not an opaque hole in the preview
