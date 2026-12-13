"""The text-only rule is catalog logic and must test without the Qt runtime."""

from __future__ import annotations

from coachhud.catalog import get_spec
from coachhud.ui import TIER_LABELS, vision_notice


def test_vision_notice_only_for_text_only_models() -> None:
    assert vision_notice(get_spec("deepseek"))
    assert vision_notice(get_spec("perplexity"))
    assert not vision_notice(get_spec("openai"))


def test_every_tier_has_a_label() -> None:
    assert set(TIER_LABELS) == {"A", "B", "C"}
