"""The vision rule and the provider labels are catalog logic and test without Qt."""

from __future__ import annotations

from coachhud.catalog import get_spec, specs
from coachhud.i18n import load_catalog
from coachhud.ui import vision_blocked
from coachhud.ui.provider_info import auth_label, connection_label, family_label


def test_vision_blocked_only_for_entries_that_cannot_see() -> None:
    assert vision_blocked(get_spec("deepseek"))
    assert vision_blocked(get_spec("perplexity"))
    assert not vision_blocked(get_spec("openai"))


def test_every_family_and_auth_in_the_catalog_has_a_translated_label() -> None:
    """A new provider file cannot ship a badge with a raw id in it.

    The labels used to be three dicts in ``provider_info``: English words in a German
    window, and a new family silently read ``openai compatible``. They are catalogue keys
    now, so the check is the catalogue itself.
    """
    strings = load_catalog("en")
    missing: list[str] = []
    for spec in specs():
        for key in (f"provider.family.{spec.family}", f"provider.auth.{spec.auth}"):
            if key not in strings:
                missing.append(key)
    assert missing == []
    assert "provider.connection" in strings


def test_an_unknown_family_or_auth_still_reads_as_words() -> None:
    assert family_label("some_new_family") == "some new family"
    assert auth_label("some_new_auth") == "some new auth"


def test_the_badge_reads_in_the_ui_language() -> None:
    from coachhud import i18n

    spec = get_spec("openai")
    try:
        assert connection_label(spec) == "Tier A · OpenAI-compatible API · API key"
        i18n.use("de-DE")
        badge = connection_label(spec)
        assert badge == "Stufe A · OpenAI-kompatible API · API-Schlüssel"
    finally:
        i18n.use("en")
