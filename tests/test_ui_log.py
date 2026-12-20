"""The log viewer and the settings dialog, exercised offscreen.

These are the two surfaces that replaced a console window and a wall of tabs, so they are
tested for what they promise: the viewer shows what the app logged, the dialog opens on a
section and saves through the window, and the window itself keeps working with the log
closed.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud import applog
from coachhud.config import load
from coachhud.i18n import translator as make_translator
from coachhud.ui.log_panel import LogPanel
from coachhud.ui.main_window import MainWindow
from coachhud.ui.settings_dialog import SECTION_KEYS, SettingsDialog


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


def make_window(tmp_path) -> MainWindow:
    return MainWindow(
        load(tmp_path / "config.toml"),
        asker=lambda question, **toggles: type("O", (), {"text": "hi", "notes": ()})(),
        window_state=lambda: None,
        path=tmp_path / "config.toml",
        trigger_threaded=False,
    )


def test_the_log_viewer_shows_what_the_app_logged(app) -> None:
    applog.install()
    applog.clear()
    applog.logger("tests.viewer").info("the window is attached")
    panel = LogPanel(make_translator("en"))
    assert "the window is attached" in panel.text()


def test_the_log_viewer_is_empty_until_something_is_logged(app) -> None:
    applog.install()
    applog.clear()
    panel = LogPanel(make_translator("en"))
    assert panel.text() == "Nothing logged yet."


def test_clearing_the_viewer_empties_the_buffer(app) -> None:
    applog.install()
    applog.logger("tests.clear").info("a line")
    panel = LogPanel(make_translator("en"))
    panel.clear()
    assert applog.recent() == []
    assert panel.text() == "Nothing logged yet."


def test_the_log_viewer_shows_the_redacted_mcp_call_log(app, tmp_path) -> None:
    """The MCP per-call JSONL is a source of the log viewer, redacted as written."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from coachhud.mcpclient.calllog import MCPCallLog

    secret = "sk-" + "z" * 24
    call_log = MCPCallLog(tmp_path / "mcp-calls.jsonl")
    call_log.append(
        {
            "time": "2026-01-01T00:00:00+00:00",
            "server": "fake",
            "tool": "echo",
            "policy": "ask",
            "status": "ok",
            "args": {"keys": ["text"], "chars": 5, "sha256": "0123456789abcdef"},
            "duration_ms": 12,
            "result_chars": 4,
            "truncated": False,
            "note": f"key {secret}",
        }
    )
    panel = LogPanel(make_translator("en"), call_log=call_log)
    panel.source.setFocus()
    QTest.keyClick(panel.source, Qt.Key.Key_Down)
    QTest.keyClick(panel.source, Qt.Key.Key_Down)
    assert panel.current_source() == "mcp"
    rendered = panel.text()
    assert "server=fake" in rendered and "tool=echo" in rendered
    assert "result_chars=4" in rendered and "truncated=no" in rendered
    assert secret not in rendered
    assert "key <redacted>" in rendered
    assert str(call_log.path) in panel.status.text()
    QTest.mouseClick(panel.clear_button, Qt.MouseButton.LeftButton)
    assert call_log.entries() == []
    assert panel.text() == "No MCP calls logged yet."


def test_the_log_viewer_shows_the_request_log(app, tmp_path) -> None:
    """The request log is the second JSONL source, with the level filter off."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from coachhud.pipeline.log import RequestLog

    request_log = RequestLog(tmp_path / "requests.jsonl")
    request_log.append(
        {
            "time": "2026-01-01T00:00:00+00:00",
            "mode": "coach",
            "state": "answered",
            "advice_id": "abc123def456",
            "answer_chars": 42,
        }
    )
    panel = LogPanel(make_translator("en"), request_log=request_log)
    panel.source.setFocus()
    QTest.keyClick(panel.source, Qt.Key.Key_Down)
    assert panel.current_source() == "requests"
    assert "mode=coach" in panel.text() and "advice_id=abc123def456" in panel.text()
    assert panel.level.isEnabled() is False
    QTest.keyClick(panel.source, Qt.Key.Key_Up)
    assert panel.current_source() == "app"
    assert panel.level.isEnabled() is True


def test_the_window_opens_and_closes_the_log_without_losing_the_answer(app, tmp_path) -> None:
    window = make_window(tmp_path)
    assert window.log_panel.isHidden() is True
    window.question.setText("what now?")
    window.ask_now()
    window._thread.wait(5000)
    QApplication.processEvents()
    assert window.toggle_log() is True
    assert window.log_panel.isHidden() is False
    assert window.log_button.isChecked() is True
    assert window.toggle_log(False) is False
    assert window.answer.toPlainText() == "hi"


def test_the_answer_can_be_copied(app, tmp_path) -> None:
    window = make_window(tmp_path)
    window.answer.setPlainText("hold the cooldown")
    assert window.copy_answer() == "hold the cooldown"
    clipboard = QApplication.clipboard()
    assert clipboard is not None and clipboard.text() == "hold the cooldown"
    assert window.status.text()


def test_the_settings_dialog_lists_every_section_once(app, tmp_path) -> None:
    window = make_window(tmp_path)
    dialog = window.settings_dialog
    assert isinstance(dialog, SettingsDialog)
    labels = window.tab_titles()
    assert len(labels) == len(SECTION_KEYS)
    assert len(set(labels)) == len(labels)
    assert dialog.stack.count() == len(SECTION_KEYS)
    assert dialog.open_section("mcp") is True
    assert dialog.current_key() == "mcp"
    assert dialog.open_section("does-not-exist") is False


def test_saving_from_the_dialog_writes_the_file_and_says_so(app, tmp_path) -> None:
    window = make_window(tmp_path)
    dialog = window.settings_dialog
    window.language_form.choose("language", "it")
    saved = dialog.save()
    assert saved is not None
    assert dialog.status.text() == window.status.text()
    assert "saved" in dialog.status.text().lower()


def test_opening_a_section_loads_the_memory_browser_only_then(app, tmp_path) -> None:
    from coachhud.memory import MemoryStore

    config = load(tmp_path / "config.toml")
    config.set("memory.db_path", str(tmp_path / "memory.db"))
    store = MemoryStore(config, clock=lambda: 1_700_000_000.0)
    store.remember("the alpha opener comes from the north", collection="global")
    window = MainWindow(
        config,
        window_state=lambda: None,
        memory_store_factory=lambda: store,
        path=tmp_path / "config.toml",
        trigger_threaded=False,
    )
    assert window.memory_browser.table.rowCount() == 0
    window.settings_dialog.open_section("memory")
    assert window.memory_browser.table.rowCount() == 1


def test_the_settings_dialog_fits_on_a_laptop_screen(app, tmp_path) -> None:
    """The dialog must honour its own size, not be clamped by the tallest page it holds."""
    window = make_window(tmp_path)
    dialog = window.settings_dialog
    dialog.resize(1040, 760)
    dialog.show()
    try:
        assert dialog.height() == 760
        assert dialog.minimumSizeHint().height() < 800
    finally:
        dialog.close()
