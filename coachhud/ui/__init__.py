"""Qt user interface.

The full tabbed window lands with the GUI milestone. The provider picker is the
first screen: it reads the catalog and lets the user choose a provider without
editing a file, and it is the one place that states "text-only" when the chosen
model cannot see images.

``vision_notice`` lives in :mod:`coachhud.ui.provider_info` and needs no Qt, so
the text-only rule is testable even where the Qt runtime libraries are absent.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from coachhud.ui.provider_info import TIER_LABELS, vision_notice

if TYPE_CHECKING:  # pragma: no cover - typing only
    from coachhud.ui.mcp_settings import MCPSettings as MCPSettings
    from coachhud.ui.memory_settings import MemoryBrowser as MemoryBrowser
    from coachhud.ui.memory_settings import MemorySettings as MemorySettings
    from coachhud.ui.provider_picker import ProviderPicker as ProviderPicker
    from coachhud.ui.search_settings import SearchSettings as SearchSettings

__all__ = [
    "TIER_LABELS",
    "MCPSettings",
    "MemoryBrowser",
    "MemorySettings",
    "ProviderPicker",
    "SearchSettings",
    "vision_notice",
]


def __getattr__(name: str):
    """Import the dialog lazily so importing ``vision_notice`` does not need Qt."""
    if name == "ProviderPicker":
        from coachhud.ui.provider_picker import ProviderPicker

        return ProviderPicker
    if name == "SearchSettings":
        from coachhud.ui.search_settings import SearchSettings

        return SearchSettings
    if name == "MemorySettings":
        from coachhud.ui.memory_settings import MemorySettings

        return MemorySettings
    if name == "MemoryBrowser":
        from coachhud.ui.memory_settings import MemoryBrowser

        return MemoryBrowser
    if name == "MCPSettings":
        from coachhud.ui.mcp_settings import MCPSettings

        return MCPSettings
    raise AttributeError(name)
