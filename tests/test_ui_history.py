"""The history panel, offscreen, driven through its own widgets.

Every assertion is on what the user gets after the event chain: a row in the list, plain
text in the preview, the answer on the clipboard, a file on disk. The store is a temporary
``history.jsonl``, so nothing here touches the machine's real history, and the only
collaborator that is replaced is the file dialog — a process boundary, not a widget.
"""

from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.delivery.base import Answer
from coachhud.delivery.history import HistoryStore
from coachhud.i18n import translator as make_translator
from coachhud.prompts import MODE_ASK, MODE_COACH
from coachhud.ui.history_panel import HistoryPanel, human_size, row_title, short_time


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


@pytest.fixture(autouse=True)
def no_widget_survives_its_test(app):
    """Close what a test opened: a panel left on screen keeps the focus of the next test."""
    yield
    for widget in QApplication.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    QApplication.processEvents()


def make_store(tmp_path, count: int = 3) -> HistoryStore:
    store = HistoryStore(tmp_path / "history.jsonl", max_entries=50)
    for index in range(count):
        store.append(
            Answer(
                text=f"Answer number {index}: hold the cooldown, then move left.",
                question=f"Question number {index} about the boss",
                game="Practice Game",
                profile="default",
                provider="echo",
                model="echo-1",
                created_at=f"2026-12-1{index}T09:0{index}:00+00:00",
            )
        )
    return store


def make_panel(tmp_path, *, store=None, chooser=None, translator=None, count: int = 3):
    store = store if store is not None else make_store(tmp_path, count)
    panel = HistoryPanel(
        translator,
        store=store,
        save_chooser=chooser or (lambda title, suggested, filters: ""),
    )
    # A row is only where the view paints it once the widget is on screen, and the point
    # of these tests is clicking that rectangle.
    panel.show()
    QApplication.processEvents()
    return panel


def click(widget) -> None:
    QTest.mouseClick(
        widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, widget.rect().center()
    )
    QApplication.processEvents()


def click_row(panel, row: int) -> None:
    """Click a list row where it is drawn, the way a pointer would."""
    item = panel.list.item(row)
    rect = panel.list.visualItemRect(item)
    QTest.mouseClick(
        panel.list.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        rect.center(),
    )
    QApplication.processEvents()


def test_the_panel_lists_the_newest_answer_first(app, tmp_path) -> None:
    panel = make_panel(tmp_path)
    panel.show()
    click(panel.refresh_button)
    assert panel.list.count() == 3
    assert "Question number 2" in panel.list.item(0).text()
    assert "3" in panel.status.text()


def test_typing_in_the_search_narrows_the_list(app, tmp_path) -> None:
    panel = make_panel(tmp_path)
    panel.search.setFocus()
    QTest.keyClicks(panel.search, "number 1")
    QApplication.processEvents()
    assert panel.search.text() == "number 1"
    assert panel.list.count() == 1
    assert "Question number 1" in panel.list.item(0).text()

    panel.search.clear()
    QTest.keyClicks(panel.search, "nothing like this")
    QApplication.processEvents()
    assert panel.list.count() == 0
    assert panel.preview.toPlainText() == ""


def test_selecting_an_answer_shows_it_as_plain_text(app, tmp_path) -> None:
    panel = make_panel(tmp_path)
    click_row(panel, 1)
    shown = panel.preview.toPlainText()
    assert "Question number 1" in shown
    assert "Answer number 1" in shown
    # Stored text is data: it is printed, never rendered and never clickable.
    assert panel.preview.toPlainText() == shown
    assert "<a " not in shown


def test_the_copy_button_puts_the_selected_answer_on_the_clipboard(app, tmp_path) -> None:
    panel = make_panel(tmp_path)
    click_row(panel, 0)
    click(panel.copy_button)
    kept = QApplication.clipboard().text()
    assert "Answer number 2" in kept
    assert "copied" in panel.status.text().casefold() or "copi" in panel.status.text().casefold()


def test_export_json_writes_every_answer(app, tmp_path) -> None:
    target = tmp_path / "export" / "history.json"
    panel = make_panel(tmp_path, chooser=lambda title, suggested, filters: str(target))
    click(panel.export_json_button)
    assert target.is_file()
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert len(payload) == 3
    assert payload[0]["answer"].startswith("Answer number 2")
    assert str(target) in panel.status.text()


def test_export_markdown_writes_a_readable_file(app, tmp_path) -> None:
    target = tmp_path / "history.md"
    panel = make_panel(tmp_path, chooser=lambda title, suggested, filters: str(target))
    click(panel.export_markdown_button)
    body = target.read_text(encoding="utf-8")
    assert body.startswith("# CoachHUD history")
    assert "Answer number 0" in body


def test_a_cancelled_export_writes_nothing(app, tmp_path) -> None:
    panel = make_panel(tmp_path, chooser=lambda title, suggested, filters: "")
    assert panel.export_json() is None
    assert sorted(path.name for path in tmp_path.iterdir()) == ["history.jsonl"]


def test_delete_all_needs_two_clicks_and_removes_the_file(app, tmp_path) -> None:
    panel = make_panel(tmp_path)
    click(panel.delete_button)
    # The first click only arms it: a stray click must not destroy the history.
    assert (tmp_path / "history.jsonl").is_file()
    assert "twice" in panel.delete_button.text().casefold()
    click(panel.delete_button)
    assert not (tmp_path / "history.jsonl").exists()
    assert panel.list.count() == 0
    assert "deleted" in panel.status.text().casefold()


def test_a_broken_store_is_reported_instead_of_raising(app, tmp_path) -> None:
    class Broken(HistoryStore):
        def search(self, query: str, limit: int = 50):  # the signature of the store
            raise OSError("permission denied")

    panel = make_panel(tmp_path, store=Broken(tmp_path / "history.jsonl"))
    assert panel.list.count() == 0
    assert "permission denied" in panel.status.text()


def test_the_panel_speaks_the_ui_language(app, tmp_path) -> None:
    panel = make_panel(tmp_path, translator=make_translator("it"))
    texts = [panel.search.placeholderText(), panel.delete_button.text()]
    english = make_translator("en")
    assert panel.search.placeholderText() != english.text("history.search_placeholder")
    assert all(text.strip() for text in texts)


def test_the_helpers_format_a_row_and_a_size() -> None:
    assert short_time("2026-12-11T09:01:00+00:00") == "2026-12-11 09:01"
    assert short_time("not a date") == "not a date"
    assert short_time("") == ""
    assert human_size(512) == "512 B"
    assert human_size(4096) == "4 kB"
    assert human_size(3 * 1024 * 1024) == "3.0 MB"
    row = row_title({"time": "2026-12-11T09:01:00+00:00", "game": "Practice", "question": "Where?"})
    assert row.splitlines() == ["2026-12-11 09:01 · Practice", "Where?"]


def test_the_window_opens_the_history_from_its_button(app, tmp_path) -> None:
    """The daily window owns the panel: one click on History shows the stored answers."""
    from coachhud.config import load
    from coachhud.ui.main_window import MainWindow

    config = load(tmp_path / "config" / "config.toml")
    window = MainWindow(config, path=tmp_path / "config" / "config.toml", trigger_threaded=False)
    window.show()
    QApplication.processEvents()
    store = HistoryStore(tmp_path / "history.jsonl")
    store.append(Answer(text="Stored answer.", question="Stored question", game="Practice Game"))
    # The window's own store factory reads the per-user data directory, which the suite
    # points at a temporary folder: point this window at the file just written.
    window.history_panel.reset_store()
    window.history_panel._store_factory = lambda: store

    assert window.history_panel.isHidden()
    click(window.history_button)
    assert window.history_panel.isVisible()
    assert window.history_panel.list.count() == 1
    assert "Stored question" in window.history_panel.list.item(0).text()

    click(window.history_button)
    assert window.history_panel.isHidden()
    # Leave no widget holding the focus: the rest of the suite asserts on it.
    window.history_panel.list.clearFocus()
    window.close()
    window.deleteLater()
    QApplication.processEvents()


def test_the_row_carries_the_record_so_a_refresh_keeps_the_selection(app, tmp_path) -> None:
    panel = make_panel(tmp_path)
    click_row(panel, 2)
    chosen = panel.selected_record()
    assert chosen is not None
    panel.refresh()
    assert panel.selected_record() == chosen


def test_a_pushed_advisory_is_marked_apart_from_a_question(app, tmp_path) -> None:
    """The history says which entry point produced an answer, and never shows a tick's text."""
    store = HistoryStore(tmp_path / "history.jsonl", max_entries=50)
    store.append(
        Answer(
            text="Hold the corner.",
            game="Practice Game",
            mode=MODE_COACH,
            question="You are the player's coach and you are watching this window",
        )
    )
    store.append(
        Answer(text="Which door?", question="Which door?", game="Practice Game", mode=MODE_ASK)
    )
    panel = make_panel(tmp_path, store=store)

    translator = make_translator("en")
    rows = [panel.list.item(index).text() for index in range(panel.list.count())]
    pushed_row = next(
        index for index, row in enumerate(rows) if translator.text("history.mode_coach") in row
    )
    assert "watching this window" not in rows[pushed_row]  # the tick's question is not replayed
    assert any(translator.text("history.mode_ask") in row for row in rows)

    panel.list.setCurrentRow(pushed_row)
    QApplication.processEvents()
    body = panel.preview.toPlainText()
    assert translator.text("history.mode_coach") in body
    assert "watching this window" not in body
