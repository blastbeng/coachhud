"""The search settings panel, exercised offscreen where Qt can load.

The Linux CI runner has no libEGL, so PySide6 cannot import there; the module is
skipped only in that case. No test performs a search: the test button takes an
injected tester, and the cache is redirected to a temporary folder.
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

from coachhud.config import Config
from coachhud.search import SearchCache
from coachhud.ui import search_settings


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


@pytest.fixture()
def temp_cache(tmp_path, monkeypatch):
    cache = SearchCache(tmp_path / "cache", ttl_s=900)
    monkeypatch.setattr(search_settings, "default_cache", lambda config: cache)
    return cache


def make_config(**search: object) -> Config:
    config = Config.defaults()
    config.data["search"].update(search)
    config.require_valid()
    return config


def test_panel_shows_the_configuration(app, temp_cache) -> None:
    config = make_config(
        enabled=True,
        chain=["searxng", "duckduckgo"],
        searxng_url="https://searx.example.com",
        max_results=7,
        fetch_top_result=False,
    )
    panel = search_settings.SearchSettings(config)
    assert panel.enabled.isChecked()
    assert panel.chain_names() == ["searxng", "duckduckgo"]
    assert panel.url.text() == "https://searx.example.com"
    assert panel.max_results.value() == 7
    assert panel.fetch_top.isChecked() is False
    assert "searxng: ok" in panel.status.text()


def test_panel_says_results_are_untrusted(app, temp_cache) -> None:
    panel = search_settings.SearchSettings(make_config())
    assert "untrusted data" in panel.notice.text()
    assert "screenshot is never sent" in panel.notice.text()


def test_apply_writes_the_scrollable_fields(app, temp_cache) -> None:
    config = make_config()
    panel = search_settings.SearchSettings(config)
    panel.enabled.setChecked(True)
    panel.url.setText("https://searx.example.com")
    panel.max_results.setValue(3)
    panel.max_queries.setValue(1)
    panel.timeout.setValue(5.0)
    panel.budget.setValue(15.0)
    panel.cache_ttl.setValue(60)
    panel.cache_mb.setValue(8)
    panel.fetch_top.setChecked(False)
    panel.fetch_cap.setValue(1200)
    panel.fetch_bytes.setValue(250_000)
    panel.cse_cx.setText("engine-42")
    panel.apply_to_config()

    assert config.get("search.enabled") is True
    assert config.get("search.searxng_url") == "https://searx.example.com"
    assert config.get("search.max_results") == 3
    assert config.get("search.max_queries") == 1
    assert config.get("search.timeout_s") == 5.0
    assert config.get("search.budget_s") == 15.0
    assert config.get("search.cache_ttl_s") == 60
    assert config.get("search.cache_max_mb") == 8
    assert config.get("search.fetch_top_result") is False
    assert config.get("search.fetch_char_cap") == 1200
    assert config.get("search.fetch_max_bytes") == 250_000
    assert config.get("search.google_cse_cx") == "engine-42"


def test_the_page_cap_and_the_engine_id_come_back_on_load(app, temp_cache) -> None:
    """The two rows mirror the file, so a reloaded configuration is what the user sees."""
    config = make_config(fetch_max_bytes=1_200_000, google_cse_cx="abc123xyz")
    panel = search_settings.SearchSettings(config)
    assert panel.fetch_bytes.value() == 1_200_000
    assert panel.cse_cx.text() == "abc123xyz"


def test_chain_order_is_the_list_order(app, temp_cache) -> None:
    config = make_config(chain=["searxng", "duckduckgo", "brave"])
    panel = search_settings.SearchSettings(config)
    assert panel.chain_names() == ["searxng", "duckduckgo", "brave"]

    panel.chain.setCurrentRow(0)
    panel._move(1)
    panel.apply_to_config()
    assert config.get("search.chain") == ["duckduckgo", "searxng", "brave"]


def test_unchecked_providers_leave_the_chain(app, temp_cache) -> None:
    config = make_config(chain=["searxng", "duckduckgo"])
    panel = search_settings.SearchSettings(config)
    for row in range(panel.chain.count()):
        item = panel.chain.item(row)
        if item.text() == "duckduckgo":
            item.setCheckState(Qt.CheckState.Unchecked)
    panel.apply_to_config()
    assert config.get("search.chain") == ["searxng"]


def test_test_button_uses_the_injected_tester(app, temp_cache) -> None:
    calls: list[str] = []

    def tester() -> str:
        calls.append("run")
        return "search: 2 hit(s) from fake"

    panel = search_settings.SearchSettings(make_config(), tester=tester)
    panel.test_search()
    assert calls == ["run"]
    assert panel.status.text() == "search: 2 hit(s) from fake"


def test_test_button_reports_an_injected_failure(app, temp_cache) -> None:
    def tester() -> str:
        raise RuntimeError("no provider")

    panel = search_settings.SearchSettings(make_config(), tester=tester)
    panel.test_search()
    assert "search failed: RuntimeError: no provider" in panel.status.text()


def test_clear_cache_empties_the_folder(app, temp_cache) -> None:
    temp_cache.put("key", {"provider": "fake", "hits": []})
    panel = search_settings.SearchSettings(make_config())
    panel.clear_cache()
    assert temp_cache.size_bytes() == 0
    # A label-and-count phrasing, so no locale needs a plural branch in the JSON.
    assert "1" in panel.status.text()
    assert "cache" in panel.status.text()


def test_env_hint_names_the_environment_variable(app, temp_cache) -> None:
    panel = search_settings.SearchSettings(make_config(searxng_url_env="COACH_SEARXNG_URL"))
    assert "COACH_SEARXNG_URL" in panel.env_hint.text()


def test_the_panel_speaks_the_ui_language(app, temp_cache) -> None:
    """A German window has no English left in this tab: the labels come from the catalogue."""
    from coachhud.i18n import translator

    panel = search_settings.SearchSettings(make_config(), translator=translator("de-DE"))

    assert panel.test_button.text() == "Suche testen"
    assert panel.clear_button.text() == "Cache leeren"
    assert panel.up.text() == "Nach oben"
    assert "Test search" not in panel.test_button.text()


def test_a_long_searxng_url_is_read_from_its_start(app, temp_cache) -> None:
    panel = search_settings.SearchSettings(
        make_config(searxng_url="https://searx.example.com/search/v1/instance")
    )
    assert panel.url.text().startswith("https://searx.example.com")
    assert panel.url.cursorPosition() == 0
