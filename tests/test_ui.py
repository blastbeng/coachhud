"""The provider picker is catalog-driven and states text-only mode honestly."""

from __future__ import annotations

import os

# The picker is a real Qt dialog; run it without a display like the gates do.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from coachhud.catalog import get_spec
from coachhud.config import load
from coachhud.ui import ProviderPicker, vision_notice


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


def test_vision_notice_only_for_text_only_models() -> None:
    assert vision_notice(get_spec("deepseek"))
    assert not vision_notice(get_spec("openai"))


def test_picker_lists_the_whole_catalog(app) -> None:
    picker = ProviderPicker()
    rows = 0
    for index in range(picker.tree.topLevelItemCount()):
        rows += picker.tree.topLevelItem(index).childCount()
    assert rows == len(picker._catalog)


def test_picker_selects_a_provider_and_shows_its_details(app) -> None:
    picker = ProviderPicker()
    assert picker.select("openai") is True
    spec = picker.selected_spec()
    assert spec is not None and spec.id == "openai"
    assert "GPT" in picker.title.text() or "OpenAI" in picker.title.text()


def test_text_only_selection_shows_the_notice(app) -> None:
    picker = ProviderPicker()
    picker.select("deepseek")
    assert picker.notice.text()
    picker.select("openai")
    assert picker.notice.text() == ""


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
