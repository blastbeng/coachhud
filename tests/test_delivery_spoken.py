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
    spoken_sentences,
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
    # Every shipped interface language has a table, Tier 2 and Tier 3 included.
    assert "na przykład" in expand_abbreviations("użyj np. pochodni", "pl")
    assert "örneğin" in expand_abbreviations("örn. meşale kullan", "tr")
    assert "たとえば" in expand_abbreviations("e.g. 松明を使う", "ja")
    assert "예를 들어" in expand_abbreviations("e.g. 횃불을 써", "ko")
    assert "例如" in expand_abbreviations("e.g. 用火把", "zh")
    assert "เช่น" in expand_abbreviations("e.g. ใช้คบไฟ", "th")
    # A language outside the shipped set is spoken as written, never guessed.
    assert expand_abbreviations("e.g. this", "nl") == "e.g. this"


def test_digits_are_spelt_only_where_the_language_has_a_table() -> None:
    assert spell_digits("HP 450", "en") == "HP four five zero"
    assert spell_digits("HP 450", "it") == "HP quattro cinque zero"
    assert spell_digits("HP 450", "pl") == "HP cztery pięć zero"
    assert spell_digits("HP 450", "tr") == "HP dört beş sıfır"  # noqa: RUF001 - Turkish dotless i
    assert spell_digits("HP 450", "ja") == "HP よん ご ゼロ"
    assert spell_digits("HP 450", "ko") == "HP 사 오 영"
    assert spell_digits("HP 450", "zh") == "HP 四 五 零"
    assert spell_digits("HP 450", "th") == "HP สี่ ห้า ศูนย์"
    # A language outside the shipped set keeps its digits.
    assert spell_digits("HP 450", "nl") == "HP 450"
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

    # The voice receives the spoken form, one sentence at a time: the first one starts
    # instead of waiting for the last, and the text is exactly the capped spoken form.
    assert speaker.spoken == ["Rotate Rotate left now.", "Second sentence."]
    assert " ".join(speaker.spoken) == spoken_form(text, locale="en", sentences=2)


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


class StepSpeaker:
    """A voice that speaks one sentence per call and can hold the first one."""

    name = "step"

    def __init__(self) -> None:
        self.sentences: list[str] = []
        self.first = threading.Event()
        self.release_first = threading.Event()

    def describe(self) -> str:
        return "step speaker"

    def speak(self, text: str) -> None:
        self.sentences.append(text)
        if len(self.sentences) == 1:
            self.first.set()
            self.release_first.wait(5.0)

    def stop(self) -> None:
        """Nothing to stop: the test releases the first sentence by hand."""


def test_the_voice_starts_with_the_first_sentence_instead_of_the_whole_answer() -> None:
    """The latency clause: a long answer must start talking immediately, not at the end."""
    config = _config()
    speaker = StepSpeaker()
    channel = TtsChannel(config, speaker=speaker)
    text = "Turn left at the arch. Then hold the pack."

    channel.deliver(text, Answer(text=text), config)

    assert speaker.first.wait(2.0) is True
    # The voice is already speaking the first sentence while the second is still pending.
    assert speaker.sentences == ["Turn left at the arch."]
    assert channel.speaking is True

    speaker.release_first.set()
    assert channel.wait_idle(2.0) is True
    channel.close()

    assert speaker.sentences == ["Turn left at the arch.", "Then hold the pack."]


def test_a_new_answer_abandons_the_rest_of_the_old_one_between_sentences() -> None:
    config = _config()
    speaker = StepSpeaker()
    channel = TtsChannel(config, speaker=speaker)

    channel.deliver("Old advice. The rest of the old answer.", Answer(text="x"), config)
    assert speaker.first.wait(2.0) is True
    channel.deliver("New advice.", Answer(text="x"), config)
    speaker.release_first.set()
    assert channel.wait_idle(3.0) is True
    channel.close()

    assert "New advice." in speaker.sentences
    assert "The rest of the old answer." not in speaker.sentences


def test_the_spoken_sentences_are_the_spoken_form_one_sentence_at_a_time() -> None:
    text = "Rotate left now. Then hold the corner. Third sentence."
    pieces = spoken_sentences(text, locale="en", sentences=2)

    assert pieces == ("Rotate left now.", "Then hold the corner.")
    assert " ".join(pieces) == spoken_form(text, locale="en", sentences=2)
    assert spoken_sentences("", locale="en") == ()
    assert spoken_sentences("Use item 12.", locale="en", sentences=1, spell_numbers=True) == (
        "Use item one two.",
    )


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
