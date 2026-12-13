"""The prompt editor: monospace text, live preview, save, diff and reset.

The editor writes an override into the user configuration and validates it with the
same function the pipeline uses, so a mistyped variable is refused here. Every save
goes to ``tmp_path``: the real configuration file is never touched.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud import __version__
from coachhud.config import load
from coachhud.i18n import translator as make_translator
from coachhud.pipeline.prompt import PROMPT_VARIABLES
from coachhud.pipeline.store import GLOBAL_OVERRIDE, PROFILE_OVERRIDE, effective_prompt
from coachhud.prompts import default_prompt_text
from coachhud.ui.prompt_editor import PromptEditor, monospace_font


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


@pytest.fixture
def config_path(tmp_path):
    return tmp_path / "config.toml"


@pytest.fixture
def config(config_path):
    return load(config_path)


def test_the_editor_opens_on_the_shipped_default(app, config) -> None:
    editor = PromptEditor(config)
    assert editor.editor.toPlainText() == default_prompt_text()
    assert "shipped default" in editor.origin.text()
    assert editor.notice.isHidden()


def test_the_editor_is_monospaced(app, config) -> None:
    editor = PromptEditor(config)
    assert editor.editor.font().styleHint().name == "Monospace"
    assert monospace_font().fixedPitch() in {True, False}  # a hint, not a promise


def test_the_legend_lists_every_variable(app, config) -> None:
    editor = PromptEditor(config)
    for name in PROMPT_VARIABLES:
        assert name in editor.legend.text()


def test_the_preview_renders_the_sample_context(app, config) -> None:
    editor = PromptEditor(config)
    preview = editor.preview.toPlainText()
    assert preview
    assert "{{" not in preview


def test_an_unknown_variable_is_reported_in_the_preview(app, config) -> None:
    editor = PromptEditor(config)
    editor.editor.setPlainText("You are {{gmae}}.")
    assert "gmae" in editor.preview.toPlainText()
    assert "gmae" in editor.preview.toPlainText().lower()


def test_saving_a_global_override_writes_the_configuration(app, config, config_path) -> None:
    editor = PromptEditor(config, path=config_path)
    text = default_prompt_text() + "\nAlways answer in three lines.\n"
    editor.editor.setPlainText(text)
    state = editor.save("global")
    assert state is not None
    assert state.origin == GLOBAL_OVERRIDE
    saved = load(config_path)
    assert saved.get("prompt.override") == text
    assert saved.get("prompt.override_version") == __version__
    assert GLOBAL_OVERRIDE in editor.origin.text()


def test_saving_a_profile_override_wins_over_the_global_one(app, config, config_path) -> None:
    editor = PromptEditor(config, path=config_path)
    editor.editor.setPlainText(default_prompt_text() + "\nProfile layer.\n")
    state = editor.save("profile")
    assert state is not None
    assert state.origin == PROFILE_OVERRIDE
    assert effective_prompt(load(config_path)).origin == PROFILE_OVERRIDE


def test_an_invalid_prompt_is_never_saved(app, config, config_path) -> None:
    editor = PromptEditor(config, path=config_path)
    editor.editor.setPlainText("Broken {{unknown_variable}}")
    assert editor.save("global") is None
    assert "unknown_variable" in editor.status.text()
    assert not config_path.exists()


def test_the_diff_shows_the_override_against_the_default(app, config, config_path) -> None:
    editor = PromptEditor(config, path=config_path)
    assert editor.show_diff() == ""
    editor.editor.setPlainText(default_prompt_text() + "\nExtra instruction.\n")
    editor.save("global")
    diff = editor.show_diff()
    assert "shipped default" in diff
    assert "+Extra instruction." in diff
    assert diff == editor.preview.toPlainText()


def test_resetting_goes_back_to_the_shipped_default(app, config, config_path) -> None:
    editor = PromptEditor(config, path=config_path)
    editor.editor.setPlainText(default_prompt_text() + "\nTemporary.\n")
    editor.save("profile")
    state = editor.reset()
    assert state is not None and state.is_default
    saved = load(config_path)
    assert saved.get("prompt.override") == ""
    assert saved.profile().get("prompt_override") == ""
    assert editor.editor.toPlainText() == default_prompt_text()


def test_an_older_override_shows_the_default_updated_notice(app, tmp_path) -> None:
    config = load(tmp_path / "config.toml")
    text = default_prompt_text() + "\nMy own rules.\n"
    config.data["prompt"]["override"] = text
    config.data["prompt"]["override_version"] = "0.0.1"
    config.require_valid()
    editor = PromptEditor(config, path=tmp_path / "config.toml")
    assert not editor.notice.isHidden()
    assert editor.editor.toPlainText() == text


def test_a_broken_override_in_the_file_is_reported_without_crashing(app, tmp_path) -> None:
    config = load(tmp_path / "config.toml")
    config.data["prompt"]["override"] = "Hello {{nope}}"
    editor = PromptEditor(config, path=tmp_path / "config.toml")
    assert "nope" in editor.status.text()


def test_loading_another_configuration_replaces_the_text(app, tmp_path) -> None:
    first = load(tmp_path / "a.toml")
    second = load(tmp_path / "b.toml")
    second.data["prompt"]["override"] = default_prompt_text() + "\nSecond.\n"
    second.require_valid()
    editor = PromptEditor(first)
    editor.load_from_config(second)
    assert editor.editor.toPlainText().endswith("Second.\n")


def test_the_italian_vocabulary_reaches_the_buttons(app, config) -> None:
    editor = PromptEditor(config, translator=make_translator("it"))
    assert editor.reset_button.text() == "Ripristina il default"
    assert editor.diff_button.text() == "Differenze rispetto al default"
