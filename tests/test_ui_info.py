"""The vision rule is catalog logic and must test without the Qt runtime."""

from __future__ import annotations

from coachhud.catalog import get_spec
from coachhud.ui import TIER_LABELS, vision_blocked


def test_vision_blocked_only_for_entries_that_cannot_see() -> None:
    assert vision_blocked(get_spec("deepseek"))
    assert vision_blocked(get_spec("perplexity"))
    assert not vision_blocked(get_spec("openai"))


def test_every_tier_has_a_label() -> None:
    assert set(TIER_LABELS) == {"A", "B", "C"}
