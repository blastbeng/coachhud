"""The spoken form: what the voice reads, and the rule that a new answer replaces it.

A voice that reads markdown, URLs and a ten-sentence monologue is not a feature: these
tests pin the render (flat, expanded, capped, optionally spelt) and the queue policy of
``TtsChannel`` — at most one utterance pending, the previous one cancelled.
"""

from __future__ import annotations

import threading
import time

from coachhud.config import Config
from coachhud.delivery.base import SENT, Answer
from coachhud.delivery.router import TtsChannel
from coachhud.delivery.spoken import (
    expand_abbreviations,
    first_sentences,
    flatten,
    spell_digits,
    split_locale,
    spoken_form,
)


class RecordingSpeaker:
    """A voice that remembers what it was asked to say, and can be held open."""

    name = "fake"

    def __init__(self) -> None:
        self.spoken: list[str] = []
        self.stops = 0
        self.gate = threading.Event()
        self.gate.set()

    def describe(self) -> str:
        return "fake voice"

    def speak(self, text: str) -> None:
        self.spoken.append(text)
        self.gate.wait(2.0)

    def stop(self) -> None:
        self.stops += 1


def _config(**values: object) -> Config:
    config = Config.defaults()
    config.set("delivery.tts_enabled", True)
    config.set("app.answer_language", "en")
    config.set("app.language", "en")
    for key, value in values.items():
        config.set(key.replace("__", "."), value)
    return config


def test_markdown_urls_emoji_and_code_never_reach_the_voice() -> None:
    text = (
        "## Next move\n\n"
        "- **Rotate left** now\n"
        "2. then use `E`\n\n"
        "```python\nprint('never spoken')\n```\n\n"
        "Reference: https://example.com/build and ![map](https://example.com/m.png)\n"
        "Emoji 🔥🚀 are noise.\n"
    )
    spoken = spoken_form(text, locale="en")

    assert "**" not in spoken
    assert "https://" not in spoken
    assert "print(" not in spoken
    assert "🔥" not in spoken and "🚀" not in spoken
    assert "#" not in spoken
    assert spoken.startswith("Next move Rotate left now")


def test_a_markdown_link_keeps_its_label_and_loses_its_url() -> None:
    spoken = spoken_form("See [the build guide](https://example.com/guide) first.", locale="en")

    assert "build guide" in spoken
    assert "http" not in spoken


def test_the_truncation_notice_is_not_read_aloud() -> None:
    spoken = spoken_form("Rotate left. … (truncated)", locale="en")

    assert spoken == "Rotate left."
    assert "truncated" not in spoken


def test_the_answer_is_cut_to_its_first_sentences() -> None:
    text = "First sense. Second sense. Third sense. Fourth sense."

    assert spoken_form(text, locale="en") == "First sense. Second sense."
    assert spoken_form(text, locale="en", sentences=1) == "First sense."
    # A cap larger than the text keeps everything, and 0 means "no cap".
    assert spoken_form(text, locale="en", sentences=6) == text
    assert spoken_form(text, locale="en", sentences=0) == text


def test_a_decimal_and_an_honorific_do_not_end_a_sentence() -> None:
    text = "Deal 3.5 damage now. Dr. Smith agrees. Third one."

    assert first_sentences(text, 2) == "Deal 3.5 damage now. Dr. Smith agrees."


def test_a_cjk_answer_is_cut_on_its_own_punctuation() -> None:
    text = "まず左へ。次に右へ。三つ目。"

    assert first_sentences(text, 2) == "まず左へ。次に右へ。"


def test_abbreviations_are_expanded_per_language() -> None:
    assert "for example" in expand_abbreviations("Use fire, e.g. the torch.", "en")
    assert "per esempio" in expand_abbreviations("Usa il fuoco, es. la torcia.", "it")
    assert "например" in expand_abbreviations("напр. огонь", "ru")
    assert "circa" in expand_abbreviations("ca. 3 Sekunden", "de")
    # A language with no table is spoken as written, never guessed.
    assert expand_abbreviations("e.g. this", "ja") == "e.g. this"


def test_digits_are_spelt_only_where_the_language_has_a_table() -> None:
    assert spell_digits("HP 450", "en") == "HP four five zero"
    assert spell_digits("HP 450", "it") == "HP quattro cinque zero"
    assert spell_digits("HP 450", "ja") == "HP 450"
    assert spoken_form("Use item 12.", locale="en", spell_numbers=True) == "Use item one two."


def test_split_locale_normalises_and_widens() -> None:
    assert split_locale("ru_RU") == ("ru-RU", "ru")
    assert split_locale("") == ("", "")


def test_an_empty_render_says_nothing() -> None:
    assert spoken_form("", locale="en") == ""
    assert spoken_form("```\nonly code\n```", locale="en") == ""


def test_flatten_keeps_the_words_and_drops_the_syntax() -> None:
    flat = flatten("_italic_ and **bold** and a [link](https://x.test)\n| a | b |")

    assert "italic" in flat and "bold" in flat and "link" in flat
    assert "*" not in flat and "_" not in flat and "|" not in flat


def test_the_channel_speaks_the_spoken_form_not_the_panel_text() -> None:
    config = _config()
    speaker = RecordingSpeaker()
    channel = TtsChannel(config, speaker=speaker)
    text = "## Rotate\n**Rotate left** now.\nhttps://example.com/x\nSecond sentence.\nThird."

    result = channel.deliver(text, Answer(text=text), config)
    assert result.status == SENT
    assert channel.wait_idle(2.0) is True
    channel.close()

    assert speaker.spoken == ["Rotate Rotate left now. Second sentence."]


def test_the_channel_honours_the_configured_sentence_cap_and_spelling() -> None:
    config = _config(delivery__tts_sentences=1, delivery__tts_spell_numbers=True)
    speaker = RecordingSpeaker()
    channel = TtsChannel(config, speaker=speaker)
    text = "Cast 12 now. Then run."

    channel.deliver(text, Answer(text=text), config)
    assert channel.wait_idle(2.0) is True
    channel.close()

    assert speaker.spoken == ["Cast one two now."]


def test_a_new_answer_replaces_the_one_being_spoken() -> None:
    config = _config()
    speaker = RecordingSpeaker()
    speaker.gate.clear()  # the first utterance never finishes on its own
    channel = TtsChannel(config, speaker=speaker)

    channel.deliver("First advice.", Answer(text="First advice."), config)
    deadline = time.monotonic() + 2.0
    while not speaker.spoken and time.monotonic() < deadline:
        time.sleep(0.01)
    assert speaker.spoken == ["First advice."]

    channel.deliver("Second advice.", Answer(text="Second advice."), config)
    # The utterance in flight was cancelled and only the newest one is pending.
    assert speaker.stops >= 1
    assert channel._queue.qsize() == 1

    speaker.gate.set()
    assert channel.wait_idle(2.0) is True
    channel.close()

    assert speaker.spoken == ["First advice.", "Second advice."]


def test_mute_stops_the_voice_and_drops_what_is_queued() -> None:
    config = _config()
    speaker = RecordingSpeaker()
    speaker.gate.clear()
    channel = TtsChannel(config, speaker=speaker)

    channel.deliver("First advice.", Answer(text="First advice."), config)
    channel.mute()
    speaker.gate.set()

    assert channel.muted is True
    assert speaker.stops >= 1
    assert channel._queue.qsize() == 0
    channel.close()


def test_a_muted_channel_reports_it_instead_of_speaking() -> None:
    config = _config()
    speaker = RecordingSpeaker()
    channel = TtsChannel(config, speaker=speaker)
    channel.mute()

    result = channel.deliver("Anything.", Answer(text="Anything."), config)
    channel.close()

    assert result.status != SENT
    assert "muted" in result.detail
    assert speaker.spoken == []
