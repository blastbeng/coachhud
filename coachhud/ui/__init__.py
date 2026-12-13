"""Qt user interface.

The full tabbed window lands with the GUI milestone. The provider picker is the
first screen: it reads the catalog and lets the user choose a provider without
editing a file, and it is the one place that states "text-only" when the chosen
model cannot see images.
"""

from __future__ import annotations

from coachhud.ui.provider_picker import ProviderPicker, vision_notice

__all__ = ["ProviderPicker", "vision_notice"]
