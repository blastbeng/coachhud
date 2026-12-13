"""Catalog-derived, Qt-free helpers shared by the UI.

Keeping these out of the dialog module means the text-only logic can be tested
on a machine without the Qt runtime libraries (the Linux CI runner), while the
dialog itself is exercised where Qt can load.
"""

from __future__ import annotations

from coachhud.catalog import ProviderSpec

TIER_LABELS = {
    "A": "A — official APIs",
    "B": "B — gateways and self-hosted",
    "C": "C — best-effort, off by default",
}


def vision_notice(spec: ProviderSpec) -> str:
    """Return the text-only warning for a provider, or an empty string."""
    if spec.vision != "no":
        return ""
    return (
        "Text-only model: images cannot be sent. CoachHUD will drop the captured frame "
        "and answer from the question, memory and search results only."
    )


__all__ = ["TIER_LABELS", "vision_notice"]
