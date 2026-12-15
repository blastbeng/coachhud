"""Export, import and reset driven from the Advanced page with real events.

The file dialogs and the confirmation are the only boundary fakes: they are process
boundaries, not widgets, so the three buttons are clicked with ``QTest.mouseClick`` and
the assertions are on what the user gets afterwards — a file on disk, a status sentence,
a widget that now shows the imported value, and a Save that does not write the old one
back.
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (
        QApplication,
        QPushButton,
        QScrollArea,
        QStyle,
        QStyleOptionButton,
    )
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.config import Config, load
from coachhud.config import transfer as config_transfer
from coachhud.config.model import defaults
from coachhud.i18n import translator as make_translator
from coachhud.pipeline.availability import MCP, MEMORY, OFF, SEARCH
from coachhud.ui.main_window import MainWindow


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


@pytest.fixture(autouse=True)
def no_widget_survives_its_test(app):
    yield
    for widget in QApplication.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    QApplication.processEvents()


@pytest.fixture()
def text():
    return make_translator("en")


def make_window(tmp_path: Path, *, confirm: bool = True) -> MainWindow:
    """A window on a throwaway configuration file, with the confirmations answered."""
    config = load(tmp_path / "config.toml")
    return MainWindow(
        config,
        asker=lambda question, **toggles: None,
        window_state=lambda: None,
        path=tmp_path / "config.toml",
        confirm=lambda title, body: confirm,
        trigger_threaded=False,
    )


def open_advanced(window: MainWindow) -> None:
    """Open the settings dialog on the Advanced page, like a user would."""
    window.open_settings("advanced")
    QApplication.processEvents()


def answer_export(window: MainWindow, path: Path | str | None) -> list[str]:
    """Answer the save dialog; return the titles it was asked with."""
    asked: list[str] = []

    def chooser(title: str, suggested: str, filters: str) -> str | None:
        asked.append(title)
        return None if path is None else str(path)

    window.set_export_chooser(chooser)
    return asked


def answer_import(window: MainWindow, path: Path | str | None) -> list[str]:
    asked: list[str] = []

    def chooser(title: str, suggested: str, filters: str) -> str | None:
        asked.append(title)
        return None if path is None else str(path)

    window.set_import_chooser(chooser)
    return asked


def click(button: QPushButton) -> None:
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()


def click_checkbox(window: MainWindow, box) -> None:
    """Click a check box inside the scrolling settings page.

    Two details make the difference between a real toggle and a silent no-op: the page
    has to be scrolled to the control first (a click outside the viewport is dropped),
    and the click has to land on the style's indicator rectangle, not on the centre of a
    widget whose label stretches past the visible area.
    """
    for area in window.settings_dialog.findChildren(QScrollArea):
        page = area.widget()
        if page is not None and page.isAncestorOf(box):
            area.ensureWidgetVisible(box, 20, 20)
    QApplication.processEvents()
    option = QStyleOptionButton()
    option.initFrom(box)
    option.rect = box.rect()
    option.text = box.text()
    indicator = box.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, box)
    QTest.mouseClick(
        box,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        indicator.center(),
    )
    QApplication.processEvents()


def other_configuration(tmp_path: Path, **values: object) -> Path:
    """Write a second configuration file, the way another machine would have one."""
    config = Config(defaults(), None, None)
    for key, value in values.items():
        config.set(key.replace("__", "."), value)
    return config_transfer.export_to(config, tmp_path / "from-another-machine.toml")


# --------------------------------------------------------------- the controls
def test_the_advanced_page_offers_the_three_recovery_paths(app, tmp_path) -> None:
    window = make_window(tmp_path)
    open_advanced(window)

    for button in (
        window.export_config_button,
        window.import_config_button,
        window.reset_config_button,
    ):
        assert button.isEnabled()
        assert button.text()
        assert button.focusPolicy() != Qt.FocusPolicy.NoFocus


def test_the_three_buttons_are_reachable_with_the_keyboard(app, tmp_path) -> None:
    window = make_window(tmp_path)
    open_advanced(window)
    asked = answer_export(window, tmp_path / "keyboard.toml")

    window.export_config_button.setFocus()
    QTest.keyClick(window.export_config_button, Qt.Key.Key_Space)
    QApplication.processEvents()

    assert asked, "Space on the focused Export button did not run it"
    assert (tmp_path / "keyboard.toml").is_file()


# -------------------------------------------------------------------- export
def test_export_writes_the_configuration_the_window_shows(app, tmp_path) -> None:
    window = make_window(tmp_path)
    open_advanced(window)
    target = tmp_path / "exported.toml"
    answer_export(window, target)

    click(window.export_config_button)

    assert target.is_file()
    assert "[provider]" in target.read_text(encoding="utf-8")
    assert str(target) in window.transfer_status.text()


def test_an_unsaved_edit_is_what_the_export_contains(app, tmp_path) -> None:
    window = make_window(tmp_path)
    open_advanced(window)
    window.provider_form.widgets["max_tokens"].setValue(1234)
    target = tmp_path / "unsaved.toml"
    answer_export(window, target)

    click(window.export_config_button)

    assert "max_tokens = 1234" in target.read_text(encoding="utf-8")


def test_a_cancelled_export_dialog_writes_nothing(app, tmp_path) -> None:
    window = make_window(tmp_path)
    open_advanced(window)
    answer_export(window, None)
    before = sorted(tmp_path.iterdir())

    click(window.export_config_button)

    assert sorted(tmp_path.iterdir()) == before
    assert window.transfer_status.text() == ""


# -------------------------------------------------------------------- import
def test_import_adopts_the_file_and_writes_it_over_the_running_one(app, tmp_path) -> None:
    window = make_window(tmp_path)
    open_advanced(window)
    source = other_configuration(tmp_path, provider__max_tokens=999, app__theme="high-contrast")
    answer_import(window, source)

    click(window.import_config_button)

    assert window.config.get("provider.max_tokens") == 999
    assert window.config.get("app.theme") == "high-contrast"
    written = (tmp_path / "config.toml").read_text(encoding="utf-8")
    assert "max_tokens = 999" in written
    assert str(source) in window.transfer_status.text()


def test_an_import_asks_before_replacing_anything(app, tmp_path) -> None:
    questions: list[str] = []
    config = load(tmp_path / "config.toml")

    def confirm(title: str, body: str) -> bool:
        questions.append(body)
        return False

    window = MainWindow(
        config,
        asker=lambda question, **toggles: None,
        window_state=lambda: None,
        path=tmp_path / "config.toml",
        confirm=confirm,
        trigger_threaded=False,
    )
    open_advanced(window)
    source = other_configuration(tmp_path, provider__max_tokens=999)
    answer_import(window, source)

    click(window.import_config_button)

    assert questions, "the import replaced the configuration without asking"
    assert "provider.max_tokens" in questions[0]
    assert window.config.get("provider.max_tokens") == defaults()["provider"]["max_tokens"]
    assert "cancel" in window.transfer_status.text().lower()


def test_a_broken_import_names_the_problem_and_changes_nothing(app, tmp_path) -> None:
    window = make_window(tmp_path)
    open_advanced(window)
    broken = tmp_path / "broken.toml"
    broken.write_text("[provider]\nmax_token = 5\n", encoding="utf-8")
    answer_import(window, broken)

    click(window.import_config_button)

    assert "max_token" in window.transfer_status.text()
    assert window.config.get("provider.max_tokens") == defaults()["provider"]["max_tokens"]


def test_the_pages_show_what_was_imported_and_a_save_keeps_it(app, tmp_path) -> None:
    window = make_window(tmp_path)
    open_advanced(window)
    source = other_configuration(tmp_path, app__safe_mode=True, capture__max_width=1920)
    answer_import(window, source)

    click(window.import_config_button)

    assert window.app_form.widgets["safe_mode"].isChecked()
    assert window.capture_form.widgets["max_width"].value() == 1920
    # The Save that follows must not write the values the pages were built with back over
    # the import: that is why every editor is reloaded.
    window.settings_dialog.save_button.click()
    QApplication.processEvents()
    stored = load(tmp_path / "config.toml")
    assert stored.get("app.safe_mode") is True
    assert stored.get("capture.max_width") == 1920


# --------------------------------------------------------------------- reset
def test_reset_returns_the_shipped_defaults_and_keeps_the_consents(app, tmp_path) -> None:
    window = make_window(tmp_path)
    window.config.set("provider.max_tokens", 1000)
    window.config.set("app.onboarded", True)
    window.config.set("app.fair_play_ack", True)
    window.config.save(window.path)
    open_advanced(window)

    click(window.reset_config_button)

    assert window.config.get("provider.max_tokens") == defaults()["provider"]["max_tokens"]
    assert window.config.get("app.onboarded") is True
    assert window.config.get("app.fair_play_ack") is True
    stored = load(tmp_path / "config.toml")
    assert stored.get("provider.max_tokens") == defaults()["provider"]["max_tokens"]
    assert stored.get("app.onboarded") is True


def test_a_cancelled_reset_leaves_every_setting_alone(app, tmp_path) -> None:
    window = make_window(tmp_path, confirm=False)
    window.config.set("provider.max_tokens", 1000)
    window.config.save(window.path)
    open_advanced(window)

    click(window.reset_config_button)

    assert window.config.get("provider.max_tokens") == 1000
    assert "cancel" in window.transfer_status.text().lower()


# ----------------------------------------------------------------- safe mode
def test_the_safe_mode_switch_persists_and_explains_itself(app, tmp_path) -> None:
    window = make_window(tmp_path)
    open_advanced(window)
    box = window.app_form.widgets["safe_mode"]
    assert not box.isChecked()

    click_checkbox(window, box)
    window.settings_dialog.save_button.click()
    QApplication.processEvents()

    stored = load(tmp_path / "config.toml")
    assert stored.get("app.safe_mode") is True
    assert window.safe_mode_note.isVisible()
    assert window.safe_mode_note.text()


def test_safe_mode_leaves_the_tools_off_whatever_their_switches_say(app, tmp_path) -> None:
    window = make_window(tmp_path)
    window.config.set("search.enabled", True)
    window.config.set("memory.enabled", True)
    window.config.set("app.safe_mode", True)
    open_advanced(window)

    states = window.tool_states(refresh=True)
    window._refresh_safe_mode_note()

    assert states[SEARCH].state == OFF
    assert states[MEMORY].state == OFF
    assert states[MCP].state == OFF
    assert "safe mode" in window.safe_mode_note.text().lower()
