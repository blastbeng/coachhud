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


def test_launch_applies_the_default_theme_to_the_window(app, tmp_path) -> None:
    from coachhud.theme import DEFAULT_THEME_ID
    from coachhud.ui.main_window import MainWindow

    config = load(tmp_path / "config.toml")
    config.set("app.onboarded", True)
    config.set("app.fair_play_ack", True)
    result = launch(config, execute=False)
    assert result.started is True

    window = next(
        (
            widget
            for widget in QApplication.topLevelWidgets()
            if isinstance(widget, MainWindow) and widget.config is config
        ),
        None,
    )
    assert window is not None
    assert window.theme_editor.picker.currentData() == DEFAULT_THEME_ID
    assert window.styleSheet() == stylesheet(load_theme(DEFAULT_THEME_ID))
    window.close()


def test_launch_never_reattaches_the_window_from_the_previous_run(app, tmp_path) -> None:
    from coachhud.ui.main_window import MainWindow

    config = load(tmp_path / "config.toml")
    config.set("app.onboarded", True)
    config.set("app.fair_play_ack", True)
    config.set("capture.target_process", "PathOfExileSteam.exe")
    config.set("capture.target_class", "POEWindow")
    config.set("capture.target_hwnd", 4242)
    config.set("capture.target_handle", "hwnd:4242")
    result = launch(config, execute=False)
    assert result.started is True

    # Every start begins with nothing attached: the player picks a window like in OBS.
    assert config.get("capture.target_process") == ""
    assert config.get("capture.target_class") == ""
    assert config.get("capture.target_hwnd") == 0
    assert config.get("capture.target_handle") == ""
    window = next(
        (
            widget
            for widget in QApplication.topLevelWidgets()
            if isinstance(widget, MainWindow) and widget.config is config
        ),
        None,
    )
    assert window is not None
    assert window.state.text() == window.translator.text("window.none")
    assert not window.coach_running()
    window.close()


def test_a_disabled_ghost_button_does_not_look_pressable(app) -> None:
    from coachhud.delivery.qtutil import rgba

    theme = load_theme()
    sheet = stylesheet(theme)
    assert 'QPushButton[variant="ghost"]:disabled' in sheet
    # The rule has to beat the attribute selector above it, or the control stays bright.
    dimmed = rgba(theme.color("text_muted"), 0.45).lower()
    rule = sheet.split('QPushButton[variant="ghost"]:disabled', 1)[1].split("}", 1)[0]
    assert dimmed in rule.lower()


# ----------------------------------------------------------------- first-run language
def test_a_first_run_opens_in_the_desktop_language(tmp_path) -> None:
    """The brief's default: the interface follows the desktop when a catalog exists."""
    from coachhud.ui.app import adopt_desktop_language

    config = load(tmp_path / "config.toml")
    assert adopt_desktop_language(config, language="de-DE") == "de-DE"
    assert config.get("app.language") == "de-DE"


def test_a_shipped_tier_two_desktop_language_is_adopted(tmp_path) -> None:
    """Japanese ships a catalogue, so a Japanese desktop opens in Japanese."""
    from coachhud.ui.app import adopt_desktop_language

    config = load(tmp_path / "config.toml")
    assert adopt_desktop_language(config, language="ja-JP") == "ja-JP"
    assert config.get("app.language") == "ja-JP"


def test_a_desktop_language_without_a_catalog_leaves_english(tmp_path) -> None:
    """No Dutch catalog, so a Dutch desktop opens in English, not in nothing."""
    from coachhud.ui.app import adopt_desktop_language

    config = load(tmp_path / "config.toml")
    assert adopt_desktop_language(config, language="nl-NL") == "en"
    assert config.get("app.language") == "en"


def test_a_stored_language_survives_the_next_start(tmp_path) -> None:
    """Once setup is done, the language is the player's, and the desktop is not consulted."""
    from coachhud.ui.app import adopt_desktop_language

    config = load(tmp_path / "config.toml")
    config.set("app.onboarded", True)
    config.set("app.language", "it")
    assert adopt_desktop_language(config, language="de-DE") == "it"
    assert config.get("app.language") == "it"


def test_a_language_written_by_hand_is_not_replaced(tmp_path) -> None:
    """A config that names a language before setup is a deliberate value, not the default."""
    from coachhud.ui.app import adopt_desktop_language

    config = load(tmp_path / "config.toml")
    config.set("app.language", "fr-FR")
    assert adopt_desktop_language(config, language="de-DE") == "fr-FR"


def test_an_explicit_locale_flag_is_not_replaced_by_the_desktop_one(app, tmp_path) -> None:
    """``--locale en`` means English even on a German desktop: adoption is off for that run."""
    config = load(tmp_path / "config.toml")
    config.set("app.onboarded", True)
    config.set("app.fair_play_ack", True)
    result = launch(config, execute=False, adopt_language=False)
    assert result.started is True
    assert config.get("app.language") == "en"


def test_launch_adopts_the_language_the_desktop_reports(app, tmp_path) -> None:
    """With adoption on, the window is built in the language ``system_language`` answers."""
    from coachhud.i18n import system_language

    config = load(tmp_path / "config.toml")
    config.set("app.onboarded", True)
    config.set("app.fair_play_ack", True)
    result = launch(config, execute=False)
    assert result.started is True
    assert config.get("app.language") == system_language()


def test_the_application_font_falls_back_to_the_cjk_and_thai_faces(app) -> None:
    """The interface font carries the CJK and Thai faces as explicit fallbacks.

    On Windows Qt's script-based fallback leaves a script-neutral codepoint such as the
    prolonged sound mark (U+30FC) in the primary face, which paints the missing-glyph box
    even though a CJK font is installed. Naming the system faces in the application font's
    family chain makes every glyph of the shipped catalogues resolve.
    """
    from PySide6.QtGui import QFontDatabase

    from coachhud.delivery.qtapp import FALLBACK_FAMILIES, ensure_app, install_font_fallbacks

    application, reason = ensure_app()
    assert application is not None, reason
    families = list(application.font().families())
    assert families, "the application font has no family at all"
    for family in FALLBACK_FAMILIES:
        assert families.count(family) == 1, family
    # Every shipped script the platform can draw is reached by the chain, whatever name the
    # platform gives its face (Windows Server ships MS Gothic and SimSun rather than Yu
    # Gothic), without turning the chain into a list of every installed font.
    shipped = {
        QFontDatabase.WritingSystem.Japanese,
        QFontDatabase.WritingSystem.SimplifiedChinese,
        QFontDatabase.WritingSystem.TraditionalChinese,
        QFontDatabase.WritingSystem.Korean,
        QFontDatabase.WritingSystem.Thai,
    }
    installed = set(QFontDatabase.families())
    available: set[object] = set()
    covered: set[object] = set()
    for family in installed:
        scripts = shipped.intersection(QFontDatabase.writingSystems(family))
        available |= scripts
        if family in families:
            covered |= scripts
    assert available <= covered, available - covered
    # A second start must not grow the chain or reorder the primary family.
    assert install_font_fallbacks(application) == families
    assert families[0] not in FALLBACK_FAMILIES

    # Each locale that needs a non-Latin face leads with the face for its own script:
    # a Windows image where Malgun Gothic, SimSun and MS Gothic coexist must not put
    # Japanese text in the Korean Han face or Simplified Chinese in the Japanese one.
    from coachhud.delivery.qtapp import LOCALE_SCRIPTS, SCRIPT_FAMILIES

    for locale, script in LOCALE_SCRIPTS.items():
        chain = install_font_fallbacks(application, locale)
        assert chain[0] == families[0]
        assert chain[1] == SCRIPT_FAMILIES[script][0]
        assert set(chain[1:]) >= set(FALLBACK_FAMILIES)
    japanese = install_font_fallbacks(application, "ja-JP")
    chinese = install_font_fallbacks(application, "zh-CN")
    assert japanese[1] == "Noto Sans CJK JP"
    assert chinese[1] == "Noto Sans CJK SC"
    assert install_font_fallbacks(application) == families


def test_the_installed_font_scan_is_cached_for_the_process(app) -> None:
    """The per-family writing-system scan is slow on a Windows font folder: it runs once."""
    from coachhud.delivery import qtapp

    qtapp._installed_supports.cache_clear()
    first = qtapp._installed_supports()
    assert qtapp._installed_supports() is first
