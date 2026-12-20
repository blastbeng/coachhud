"""The voice screen, driven through its real widgets.

The panel is tested the way a user meets it: a line edit per shipped locale, typed into with
synthesized key events, and the live line under the table is read back — the widget's answer
to "what will actually be spoken" is the observable effect, not an internal call.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.config import Config
from coachhud.delivery.base import SENT, ChannelResult
from coachhud.i18n import available_languages
from coachhud.i18n import translator as make_translator
from coachhud.ui.voice_settings import SAMPLE_KEY, VoiceSettings


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


def _config(**delivery: object) -> Config:
    config = Config.defaults()
    config.data["delivery"].update(delivery)
    config.require_valid()
    return config


def test_every_shipped_locale_has_a_row_and_so_does_its_base_language(app) -> None:
    panel = VoiceSettings(_config())

    shipped = set(available_languages())
    bases = {code.split("-")[0] for code in shipped}
    assert set(panel.fields) == {*shipped, *bases}


def test_typing_a_voice_writes_the_map_and_moves_the_preview(app) -> None:
    config = _config()
    config.set("app.answer_language", "ru-RU")
    panel = VoiceSettings(config)
    field = panel.fields["ru-RU"]

    QTest.mouseClick(field, Qt.MouseButton.LeftButton)
    QTest.keyClicks(field, "Milena")

    assert "Milena" in panel.preview.text()
    assert panel.voices() == {"ru-RU": "Milena"}
    config.set("delivery.tts_voice", "")
    panel.apply_to_config(config)
    assert config.get("delivery.tts_voices") == {"ru-RU": "Milena"}


def test_the_preview_follows_the_fallback_chain(app) -> None:
    config = _config(tts_voice="")
    config.set("app.answer_language", "ru-RU")
    panel = VoiceSettings(config)

    # Nothing typed and no default: the panel says nothing will be spoken, and why.
    assert "no voice for ru-RU" in panel.preview.text()

    QTest.keyClicks(panel.fields["ru-RU"], "Milena")
    assert "Milena for ru-RU (from delivery.tts_voices.ru-RU)" in panel.preview.text()

    # Clearing the row drops the answer back to the empty chain, not to a stale voice.
    QTest.mouseClick(panel.fields["ru-RU"], Qt.MouseButton.LeftButton)
    QTest.keyClick(panel.fields["ru-RU"], Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(panel.fields["ru-RU"], Qt.Key.Key_Delete)

    assert panel.fields["ru-RU"].text() == ""
    assert "no voice for ru-RU" in panel.preview.text()


def test_a_base_language_row_is_used_for_a_regional_answer(app) -> None:
    config = _config(tts_voice="")
    config.set("app.answer_language", "ru-RU")
    panel = VoiceSettings(config)

    QTest.keyClicks(panel.fields["ru"], "Irina")

    assert "Irina" in panel.preview.text()
    assert "base language" in panel.preview.text()


def test_an_unknown_locale_in_the_config_is_not_lost_on_save(app) -> None:
    """A row the user added by hand stays visible, and saving keeps it."""
    config = _config(tts_voices={"nb-NO": "Nora"})
    panel = VoiceSettings(config)

    assert panel.fields["nb-NO"].text() == "Nora"
    panel.apply_to_config(config)
    assert config.get("delivery.tts_voices") == {"nb-NO": "Nora"}


def test_the_panel_shows_the_stored_values(app) -> None:
    config = _config(tts_voices={"it": "Alice", "de-DE": "Katja"})
    panel = VoiceSettings(config)

    assert panel.fields["it"].text() == "Alice"
    assert panel.voices() == {"it": "Alice", "de-DE": "Katja"}


def test_the_audition_button_reads_the_sample_through_the_given_channel(app) -> None:
    """The Voice tab can be heard before a session: one click, one sample sentence."""
    spoken: list[str] = []

    def speaker(text: str):
        spoken.append(text)
        return ChannelResult("tts", SENT, "the fake voice")

    panel = VoiceSettings(_config(), speaker=speaker)
    QTest.mouseClick(panel.audition_button, Qt.MouseButton.LeftButton)

    assert spoken == [panel.sample_text()]
    assert panel.audition_button.focusPolicy() == Qt.FocusPolicy.StrongFocus
    assert panel.audition_status.text() == panel.translator.text("voice.audition_sent")


def test_the_sample_is_in_the_language_the_voice_reads(app) -> None:
    """The row is chosen for the answer language, so the sample is written in it too."""
    config = _config()
    config.set("app.answer_language", "ru-RU")
    russian = VoiceSettings(config).sample_text()
    english = VoiceSettings(_config()).sample_text()

    assert russian and russian != english
    assert russian == make_translator("ru-RU").text(SAMPLE_KEY)


def test_the_preview_and_sample_follow_the_profile_answer_language(app) -> None:
    config = _config(tts_voice="", tts_voices={"ru": "Irina", "en": "Guy"})
    config.set("app.answer_language", "en")
    config.set("profiles.arpg.answer_language", "ru-RU")
    config.activate_profile("arpg")
    panel = VoiceSettings(config)

    assert "Irina for ru-RU" in panel.preview.text()
    assert panel.sample_text() == make_translator("ru-RU").text(SAMPLE_KEY)

    # Switching back to the fallback profile and refreshing the preview follows the switch
    # without touching the rows the player is looking at.
    config.activate_profile("default")
    panel.refresh()
    assert "Guy for en" in panel.preview.text()


def test_the_preview_names_the_active_profile_voice_override(app) -> None:
    """The profile voice wins over the shared map, and the preview says where it came from."""
    config = _config(tts_voice="alloy", tts_voices={"it": "Alice", "en": "Guy"})
    config.set("profiles.arpg.tts.voice", "nova")
    config.activate_profile("arpg")
    panel = VoiceSettings(config)

    assert "nova for en" in panel.preview.text()
    assert "profiles.arpg.tts.voice" in panel.preview.text()

    # Leaving the profile returns the preview to the shared map.
    config.activate_profile("default")
    panel.refresh()
    assert "Guy for en" in panel.preview.text()


def test_a_channel_that_refuses_says_why_instead_of_pretending(app) -> None:
    """TTS off or a muted channel is a visible reason, never a button that does nothing."""

    def speaker(text: str):
        return ChannelResult("tts", "skipped", "delivery.tts_enabled is off")

    panel = VoiceSettings(_config(), speaker=speaker)
    QTest.mouseClick(panel.audition_button, Qt.MouseButton.LeftButton)

    assert "delivery.tts_enabled is off" in panel.audition_status.text()
