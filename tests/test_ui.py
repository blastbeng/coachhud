"""The provider picker dialog, exercised offscreen where Qt can load.

The Linux CI runner has no libEGL, so PySide6 cannot import there; the module is
skipped only in that case. The text-only rule itself is covered by
``tests/test_ui_info.py``, which needs no Qt.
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
from coachhud.ui.provider_picker import ProviderPicker


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


def test_picker_lists_the_whole_catalog(app) -> None:
    picker = ProviderPicker()
    rows = sum(
        picker.tree.topLevelItem(index).childCount()
        for index in range(picker.tree.topLevelItemCount())
    )
    assert rows == len(picker._catalog)


def test_picker_selects_a_provider_and_shows_its_details(app) -> None:
    picker = ProviderPicker()
    assert picker.select("openai") is True
    spec = picker.selected_spec()
    assert spec is not None and spec.id == "openai"
    assert "OpenAI" in picker.title.text()


def test_a_text_only_entry_says_why_and_is_never_applied(app, tmp_path) -> None:
    picker = ProviderPicker()
    picker.select("deepseek")
    assert picker.notice.text()
    assert picker.text_only_selected() is True
    config = load(tmp_path / "config.toml")
    config.set("provider.id", "echo")
    assert picker.apply_to_config(config) is False
    assert str(config.get("provider.id")) == "echo"
    picker.select("openai")
    assert picker.notice.text() == ""
    assert picker.text_only_selected() is False


def test_apply_to_config_writes_the_selection(app, tmp_path) -> None:
    config = load(tmp_path / "config.toml")
    config.set("provider.model", "gpt-4o")
    picker = ProviderPicker()
    picker.select("ollama")
    picker.apply_to_config(config)
    assert config.get("provider.id") == "ollama"
    assert config.get("provider.model") == ""


def test_filter_hides_non_matching_providers(app) -> None:
    picker = ProviderPicker()
    picker.search.setText("openrouter")
    visible = [
        picker.tree.topLevelItem(i).child(j).text(1)
        for i in range(picker.tree.topLevelItemCount())
        for j in range(picker.tree.topLevelItem(i).childCount())
        if not picker.tree.topLevelItem(i).child(j).isHidden()
    ]
    assert visible == ["openrouter"]
