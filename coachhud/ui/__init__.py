"""Qt user interface: the main window, the walkthrough and the settings screens.

``coachhud`` with no arguments opens :class:`MainWindow`, and the first run goes
through :class:`OnboardingWizard`, which states the fair-play position before anything
else. Every settings screen edits the configuration and nothing else, and the whole
shell is painted from theme tokens (:mod:`coachhud.ui.styling`).

``vision_notice`` lives in :mod:`coachhud.ui.provider_info` and needs no Qt, so the
text-only rule is testable even where the Qt runtime libraries are absent. Everything
Qt-backed is imported lazily for the same reason: importing this package must not
require a display or the Qt shared libraries.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from coachhud.ui.provider_info import TIER_LABELS, vision_notice

if TYPE_CHECKING:  # pragma: no cover - typing only
    from coachhud.ui.app import LaunchResult as LaunchResult
    from coachhud.ui.app import launch as launch
    from coachhud.ui.form import ChannelList as ChannelList
    from coachhud.ui.form import SettingsForm as SettingsForm
    from coachhud.ui.main_window import TAB_KEYS as TAB_KEYS
    from coachhud.ui.main_window import MainWindow as MainWindow
    from coachhud.ui.mcp_settings import MCPSettings as MCPSettings
    from coachhud.ui.memory_settings import MemoryBrowser as MemoryBrowser
    from coachhud.ui.memory_settings import MemorySettings as MemorySettings
    from coachhud.ui.onboarding import OnboardingWizard as OnboardingWizard
    from coachhud.ui.prompt_editor import PromptEditor as PromptEditor
    from coachhud.ui.provider_picker import ProviderPicker as ProviderPicker
    from coachhud.ui.search_settings import SearchSettings as SearchSettings
    from coachhud.ui.styling import stylesheet as stylesheet
    from coachhud.ui.theme_editor import ThemeEditor as ThemeEditor

__all__ = [
    "TAB_KEYS",
    "TIER_LABELS",
    "ChannelList",
    "LaunchResult",
    "MCPSettings",
    "MainWindow",
    "MemoryBrowser",
    "MemorySettings",
    "OnboardingWizard",
    "PromptEditor",
    "ProviderPicker",
    "SearchSettings",
    "SettingsForm",
    "ThemeEditor",
    "launch",
    "stylesheet",
    "vision_notice",
]

_LAZY: dict[str, tuple[str, str]] = {
    "ProviderPicker": ("coachhud.ui.provider_picker", "ProviderPicker"),
    "SearchSettings": ("coachhud.ui.search_settings", "SearchSettings"),
    "MemorySettings": ("coachhud.ui.memory_settings", "MemorySettings"),
    "MemoryBrowser": ("coachhud.ui.memory_settings", "MemoryBrowser"),
    "MCPSettings": ("coachhud.ui.mcp_settings", "MCPSettings"),
    "SettingsForm": ("coachhud.ui.form", "SettingsForm"),
    "ChannelList": ("coachhud.ui.form", "ChannelList"),
    "ThemeEditor": ("coachhud.ui.theme_editor", "ThemeEditor"),
    "PromptEditor": ("coachhud.ui.prompt_editor", "PromptEditor"),
    "OnboardingWizard": ("coachhud.ui.onboarding", "OnboardingWizard"),
    "MainWindow": ("coachhud.ui.main_window", "MainWindow"),
    "TAB_KEYS": ("coachhud.ui.main_window", "TAB_KEYS"),
    "LaunchResult": ("coachhud.ui.app", "LaunchResult"),
    "launch": ("coachhud.ui.app", "launch"),
    "stylesheet": ("coachhud.ui.styling", "stylesheet"),
}


def __getattr__(name: str):
    """Import a Qt-backed screen on first use, so importing this package needs no Qt."""
    target = _LAZY.get(name)
    if target is None:
        raise AttributeError(name)
    from importlib import import_module

    module = import_module(target[0])
    return getattr(module, target[1])
