"""Starting the shell: the walking-once rule, the theme, and the headless report.

``launch`` is called with ``execute=False`` so no event loop runs, and the GUI guard is
exercised through the environment variable the headless gates set. The first-run rule is
asserted on the two configuration keys and nothing else.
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
from coachhud.theme import load_theme
from coachhud.ui.app import (
    GUI_ENV,
    LaunchResult,
    apply_theme,
    launch,
    needs_onboarding,
)
from coachhud.ui.styling import stylesheet


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch):
    """Never let an inherited guard or configuration path leak into a test."""
    monkeypatch.delenv(GUI_ENV, raising=False)


def test_a_fresh_configuration_needs_the_walkthrough(tmp_path) -> None:
    assert needs_onboarding(load(tmp_path / "config.toml")) is True


@pytest.mark.parametrize(("onboarded", "ack"), [(True, False), (False, True)])
def test_both_keys_are_required(tmp_path, onboarded: bool, ack: bool) -> None:
    config = load(tmp_path / "config.toml")
    config.set("app.onboarded", onboarded)
    config.set("app.fair_play_ack", ack)
    assert needs_onboarding(config) is True


def test_a_fully_set_up_install_skips_the_walkthrough(tmp_path) -> None:
    config = load(tmp_path / "config.toml")
    config.set("app.onboarded", True)
    config.set("app.fair_play_ack", True)
    assert needs_onboarding(config) is False


def test_the_guard_reports_instead_of_starting(app, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(GUI_ENV, "1")
    result = launch(load(tmp_path / "config.toml"))
    assert result == LaunchResult(False, f"the GUI is disabled by {GUI_ENV}")
    assert result.started is False


def test_the_theme_is_applied_to_the_whole_application(app) -> None:
    sheet = apply_theme(app, load_theme())
    assert sheet == stylesheet(load_theme())
    assert "CoachHUD" not in sheet
    assert app.styleSheet() == sheet


def test_the_stylesheet_uses_only_token_values(app) -> None:
    from coachhud.delivery.qtutil import rgba

    theme = load_theme()
    sheet = stylesheet(theme).lower()
    for token in ("background", "surface", "accent", "text", "error"):
        assert rgba(theme.color(token)).lower() in sheet, token
    # Qt is handed rgba() values, so no raw hex colour reaches the sheet; the only
    # "#" left is the object-name selector of the application root.
    import re

    assert re.findall(r"#[0-9a-f]{3,8}\b", sheet) == []


def test_launch_starts_the_window_without_the_walkthrough(app, tmp_path) -> None:
    config = load(tmp_path / "config.toml")
    config.set("app.onboarded", True)
    config.set("app.fair_play_ack", True)
    result = launch(config, execute=False)
    assert result.started is True
    assert result.onboarded is False
    assert result.detail == ""


def test_a_disabled_ghost_button_does_not_look_pressable(app) -> None:
    from coachhud.delivery.qtutil import rgba

    theme = load_theme()
    sheet = stylesheet(theme)
    assert 'QPushButton[variant="ghost"]:disabled' in sheet
    # The rule has to beat the attribute selector above it, or the control stays bright.
    dimmed = rgba(theme.color("text_muted"), 0.45).lower()
    rule = sheet.split('QPushButton[variant="ghost"]:disabled', 1)[1].split("}", 1)[0]
    assert dimmed in rule.lower()
