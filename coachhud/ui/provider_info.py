"""Catalog-derived, Qt-free helpers shared by the UI.

Keeping these out of the dialog module means the vision rule can be tested on a
machine without the Qt runtime libraries (the Linux CI runner), while the dialog
itself is exercised where Qt can load. The rule is one predicate and one catalog
key: the sentence itself lives in the translations, never in this file.
"""

from __future__ import annotations

from coachhud import i18n
from coachhud.catalog import ProviderSpec


def family_label(family: str) -> str:
    """Return the human name of a provider family, or the raw id if unknown.

    The words come from the catalogue — a German window reads "OpenAI-kompatible API" —
    and an entry the catalogue does not know yet falls back to its id, so a new family in a
    provider file is a readable line instead of a crash or a raw key.
    """
    key = f"provider.family.{family}"
    found = i18n.tr(key)
    return found if found != key else family.replace("_", " ")


def auth_label(auth: str) -> str:
    """Return the human name of an authentication method, translated."""
    key = f"provider.auth.{auth}"
    found = i18n.tr(key)
    return found if found != key else auth.replace("_", " ")


def connection_label(spec: ProviderSpec) -> str:
    """Return the one-line summary shown under the provider name."""
    return i18n.tr(
        "provider.connection",
        tier=spec.tier,
        family=family_label(spec.family),
        auth=auth_label(spec.auth),
    )


#: The catalog keys that state why a text-only entry cannot be activated.
VISION_BLOCKED_KEY = "picker.text_only"


def vision_blocked(spec: ProviderSpec) -> bool:
    """Return True when this entry cannot be activated, because it cannot see.

    Vision is required, not preferred: the entry stays in the catalog with its reason so
    a user who looks for it finds the answer, but selection never makes it the coach.
    """
    return spec.vision == "no"


__all__ = [
    "VISION_BLOCKED_KEY",
    "auth_label",
    "connection_label",
    "family_label",
    "vision_blocked",
]
