"""The theme editor: pick a shipped theme, edit a token, preview, save as a user theme.

No file is written outside a temporary configuration directory: the fixture points
both ``XDG_CONFIG_HOME`` and ``APPDATA`` at ``tmp_path``, which is where the editor
saves an edited theme. The preview is painted by the Qt offscreen platform.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.config import load
from coachhud.i18n import translator as make_translator
from coachhud.theme import DEFAULT_THEME_ID, TOKEN_NAMES, load_theme, user_themes_dir
from coachhud.ui.theme_editor import CUSTOM_THEME_ID, ThemeEditor, is_colour


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    return load(tmp_path / "config.toml")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("#1E1E1E", True),
        ("#1E1E1EFF", True),
        ("#1e1e1e", True),
        ("1E1E1E", False),
        ("#1E1E1", False),
        ("#1E1E1E00FF", False),
        ("#GGGGGG", False),
        ("", False),
    ],
)
def test_a_colour_is_a_hex_string_of_the_right_length(value: str, expected: bool) -> None:
    assert is_colour(value) is expected


def test_the_editor_opens_on_the_configured_theme(app, config) -> None:
    editor = ThemeEditor(config)
    assert editor.picker.currentData() == DEFAULT_THEME_ID
    assert editor.tokens() == load_theme(DEFAULT_THEME_ID).tokens
    assert editor.preview.theme.id == DEFAULT_THEME_ID


def test_the_picker_lists_every_shipped_theme(app, config) -> None:
    editor = ThemeEditor(config)
    shown = {editor.picker.itemData(index) for index in range(editor.picker.count())}
    assert {"coachhud-dark", "high-contrast"} <= shown


def test_selecting_a_theme_fills_the_token_editors(app, config) -> None:
    editor = ThemeEditor(config)
    assert editor.select("high-contrast") is True
    assert editor.tokens() == load_theme("high-contrast").tokens
    assert editor.select("no-such-theme") is False


def test_editing_a_token_repaints_the_preview(app, config) -> None:
    editor = ThemeEditor(config)
    editor.editors["accent"].setText("#123456")
    assert editor.status.text() == ""
    assert editor.preview.theme.color("accent") == "#123456"
    assert editor.theme().color("accent") == "#123456"


def test_an_invalid_token_is_reported_and_does_not_reach_the_preview(app, config) -> None:
    editor = ThemeEditor(config)
    before = editor.preview.theme.color("accent")
    editor.editors["accent"].setText("blue")
    assert "accent" in editor.status.text()
    assert editor.preview.theme.color("accent") == before
    # An invalid token is never written into the theme handed to the configuration.
    assert editor.theme().color("accent") == before


def test_applying_an_untouched_theme_only_writes_its_id(app, config) -> None:
    editor = ThemeEditor(config)
    editor.select("high-contrast")
    editor.apply_to_config()
    assert config.get("app.theme") == "high-contrast"
    assert not user_themes_dir().exists()


def test_applying_edited_tokens_saves_a_user_theme(app, config) -> None:
    editor = ThemeEditor(config)
    editor.editors["accent"].setText("#123456")
    saved = editor.apply_to_config()
    assert saved.get("app.theme") == CUSTOM_THEME_ID
    path = user_themes_dir() / f"{CUSTOM_THEME_ID}.json"
    assert path.is_file()
    assert load_theme(CUSTOM_THEME_ID).color("accent") == "#123456"
    assert editor.picker.findData(CUSTOM_THEME_ID) >= 0


def test_resetting_the_tokens_reloads_the_theme_from_disk(app, config) -> None:
    editor = ThemeEditor(config)
    shipped = load_theme(DEFAULT_THEME_ID).tokens
    editor.editors["accent"].setText("#000000")
    editor.reset_tokens()
    assert editor.tokens() == shipped


def test_the_configuration_theme_is_respected_on_open(app, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    config = load(tmp_path / "config.toml")
    config.set("app.theme", "high-contrast")
    config.require_valid()
    editor = ThemeEditor(config)
    assert editor.picker.currentData() == "high-contrast"
    assert editor.tokens()["surface"] == load_theme("high-contrast").tokens["surface"]


def test_an_unknown_configured_theme_falls_back_with_a_reason(app, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    config = load(tmp_path / "config.toml")
    config.data["app"]["theme"] = "gone"
    editor = ThemeEditor(config)
    assert editor.picker.currentData() == DEFAULT_THEME_ID
    assert "gone" in editor.status.text()


def test_every_token_has_an_editor_and_a_swatch(app, config) -> None:
    editor = ThemeEditor(config)
    assert set(editor.editors) == set(TOKEN_NAMES)
    assert set(editor.swatches) == set(TOKEN_NAMES)
    assert editor.preview.grab().size().width() > 0


def test_the_italian_vocabulary_reaches_the_buttons(app, config) -> None:
    editor = ThemeEditor(config, translator=make_translator("it"))
    assert editor.apply_button.text() == "Usa questo tema"
    assert editor.reset_button.text() == "Ripristina i token originali"


def test_picking_a_theme_repaints_the_whole_application(app, config) -> None:
    """The window is repainted from the tokens: a theme change is visible before saving.

    Before this the editor only repainted its own preview, so the surfaces the user was
    looking at kept the old palette until the next start.
    """
    from coachhud.ui.main_window import MainWindow
    from coachhud.ui.styling import stylesheet

    window = MainWindow(config, trigger_threaded=False)
    assert window.theme_editor.select("high-contrast") is True
    assert window.styleSheet() == stylesheet(load_theme("high-contrast"))
    # Selecting back restores the default palette instead of leaving the last one on screen.
    assert window.theme_editor.select(DEFAULT_THEME_ID) is True
    assert window.styleSheet() == stylesheet(load_theme(DEFAULT_THEME_ID))
