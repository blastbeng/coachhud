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
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from coachhud import applog
from coachhud.config import Config, ConfigError
from coachhud.i18n import DEFAULT_LANGUAGE, Translator, system_language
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


def detach_console() -> bool:
    """Close the console window a Windows build inherits, and return whether it did.

    The packaged executable keeps its console so ``--doctor`` and ``--ask`` can print
    where a user expects it. Started as a GUI, that same console would sit behind the
    game for the whole session with the app's own lines in it. Detaching it once the
    window is about to open closes the window when nothing else is attached; every line
    the app produces goes to the in-app log and to its log file instead. On any other
    platform, and when there is no console to detach, this is a no-op.
    """
    if sys.platform != "win32":  # pragma: no cover - the Windows branch is the only one
        return False
    try:  # pragma: no cover - needs a Windows console to exercise
        import ctypes

        return bool(ctypes.windll.kernel32.FreeConsole())
    except Exception:  # pragma: no cover - a locked-down host is not an error
        return False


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


def desktop_language() -> str:
    """Return the UI language the desktop asks for, or English when it ships no catalog.

    Qt is the authority here: ``QLocale.system()`` reads the same setting the desktop
    uses on Windows and on Linux alike, where the POSIX variables alone would miss a
    per-user language chosen in the settings panel.
    """
    try:
        from PySide6.QtCore import QLocale
    except ImportError:  # a build without the Qt runtime: the POSIX variables decide
        return system_language()
    return system_language(raw=QLocale.system().name())


def adopt_desktop_language(config: Config, *, language: str | None = None) -> str:
    """Make the desktop language the first-run default and return the language in force.

    The brief says the interface opens in the system language when a catalog for it
    exists, and in English otherwise. Only a first run adopts it: once the walkthrough
    has run, ``app.language`` is what the player picked there, and a value that differs
    from the factory default was written on purpose — a hand-edited config or a
    ``--set app.language=``. ``language`` is the answer a caller already has; the GUI
    passes nothing and Qt answers.
    """
    stored = str(config.get("app.language", "") or "").strip()
    if bool(config.get("app.onboarded")):
        return stored or DEFAULT_LANGUAGE
    if stored and stored != DEFAULT_LANGUAGE:
        return stored
    # ``language`` is a desktop locale name, not a promise: it is matched against the
    # catalogs that ship, exactly like the one Qt reports.
    wanted = system_language(raw=language) if language else desktop_language()
    if wanted and wanted != stored:
        config.set("app.language", wanted)
    return wanted or DEFAULT_LANGUAGE


def launch(
    config: Config,
    *,
    execute: bool = True,
    force_onboarding: bool | None = None,
    translator: Translator | None = None,
    adopt_language: bool = True,
) -> LaunchResult:
    """Start the GUI; return whether it started and, when it did not, why.

    ``adopt_language`` is False when the command line already named the language
    (``--locale``): an explicit choice is never replaced by the desktop one.
    """
    if os.environ.get(GUI_ENV):
        return LaunchResult(False, f"the GUI is disabled by {GUI_ENV}")

    from coachhud.delivery.qtapp import ensure_app, install_font_fallbacks

    application, reason = ensure_app()
    if application is None:
        return LaunchResult(False, reason)

    # The window is the log: the console a packaged build inherits is closed here, and
    # every line lands in the viewer and in the log file under the user data directory.
    log_path = applog.install()
    detach_console()
    log = applog.logger(__name__)
    log.info("GUI starting (log: %s)", log_path or "in memory only")

    language = (
        adopt_desktop_language(config)
        if adopt_language
        else str(config.get("app.language", "") or DEFAULT_LANGUAGE)
    )
    install_font_fallbacks(application, language)
    vocabulary = translator or make_translator(language)
    theme, warning = resolve_theme(str(config.get("app.theme", "") or ""))
    apply_theme(application, theme)

    # Attachment is explicit on every start, like OBS: a window from the previous run is
    # never re-attached behind the player's back. The detachment is in memory so the run
    # starts with nothing selected; the picker is what attaches a window from here.
    from coachhud.capture import Identity, IdentityError, clear_target

    try:
        previous = Identity.from_config(config)
        forgotten = "" if previous.empty else previous.describe()
    except IdentityError:
        forgotten = "an invalid stored window identity"
    if forgotten:
        clear_target(config)
        log.info("starting with no window attached (forgot %s)", forgotten)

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

    language = str(config.get("app.language", "") or language)
    install_font_fallbacks(application, language)
    vocabulary = translator or make_translator(language)
    # The walkthrough can save a different language or theme; resolve and paint the
    # theme again so the first window opens on what the configuration now holds.
    theme, warning = resolve_theme(str(config.get("app.theme", "") or ""))
    apply_theme(application, theme)
    window = build_window(config, translator=vocabulary)
    window.status.setText(warning or "")
    window.show()
    if execute:
        application.exec()
    return LaunchResult(True, warning, saved=saved, onboarded=walkthrough)


__all__ = [
    "GUI_ENV",
    "LaunchResult",
    "adopt_desktop_language",
    "apply_theme",
    "build_window",
    "desktop_language",
    "detach_console",
    "launch",
    "needs_onboarding",
]
