"""The voice controls in the daily window, driven through their real widgets.

The spoken answer is the low-vision path, so it needs a visible state and a control, not
only a setting. These tests click the real button and read the real pill: the speaker is a
boundary fake that keeps talking until it is stopped, exactly like a long answer, so the
assertions are on what the user sees and on what the fake was asked to do.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.config import load
from coachhud.delivery import Answer, DeliveryRouter
from coachhud.delivery.router import TtsChannel
from coachhud.ui.main_window import MainWindow

ANSWER = "Hold the corridor, then take the left arch."


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


class EndlessSpeaker:
    """A voice that keeps speaking until someone stops it."""

    name = "fake"

    def __init__(self) -> None:
        self.spoken: list[str] = []
        self.stops = 0
        self._speaking = False

    def describe(self) -> str:
        return "fake voice"

    def speak(self, text: str) -> None:
        self.spoken.append(text)
        self._speaking = True

    def stop(self) -> None:
        self.stops += 1
        self._speaking = False

    def busy(self) -> bool:
        return self._speaking


class Outcome:
    """The part of :class:`coachhud.pipeline.AskOutcome` the window reads."""

    def __init__(self, text: str = ANSWER) -> None:
        self.text = text
        self.notes: tuple[str, ...] = ()

    def describe(self) -> str:
        return "fake/answer in 12 ms, 7 tokens"


def make_window(tmp_path, speaker: EndlessSpeaker) -> tuple[MainWindow, TtsChannel]:
    """Build the window with a real router whose voice is the fake speaker."""
    config = load(tmp_path / "config.toml")
    config.set("delivery.tts_enabled", True)
    config.set("delivery.channels", ["panel", "tts"])
    config.require_valid()
    channel = TtsChannel(config, speaker=speaker)
    router = DeliveryRouter(config, channels={"tts": channel}, attached=lambda: True)

    def asker(question: str, **toggles: bool) -> Outcome:
        # What the pipeline does with a finished answer: deliver it, then report it.
        router.deliver(Answer(text=ANSWER, question=question))
        return Outcome()

    window = MainWindow(
        config,
        asker=asker,
        window_state=lambda: None,
        delivery=router,
        path=tmp_path / "config.toml",
        trigger_threaded=False,
    )
    return window, channel


def ask(window: MainWindow) -> None:
    """Press Ask now like a player does, and wait for the answer."""
    window.question.setText("Where do I go?")
    QTest.mouseClick(window.ask_button, Qt.MouseButton.LeftButton)
    thread = window._thread
    assert thread is not None
    thread.wait(5000)
    QApplication.processEvents()


def test_the_stop_button_is_dead_until_the_voice_speaks(app, tmp_path) -> None:
    speaker = EndlessSpeaker()
    window, _ = make_window(tmp_path, speaker)

    assert not window.stop_speaking_button.isEnabled()
    assert window.speech_state.isHidden()

    ask(window)

    assert speaker.spoken and "corridor" in speaker.spoken[0]
    assert window.stop_speaking_button.isEnabled()
    # ``isHidden`` and not ``isVisible``: the window itself is never shown offscreen.
    assert not window.speech_state.isHidden()


def test_clicking_stop_silences_the_voice_and_the_indicator(app, tmp_path) -> None:
    speaker = EndlessSpeaker()
    window, channel = make_window(tmp_path, speaker)
    ask(window)

    before = speaker.stops
    QTest.mouseClick(window.stop_speaking_button, Qt.MouseButton.LeftButton)

    assert speaker.stops == before + 1
    assert not channel.speaking
    assert not window.stop_speaking_button.isEnabled()
    assert window.speech_state.isHidden()
    assert window.status.text()


def test_the_keyboard_can_stop_the_voice(app, tmp_path) -> None:
    speaker = EndlessSpeaker()
    window, _ = make_window(tmp_path, speaker)
    ask(window)
    assert window.stop_speaking_button.isEnabled()

    before = speaker.stops
    window.stop_speaking_button.setFocus()
    QTest.keyClick(window.stop_speaking_button, Qt.Key.Key_Space)

    assert speaker.stops == before + 1


def test_the_indicator_follows_the_voice_when_it_ends_on_its_own(app, tmp_path) -> None:
    speaker = EndlessSpeaker()
    window, _ = make_window(tmp_path, speaker)
    ask(window)
    assert window.stop_speaking_button.isEnabled()

    speaker.stop()  # the answer finished playing, without the user asking
    assert window.refresh_speech() is False
    assert not window.stop_speaking_button.isEnabled()
    assert window.speech_state.isHidden()


def test_a_muted_voice_never_lights_the_indicator(app, tmp_path) -> None:
    speaker = EndlessSpeaker()
    window, channel = make_window(tmp_path, speaker)
    channel.mute()

    assert channel.speaking is False
    assert window.refresh_speech() is False


def test_the_window_stops_speaking_through_the_channel(app, tmp_path) -> None:
    speaker = EndlessSpeaker()
    window, channel = make_window(tmp_path, speaker)
    ask(window)

    window.stop_speaking()

    assert speaker.stops >= 1
    assert channel.speaking is False


def test_unchecking_the_voice_switch_silences_now_and_persists(app, tmp_path) -> None:
    speaker = EndlessSpeaker()
    window, channel = make_window(tmp_path, speaker)
    ask(window)
    assert speaker.spoken and speaker.busy()
    stops_before = speaker.stops

    window.open_settings("voice")
    QApplication.processEvents()
    switch = window.voice_form.widgets["tts_enabled"]
    assert switch.isChecked()
    QTest.mouseClick(switch, Qt.MouseButton.LeftButton, pos=QPoint(8, switch.height() // 2))
    assert switch.isChecked() is False
    window.settings_dialog.save_button.click()
    QApplication.processEvents()

    assert speaker.stops > stops_before
    assert channel.speaking is False
    assert window.stop_speaking_button.isEnabled() is False
    assert window.speech_state.isHidden()
    assert load(tmp_path / "config.toml").get("delivery.tts_enabled") is False
    # The mute survives a restart: a fresh channel on the stored config does not speak.
    again = EndlessSpeaker()
    fresh_config = load(tmp_path / "config.toml")
    fresh = TtsChannel(fresh_config, speaker=again)
    try:
        result = fresh.deliver(ANSWER, Answer(text=ANSWER), fresh_config)
        assert result.status == "skipped"
        assert again.spoken == []
    finally:
        fresh.close()
