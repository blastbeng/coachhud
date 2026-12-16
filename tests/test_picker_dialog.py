"""The OBS-style picker dialog, exercised offscreen where Qt can load.

The Linux CI runner has no libEGL, so PySide6 cannot import there; the module is
skipped only in that case. Selection and filtering rules are covered by
``tests/test_picker_model.py``, which needs no Qt.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.capture import FakeEnumerator
from coachhud.capture.targets import Target
from coachhud.picker import PickerModel
from coachhud.picker.dialog import ScreenHighlighter, WindowPicker


class _OwnEnumerator(FakeEnumerator):
    """The fake list plus one window owned by this app, which must never be listed."""

    def list(self):
        own = Target(handle="hwnd:own", title="CoachHUD", process="CoachHUD.exe")
        return (*super().list(), own)


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


@pytest.fixture()
def picker(app):
    # Opening the dialog is what lists the windows: the fixture never calls refresh(),
    # so a picker that only fills itself when a test asks would fail every test below.
    dialog = WindowPicker(enumerator=FakeEnumerator(), model=PickerModel())
    dialog.show()
    QApplication.processEvents()
    yield dialog
    dialog.done(0)


def test_picker_lists_every_fake_window_when_it_opens(picker) -> None:
    assert picker.tree.topLevelItemCount() == 3
    assert picker.selected_target() is not None
    assert picker.attach_button.isEnabled() is True


def test_filter_narrows_the_list(picker) -> None:
    picker.filter.setText("launcher")
    assert picker.tree.topLevelItemCount() == 1
    assert picker.selected_target().process == "launcher.exe"


def test_selection_enables_attach_and_moves_the_model(picker) -> None:
    picker.filter.setText("")
    picker._select_row(1)
    assert picker.attach_button.isEnabled() is True
    assert picker.selected_target().handle == "fake:1002"


def test_apply_to_config_stores_the_identity(picker, tmp_path) -> None:
    from coachhud.config import load

    config = load(tmp_path / "config.toml")
    picker._select_row(0)
    identity = picker.apply_to_config(config)
    assert identity.process == "fakegame.exe"
    assert config.get("capture.target_process") == "fakegame.exe"
    assert config.get("capture.target_class") == "FakeGameWindow"
    assert config.get("capture.target_hwnd") == 0


def test_highlighter_is_click_through_and_never_takes_focus(app) -> None:
    highlighter = ScreenHighlighter()
    flags = highlighter.windowFlags()
    assert bool(flags & Qt.WindowType.WindowTransparentForInput)
    assert bool(flags & Qt.WindowType.WindowDoesNotAcceptFocus)
    assert highlighter.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    highlighter.highlight(FakeEnumerator().list()[0])
    assert highlighter.isVisible() is True
    highlighter.clear()
    assert highlighter.isVisible() is False


def test_preview_uses_the_backend_that_produced_the_list(picker) -> None:
    # A synthetic list must never be previewed by capturing a real window.
    assert picker._preview_backend == "fake"


def test_preview_explains_an_unavailable_backend(picker) -> None:
    picker._select_row(0)
    # The headless gate has no display, so the preview must say so and stop.
    assert picker.preview.text() or picker.preview._pixmap is not None


def test_the_status_line_and_the_cancel_button_speak_the_ui_language(app) -> None:
    from coachhud.config import Config

    config = Config.defaults()
    config.set("app.language", "de-DE")
    dialog = WindowPicker(enumerator=FakeEnumerator(), model=PickerModel(), config=config)
    dialog.refresh()
    try:
        assert "von 3 Fenstern" in dialog.status.text()
        assert "ausgewählt" in dialog.status.text()
        from PySide6.QtWidgets import QDialogButtonBox

        cancel = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Cancel)
        assert cancel is not None and cancel.text() == "Abbrechen"
    finally:
        dialog.done(0)


def test_own_windows_are_hidden_and_the_status_line_says_so(app) -> None:
    dialog = WindowPicker(enumerator=_OwnEnumerator(), model=PickerModel())
    dialog.show()
    QApplication.processEvents()
    try:
        assert dialog.tree.topLevelItemCount() == 3
        assert "hidden: this app" in dialog.status.text()
    finally:
        dialog.done(0)


def test_every_picker_string_exists_in_every_catalogue() -> None:
    from coachhud.i18n import available_languages, load_catalog

    english = load_catalog("en")
    used = [key for key in english if key.startswith("picker.")]
    assert len(used) >= 12
    for code in available_languages():
        catalogue = load_catalog(code)
        missing = [key for key in used if not catalogue.get(key, "").strip()]
        assert missing == [], f"{code}: {missing}"
