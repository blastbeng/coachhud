"""The layout gate: the settings fit on a laptop, in every shipped language.

One of the manual checks in ``tests/qa/manual.yaml`` is "window resize to the minimum
size and back — no truncated controls, no overlapping labels". With a display it needs a
real DPI, but the part that breaks first does not need one: a minimum size smaller than
what the pages ask for makes every page scroll sideways, and a minimum larger than the
screen puts the right-hand controls out of reach.

Both were true. The dialog declared 760x520 while its widest page needed 941 at the
English strings, so every page with a form scrolled sideways at the minimum; and a German
or Russian window pushed the requirement past 1200, which no laptop screen has. The
minimum is now measured from the pages and capped, and this file keeps it that way:

* no page needs a horizontal scroll bar at the minimum size, in any shipped locale;
* no label or button is narrower than the text it wants to draw, in any shipped locale;
* the minimum width never exceeds a 1024-wide screen in any shipped locale;
* the check really fails: a control squeezed below its text is reported.

Only offscreen rendering is involved, so this runs on a runner with no display, like the
rest of ``tests/qa``.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QLabel,
        QPushButton,
        QRadioButton,
        QScrollArea,
    )
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.config import load
from coachhud.i18n import available_languages
from coachhud.ui.main_window import MainWindow
from coachhud.ui.settings_dialog import MAX_WIDTH, SECTION_KEYS, SettingsDialog

#: What a 1024-wide laptop screen leaves for a window, once the frame and the taskbar are
#: accounted for. A dialog wider than this is a dialog the user cannot see all of.
LAPTOP_WIDTH = 1024

TEXT_CONTROLS = (QLabel, QPushButton, QCheckBox, QRadioButton)


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


@pytest.fixture(scope="module")
def windows(app, tmp_path_factory) -> dict[str, MainWindow]:
    """One window per shipped locale, built once: each one builds every settings page."""
    root = tmp_path_factory.mktemp("layout")
    built: dict[str, MainWindow] = {}
    for locale in ("en", *sorted(set(available_languages()) - {"en"})):
        path = root / f"config-{locale}.toml"
        config = load(path)
        config.set("app.language", locale)
        built[locale] = MainWindow(config, path=path, trigger_threaded=False)
    for window in built.values():
        window.show()
    QApplication.processEvents()
    yield built
    for window in built.values():
        window.close()


def at_minimum(dialog: SettingsDialog) -> None:
    """Put the dialog at its own minimum size, which is what the user can shrink it to."""
    dialog.show()
    dialog.resize(dialog.minimumSize())
    QApplication.processEvents()


def open_page(window: MainWindow, key: str) -> QScrollArea:
    """Select one settings page and return the scroll area that holds it."""
    dialog = window.settings_dialog
    assert dialog.open_section(key), f"the settings dialog has no page {key!r}"
    QApplication.processEvents()
    page = dialog.stack.currentWidget()
    assert isinstance(page, QScrollArea), f"{key} is not shown inside a scroll area"
    return page


def below_their_text(page: QScrollArea) -> list[str]:
    """Return every visible control squeezed narrower than the text it wants to draw.

    A wrapping label is exempt: it is allowed to get narrower and grow taller, which is the
    whole point of a wrap. Everything else is a candidate for a clipped caption or a button
    with an ellipsis where its action should be.
    """
    squeezed: list[str] = []
    content = page.widget()
    assert content is not None
    for kind in TEXT_CONTROLS:
        for widget in content.findChildren(kind):
            if not widget.isVisible() or not widget.text():
                continue
            if isinstance(widget, QLabel) and widget.wordWrap():
                continue
            needed = widget.sizeHint().width()
            if widget.width() + 1 < needed:
                squeezed.append(
                    f"{type(widget).__name__} {widget.text()[:40]!r}: "
                    f"{widget.width()}px for {needed}px of text"
                )
    return squeezed


def test_no_page_scrolls_sideways_at_the_minimum_size(windows) -> None:
    """Every settings page fits the dialog it lives in, in every shipped locale.

    The reference language is not enough: the Russian prompt page wanted 916px of buttons
    for actions that are one row in English, and the MCP page wanted 151px more than it had
    in every translation, so the translated app scrolled sideways at its own minimum size
    while the English one did not.
    """
    scrolling: dict[str, dict[str, int]] = {}
    for locale, window in windows.items():
        at_minimum(window.settings_dialog)
        for key in SECTION_KEYS:
            value = open_page(window, key).horizontalScrollBar().maximum()
            if value > 0:
                scrolling[f"{locale}/{key}"] = value
    assert not scrolling, (
        f"pages that scroll sideways at the minimum size: {scrolling} — a page's minimum "
        "width has to come from controls that wrap, not from one row that cannot"
    )


def test_no_control_is_truncated_in_any_shipped_language(windows) -> None:
    """A translated caption is longer; it may wrap or the page may scroll, never clip."""
    problems: list[str] = []
    for locale, window in windows.items():
        at_minimum(window.settings_dialog)
        for key in SECTION_KEYS:
            for detail in below_their_text(open_page(window, key)):
                problems.append(f"{locale}/{key}: {detail}")
    assert not problems, "controls narrower than their text:\n" + "\n".join(problems)


def test_the_dialog_fits_a_laptop_screen_in_any_shipped_language(windows) -> None:
    """A minimum wider than the screen hides the right-hand controls instead of fitting."""
    too_wide = {
        locale: window.settings_dialog.minimumWidth()
        for locale, window in windows.items()
        if window.settings_dialog.minimumWidth() > LAPTOP_WIDTH
    }
    assert not too_wide, f"settings dialog wider than {LAPTOP_WIDTH}px: {too_wide}"
    for locale, window in windows.items():
        minimum = window.settings_dialog.minimumWidth()
        assert minimum <= MAX_WIDTH, f"{locale}: {minimum}px exceeds the declared cap"


def test_the_main_window_is_not_squeezed_at_its_minimum_size(windows) -> None:
    """The first screen clips nothing when shrunk to its minimum, in every shipped locale.

    The top bar squeezed every state badge below its text at 980x620, and the correction
    row clipped its caption and the wider buttons. The badges now sit on their own row and
    the correction buttons wrap to a second line.
    """
    problems: list[str] = []
    for locale, window in windows.items():
        window.show()
        window.resize(window.minimumSize())
        QApplication.processEvents()
        for kind in TEXT_CONTROLS:
            for widget in window.findChildren(kind):
                if not widget.isVisible() or not widget.text():
                    continue
                if isinstance(widget, QLabel) and widget.wordWrap():
                    continue
                needed = widget.sizeHint().width()
                if widget.width() + 1 < needed:
                    problems.append(
                        f"{locale}: {type(widget).__name__} {widget.text()[:40]!r}: "
                        f"{widget.width()}px for {needed}px of text"
                    )
    for window in windows.values():
        window.resize(1260, 860)
        QApplication.processEvents()
    assert not problems, (
        "main-window controls narrower than their text at the minimum size:\n" + "\n".join(problems)
    )


def test_no_main_window_label_overlaps_at_the_minimum_size(windows) -> None:
    """The body scrolls vertically at the minimum height instead of stacking labels on top.

    A real Wayland run found ``Nothing is attached.`` overlapping ``No window attached``
    at 980x620 because the explicit minimum height was smaller than the body's layout
    minimum; the body now lives in a scroll area, so nothing collides when the window is
    shrunk and the vertical bar carries what does not fit.
    """
    problems: list[str] = []
    for locale, window in windows.items():
        window.show()
        window.resize(window.minimumSize())
        QApplication.processEvents()
        controls = [
            widget
            for kind in TEXT_CONTROLS
            for widget in window.findChildren(kind)
            if widget.isVisible() and widget.text()
        ]
        for index, first in enumerate(controls):
            for second in controls[index + 1 :]:
                if first.parentWidget() is not second.parentWidget():
                    continue
                if first.isAncestorOf(second) or second.isAncestorOf(first):
                    continue
                overlap = first.geometry().intersected(second.geometry())
                if (
                    overlap.width() > 2
                    and overlap.height() > 2
                    and overlap.width() * overlap.height() > 16
                ):
                    problems.append(
                        f"{locale}: {first.text()[:30]!r} overlaps {second.text()[:30]!r} "
                        f"({overlap.width()}x{overlap.height()}px)"
                    )
    for window in windows.values():
        window.resize(1260, 860)
        QApplication.processEvents()
    assert not problems, "main-window controls overlap at the minimum size:\n" + "\n".join(problems)


def test_the_main_window_minimum_fits_a_laptop_screen(windows) -> None:
    """A minimum wider than a 1024-wide screen cannot be shown on a laptop."""
    for locale, window in windows.items():
        assert window.minimumWidth() <= LAPTOP_WIDTH, (
            f"{locale}: main window minimum width {window.minimumWidth()}px"
        )


def test_a_control_below_its_text_is_reported(windows) -> None:
    """The gate really fails: squeeze a caption and it is named, not overlooked."""
    window = windows["en"]
    page = open_page(window, "language")
    content = page.widget()
    label = QLabel("A caption that needs more room than this", content)
    label.setFixedWidth(40)
    label.show()
    QApplication.processEvents()
    try:
        found = below_their_text(page)
    finally:
        label.deleteLater()
    assert any("A caption that needs more room" in detail for detail in found), found
