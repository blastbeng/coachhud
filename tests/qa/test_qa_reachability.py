"""Reachability and dead-control gates: every screen opens, every control does something.

This is the companion of ``scripts/qa-walk.py``. The walkthrough proves a flow; these
tests prove the parts of the interface a single flow would miss:

* every settings section the navigation advertises is constructible and reachable with the
  keyboard alone, which is what makes the accessibility claim true rather than stylistic;
* no enabled button is a no-op: each one either has a receiver on ``clicked``/``toggled``
  or is listed as a control whose *state* the app reads at ask time (the three per-request
  switches);
* the window's own action buttons really act, asserted on their observable effect.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QAbstractButton, QApplication, QWidget
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.config import load
from coachhud.ui.main_window import TAB_KEYS, MainWindow


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


@pytest.fixture(scope="module")
def window(app, tmp_path_factory):
    root = tmp_path_factory.mktemp("reachability")
    built = MainWindow(
        load(root / "config.toml"), path=root / "config.toml", trigger_threaded=False
    )
    # A hidden window reports every child as not visible, which would make the
    # "the log panel opens" assertion meaningless instead of false.
    built.show()
    QApplication.processEvents()
    yield built
    built.close()


def _click(widget: QWidget) -> None:
    QTest.mouseClick(
        widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, widget.rect().center()
    )
    QApplication.processEvents()


def test_every_advertised_section_has_a_page(window) -> None:
    assert set(window._pages) == set(TAB_KEYS)
    for key in TAB_KEYS:
        page = window._pages[key]
        assert isinstance(page, QWidget), f"{key}: not a widget"
        assert page.layout() is not None or page.findChildren(QWidget), f"{key}: an empty page"


def test_every_section_is_reachable_with_the_keyboard(window) -> None:
    """Walk the navigation with the arrow keys; every section must be visited."""
    dialog = window.settings_dialog
    dialog.show()
    QApplication.processEvents()
    nav = dialog.nav
    nav.setFocus()
    # Start from the first row, then move down until the selection stops changing.
    nav.setCurrentRow(0)
    QApplication.processEvents()
    visited: list[str] = []
    for _ in range(nav.count() * 2):
        key = dialog.current_key()
        if key and (not visited or visited[-1] != key):
            visited.append(key)
        if nav.currentRow() >= nav.count() - 1:
            break
        QTest.keyClick(nav, Qt.Key.Key_Down)
        QApplication.processEvents()
    dialog.close()
    missing = [key for key in TAB_KEYS if key not in visited]
    assert not missing, f"unreachable with the keyboard: {missing}"


def test_no_enabled_button_is_a_no_op(window) -> None:
    """Every control either has a receiver or is one whose state the ask reads."""
    state_only = {id(window.toggle_search), id(window.toggle_memory), id(window.toggle_tools)}
    dead: list[str] = []
    for key, page in window._pages.items():
        for button in page.findChildren(QAbstractButton):
            if not button.isEnabled() or id(button) in state_only:
                continue
            if button.receivers("2clicked()") or button.receivers("2toggled(bool)"):
                continue
            dead.append(f"{key}: {type(button).__name__} {button.text()!r}")
    for button in (
        window.settings_button,
        window.log_button,
        window.history_button,
        window.copy_button,
        window.change_button,
        window.detach_button,
        window.probe_button,
        window.ask_button,
        window.refresh_config_button,
    ):
        if button.receivers("2clicked()") or button.receivers("2toggled(bool)"):
            continue
        dead.append(f"window: {type(button).__name__} {button.text()!r}")
    assert not dead, "enabled controls that do nothing:\n" + "\n".join(dead)


def test_the_action_buttons_have_their_effect(window) -> None:
    """Click the window's own controls and assert what the user gets."""
    window.answer.setPlainText("the last answer")
    _click(window.copy_button)
    kept = QApplication.clipboard().text()
    assert kept == "the last answer"

    _click(window.log_button)
    assert window.log_panel.isVisible() is True
    _click(window.log_button)
    assert window.log_panel.isVisible() is False

    _click(window.history_button)
    assert window.history_panel.isVisible() is True
    _click(window.history_button)
    assert window.history_panel.isVisible() is False

    window.config_preview.clear()
    _click(window.refresh_config_button)
    assert window.config_preview.toPlainText().strip()
