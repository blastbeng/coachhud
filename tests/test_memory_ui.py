"""Memory settings and browser, offscreen; a temporary database, never the real one.

The Qt runtime is not present on the Linux CI image, so the module is skipped only
when PySide6 cannot import. No dialog is opened: export and import take paths, and
the browser is pointed at a store whose database lives in ``tmp_path``.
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
from coachhud.memory import MemoryError, MemoryStore
from coachhud.ui import memory_settings


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


def make_config(tmp_path, **memory: object) -> Config:
    config = Config.defaults()
    config.set("memory.db_path", str(tmp_path / "memory.db"))
    config.data["memory"].update(memory)
    config.require_valid()
    return config


def make_store(tmp_path, **memory: object) -> MemoryStore:
    return MemoryStore(make_config(tmp_path, **memory), clock=lambda: 1_700_000_000.0)


def test_panel_shows_the_configuration(app, tmp_path) -> None:
    config = make_config(
        tmp_path,
        enabled=True,
        top_k=7,
        min_similarity=0.35,
        max_entries=250,
        ttl_days=30,
        autocapture=True,
        collections=["global", "session"],
    )
    panel = memory_settings.MemorySettings(config)
    assert panel.enabled.isChecked()
    assert panel.top_k.value() == 7
    assert panel.min_similarity.value() == pytest.approx(0.35)
    assert panel.max_entries.value() == 250
    assert panel.ttl_days.value() == 30
    assert panel.autocapture.isChecked()
    assert panel.collection_names() == ["global", "session"]


def test_the_database_row_names_the_file_in_use(app, tmp_path) -> None:
    """The one thing a user cannot learn from the panel was which file holds the memory."""
    panel = memory_settings.MemorySettings(make_config(tmp_path))
    assert panel.db_path.text() == str(tmp_path / "memory.db")
    assert panel.db_path.isReadOnly()
    assert str(tmp_path / "memory.db") in panel.db_path.toolTip()


def test_an_empty_database_path_shows_the_derived_one(app, tmp_path, monkeypatch) -> None:
    derived = tmp_path / "data" / "memory.db"
    monkeypatch.setattr(memory_settings, "memory_db_path", lambda: derived)
    config = make_config(tmp_path)
    config.set("memory.db_path", "")
    panel = memory_settings.MemorySettings(config)
    assert panel.db_path.text() == str(derived)
    assert str(derived) in panel.db_path_hint.text()


def test_notice_says_text_only_and_local(app, tmp_path) -> None:
    panel = memory_settings.MemorySettings(make_config(tmp_path))
    assert "text only" in panel.notice.text()
    assert "never a screenshot" in panel.notice.text()
    assert "stays on this machine" in panel.notice.text()


def test_apply_writes_every_field(app, tmp_path) -> None:
    config = make_config(tmp_path)
    panel = memory_settings.MemorySettings(config)
    panel.enabled.setChecked(True)
    panel.top_k.setValue(9)
    panel.min_similarity.setValue(0.5)
    panel.max_entries.setValue(100)
    panel.ttl_days.setValue(7)
    panel.dedupe.setChecked(False)
    panel.autocapture.setChecked(True)
    panel.embeddings_model.setText("embed-3")
    target = panel.apply_to_config()
    assert target.get("memory.enabled") is True
    assert target.get("memory.top_k") == 9
    assert target.get("memory.min_similarity") == 0.5
    assert target.get("memory.max_entries") == 100
    assert target.get("memory.ttl_days") == 7
    assert target.get("memory.dedupe") is False
    assert target.get("memory.autocapture") is True
    assert target.get("memory.embeddings_model") == "embed-3"


def test_unchecking_a_collection_removes_it_from_the_recall(app, tmp_path) -> None:
    panel = memory_settings.MemorySettings(make_config(tmp_path))
    for row in range(panel.collections.count()):
        item = panel.collections.item(row)
        if item.text() == "global":
            item.setCheckState(Qt.CheckState.Unchecked)
    target = panel.apply_to_config()
    assert target.get("memory.collections") == ["game"]


def test_a_weight_is_written_only_when_it_is_not_one(app, tmp_path) -> None:
    panel = memory_settings.MemorySettings(make_config(tmp_path))
    panel.collections.setCurrentRow(0)
    panel.weight.setValue(0.4)
    panel.apply_to_config()
    assert "global=0.4" in panel.apply_to_config().get("memory.weights")

    panel.weight.setValue(1.0)
    assert panel.apply_to_config().get("memory.weights") == []


def test_chroma_needs_a_url_and_shows_the_env_hint(app, tmp_path) -> None:
    panel = memory_settings.MemorySettings(make_config(tmp_path))
    assert not panel.chroma_url.isEnabled()
    panel.backend.setCurrentText("chroma")
    assert panel.chroma_url.isEnabled()
    assert "COACH_CHROMA_URL" in panel.env_hint.text()
    panel.chroma_url.setText("http://chroma.test:8000")
    target = panel.apply_to_config()
    assert target.get("memory.backend") == "chroma"
    assert target.get("memory.chroma_url") == "http://chroma.test:8000"


def test_browser_lists_filters_and_counts(app, tmp_path) -> None:
    store = make_store(tmp_path)
    store.remember("the alpha opener", collection="global")
    store.remember("the beta wall", collection="global")
    browser = memory_settings.MemoryBrowser(store)
    browser.refresh()
    assert browser.table.rowCount() == 2
    assert "2 shown" in browser.status.text()

    browser.search.setText("beta")
    assert browser.table.rowCount() == 1
    assert browser.selected_texts() == []

    browser.search.setText("")
    browser.collection.setCurrentText("global")
    assert browser.table.rowCount() == 2


def test_browser_deletes_the_selected_rows(app, tmp_path) -> None:
    store = make_store(tmp_path)
    store.remember("the alpha opener", collection="global")
    browser = memory_settings.MemoryBrowser(store)
    browser.refresh()
    browser.table.selectRow(0)
    assert browser.delete_selected() == 1
    assert store.count() == 0
    assert browser.table.rowCount() == 0


def test_browser_delete_all_clears_the_collection(app, tmp_path) -> None:
    store = make_store(tmp_path)
    store.remember("global note", collection="global")
    store.remember("game note")
    browser = memory_settings.MemoryBrowser(store)
    browser.collection.setCurrentText("global")
    assert browser.delete_all() == 1
    assert store.count() == 1


def test_browser_export_and_import_round_trip(app, tmp_path) -> None:
    store = make_store(tmp_path)
    store.remember("the alpha opener", collection="global")
    browser = memory_settings.MemoryBrowser(store)
    path = browser.export_to(tmp_path / "export" / "memory.json")
    assert path.exists()

    target = make_store(tmp_path / "other")
    other = memory_settings.MemoryBrowser(target)
    assert other.import_from(path) == (1, 0)
    assert target.count() == 1


def test_browser_reports_a_broken_store(app, tmp_path) -> None:
    class BrokenStore:
        def entries(self, collection=None, *, limit=200):
            raise MemoryError("the database is locked")

        def now(self):
            return 0.0

        def stats(self):
            raise AssertionError("stats must not be reached")

    browser = memory_settings.MemoryBrowser(BrokenStore())
    browser.refresh()
    assert "memory unavailable" in browser.status.text()
    assert browser.table.rowCount() == 0


def test_an_unconfirmed_limit_shows_the_count_and_deletes_only_when_accepted(app, tmp_path) -> None:
    """The upgrade path, driven through the widget: nothing goes until the button is clicked.

    The factory hands out a fresh store per call, exactly as the window's own factory does,
    because the panel closes what it opens.
    """
    from PySide6.QtTest import QTest

    config = make_config(tmp_path, enabled=True, ttl_days=30, ttl_confirmed=False)
    clock = [1_700_000_000.0]

    def factory() -> MemoryStore:
        return MemoryStore(config, clock=lambda: clock[0])

    opening = factory()
    opening.remember("an old summary")
    opening.close()
    clock[0] += 86_400 * 40

    panel = memory_settings.MemorySettings(config, store_factory=factory)
    panel.show()
    QApplication.processEvents()
    assert panel.ttl_confirm.isVisible() is True
    assert "1" in panel.ttl_pending.text()
    assert "30" in panel.ttl_confirm.text()

    QTest.mouseClick(panel.ttl_confirm, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    after = factory()
    try:
        assert after.count() == 0, "the accepted limit did not delete the old entry"
    finally:
        after.close()
    assert config.get("memory.ttl_confirmed") is True
    assert panel.ttl_confirm.isVisible() is False
    panel.close()


def test_a_confirmed_limit_shows_no_confirmation_row(app, tmp_path) -> None:
    panel = memory_settings.MemorySettings(make_config(tmp_path, ttl_days=30, ttl_confirmed=True))
    panel.show()
    QApplication.processEvents()
    assert panel.ttl_confirm.isVisible() is False
    assert panel.ttl_pending.isVisible() is False
    panel.close()


def test_confirming_without_a_store_still_records_the_choice(app, tmp_path) -> None:
    """The button is not decorative when the backend cannot open: the config still changes."""
    config = make_config(tmp_path, ttl_days=30, ttl_confirmed=False)
    panel = memory_settings.MemorySettings(config)
    panel.show()
    QApplication.processEvents()
    panel._confirm_ttl()
    assert config.get("memory.ttl_confirmed") is True
    assert panel.ttl_status.isVisible() is True
    panel.close()


def test_the_panels_speak_the_ui_language(app, tmp_path) -> None:
    """Both memory widgets take the translator: no English tag is left in a German window."""
    from coachhud.i18n import translator

    panel = memory_settings.MemorySettings(make_config(tmp_path), translator=translator("de-DE"))
    assert panel.collections.toolTip() == (
        "Angehakte Sammlungen werden von oben nach unten abgerufen."
    )
    assert panel.dedupe.text() == (
        "Eine bereits in derselben Sammlung gespeicherte Wiederholung überspringen"
    )

    browser = memory_settings.MemoryBrowser(make_store(tmp_path), translator=translator("de-DE"))
    assert browser.forget_button.text() == "Alle löschen"
    assert browser.export_button.text() == "Exportieren…"
    # The "all" row is translated too, and the filter still treats it as "no filter".
    assert browser.collection.itemText(0) == "alle"
    assert browser._selected_collection() is None


def test_a_long_chroma_url_is_read_from_its_start(app, tmp_path) -> None:
    panel = memory_settings.MemorySettings(
        make_config(tmp_path, backend="chroma", chroma_url="https://chroma.example.com/api/v2")
    )
    assert panel.chroma_url.text().startswith("https://chroma.example.com")
    assert panel.chroma_url.cursorPosition() == 0


def test_a_long_database_path_is_read_from_its_start(app, tmp_path) -> None:
    """The box shows the beginning of the file it opens, not the tail past a wide path."""
    deep = tmp_path / ("long-folder-" + "x" * 40) / "share" / "coachhud" / "memory.db"
    panel = memory_settings.MemorySettings(make_config(tmp_path, db_path=str(deep)))
    assert panel.db_path.text() == str(deep)
    assert panel.db_path.cursorPosition() == 0
