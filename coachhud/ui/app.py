"""Starting the graphical shell: the first-run walkthrough, the theme, the window.

``coachhud`` with no arguments comes here. The walkthrough runs once — until
``app.onboarded`` and ``app.fair_play_ack`` are both true — and the theme is applied to
the whole application from the tokens, so the window, the tabs and the dialogs share
one palette.

A missing display is a report, not a crash: :func:`launch` returns the reason and the
CLI falls back to its help. That keeps the headless gates honest and keeps the
"coachhud" command usable over SSH.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from coachhud.config import Config, ConfigError
from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator
from coachhud.theme import Theme, resolve_theme
from coachhud.ui.main_window import MainWindow, create_window
from coachhud.ui.styling import stylesheet

#: Setting this to any non-empty value makes ``coachhud`` behave like a headless build.
GUI_ENV = "COACHHUD_NO_GUI"


@dataclass(frozen=True)
class LaunchResult:
    """What happened when the GUI was asked to start."""

    started: bool
    detail: str = ""
    saved: Path | None = None
    onboarded: bool = False


def apply_theme(application: Any, theme: Theme) -> str:
    """Paint the whole application with the tokens of ``theme`` and return the sheet."""
    sheet = stylesheet(theme)
    application.setStyleSheet(sheet)
    return sheet


def needs_onboarding(config: Config) -> bool:
    """Return True while the walkthrough or the fair-play notice still has to be shown."""
    return not (bool(config.get("app.onboarded")) and bool(config.get("app.fair_play_ack")))


def build_window(config: Config, translator: Translator | None = None, **kwargs: Any) -> MainWindow:
    """Build the main window for ``config``, optionally with injected collaborators."""
    return create_window(config, translator=translator, **kwargs)


def launch(
    config: Config,
    *,
    execute: bool = True,
    force_onboarding: bool | None = None,
    translator: Translator | None = None,
) -> LaunchResult:
    """Start the GUI; return whether it started and, when it did not, why."""
    if os.environ.get(GUI_ENV):
        return LaunchResult(False, f"the GUI is disabled by {GUI_ENV}")

    from coachhud.delivery.qtapp import ensure_app

    application, reason = ensure_app()
    if application is None:
        return LaunchResult(False, reason)

    vocabulary = translator or make_translator(config.get("app.language", "en"))
    theme, warning = resolve_theme(str(config.get("app.theme", "") or ""))
    apply_theme(application, theme)

    walkthrough = needs_onboarding(config) if force_onboarding is None else force_onboarding
    saved: Path | None = None
    if walkthrough:
        from coachhud.ui.onboarding import OnboardingWizard

        wizard = OnboardingWizard(config, translator=vocabulary)
        if not wizard.exec():
            return LaunchResult(False, vocabulary.text("onboarding.cancelled"))
        try:
            saved = config.save()
        except (ConfigError, OSError) as exc:
            return LaunchResult(False, str(exc))

    window = build_window(config, translator=vocabulary)
    window.status.setText(warning or "")
    window.show()
    if execute:
        application.exec()
    return LaunchResult(True, warning, saved=saved, onboarded=walkthrough)


__all__ = [
    "GUI_ENV",
    "LaunchResult",
    "apply_theme",
    "build_window",
    "launch",
    "needs_onboarding",
]
