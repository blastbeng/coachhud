"""Catalog-derived, Qt-free helpers shared by the UI.

Keeping these out of the dialog module means the vision rule can be tested on a
machine without the Qt runtime libraries (the Linux CI runner), while the dialog
itself is exercised where Qt can load. The rule is one predicate and one catalog
key: the sentence itself lives in the translations, never in this file.
"""

from __future__ import annotations

from coachhud.catalog import ProviderSpec

TIER_LABELS = {
    "A": "A — official APIs",
    "B": "B — gateways and self-hosted",
    "C": "C — best-effort, off by default",
}

FAMILY_LABELS = {
    "openai_compatible": "OpenAI-compatible API",
    "anthropic": "Anthropic API",
    "gemini": "Google Gemini API",
    "bedrock": "AWS Bedrock",
}

AUTH_LABELS = {
    "none": "no key",
    "managed_loopback": "no key — CoachHUD runs the server",
    "api_key": "API key",
    "azure_api_key": "Azure key + API version",
    "aws_sigv4": "AWS signature + region",
    "gcp_service_account": "Google service account",
    "oauth_documented": "documented OAuth login",
}


def family_label(family: str) -> str:
    """Return the human name of a provider family, or the raw id if unknown."""
    return FAMILY_LABELS.get(family, family.replace("_", " "))


def auth_label(auth: str) -> str:
    """Return the human name of an authentication method."""
    return AUTH_LABELS.get(auth, auth.replace("_", " "))


def connection_label(spec: ProviderSpec) -> str:
    """Return the one-line summary shown under the provider name."""
    return f"Tier {spec.tier} · {family_label(spec.family)} · {auth_label(spec.auth)}"


#: The catalog keys that state why a text-only entry cannot be activated.
VISION_BLOCKED_KEY = "picker.text_only"


def vision_blocked(spec: ProviderSpec) -> bool:
    """Return True when this entry cannot be activated, because it cannot see.

    Vision is required, not preferred: the entry stays in the catalog with its reason so
    a user who looks for it finds the answer, but selection never makes it the coach.
    """
    return spec.vision == "no"


__all__ = [
    "AUTH_LABELS",
    "FAMILY_LABELS",
    "TIER_LABELS",
    "VISION_BLOCKED_KEY",
    "auth_label",
    "connection_label",
    "family_label",
    "vision_blocked",
]
