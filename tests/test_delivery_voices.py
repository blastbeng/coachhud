"""The voice map: which voice reads which language, and what happens when none is set.

The chain is the contract: the exact locale, then its base language, then the default
voice, and only then nothing — announced, never silent. Every step is asserted here, plus
the two things that follow from it: the system voice is asked for the language it will read,
and the openai backend sends the voice that was resolved instead of one global name.
"""

from __future__ import annotations

import json

import httpx
import pytest

from coachhud.config import Config, ConfigError
from coachhud.delivery.router import TtsChannel
from coachhud.delivery.tts import (
    OpenAISpeaker,
    SystemSpeaker,
    create_speaker,
    split_locale,
    voice_for_locale,
)


class FakeProcess:
    def poll(self) -> int | None:
        return None

    def terminate(self) -> None:
        """Nothing to stop in the fake."""


class Launcher:
    """Records what the speaker asked the operating system to run."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], str | None]] = []

    def __call__(self, command: list[str], text: str | None) -> FakeProcess:
        self.calls.append((command, text))
        return FakeProcess()


def _config(**overrides: object) -> Config:
    config = Config.defaults()
    config.set("provider.base_url", "https://gateway.example/v1")
    for path, value in overrides.items():
        config.set(path.replace("__", "."), value)
    return config


def test_the_exact_locale_wins_over_the_base_language() -> None:
    config = _config(delivery__tts_voices={"ru-RU": "Milena", "ru": "Irina"})

    choice = voice_for_locale(config, "ru-RU")

    assert choice.voice == "Milena"
    assert choice.source == "exact"
    assert "delivery.tts_voices.ru-RU" in choice.describe()


def test_the_base_language_is_the_second_step() -> None:
    config = _config(delivery__tts_voices={"ru": "Irina"})

    choice = voice_for_locale(config, "ru-RU")

    assert choice.voice == "Irina"
    assert choice.source == "language"
    assert "base language" in choice.describe()


def test_the_default_voice_is_the_last_step_that_speaks() -> None:
    config = _config(delivery__tts_voice="alloy")
    config.set("delivery.tts_voices", {})

    choice = voice_for_locale(config, "ja-JP")

    assert choice.voice == "alloy"
    assert choice.source == "default"
    assert choice.describe() == "alloy for ja-JP (from delivery.tts_voice)"


def test_with_no_voice_at_all_the_chain_says_why() -> None:
    config = _config(delivery__tts_voice="")
    config.set("delivery.tts_voices", {})

    choice = voice_for_locale(config, "ru-RU")

    assert choice.voice == ""
    assert not choice.speaks
    assert choice.source == "none"
    # The message names every key that would fix it: an empty voice is a setup gap.
    assert "delivery.tts_voices.ru-RU" in choice.describe()
    assert "delivery.tts_voice" in choice.describe()


def test_the_answer_language_drives_the_choice() -> None:
    """The voice follows what the model writes, not the language of the menus."""
    config = _config(app__language="en", app__answer_language="ru-RU")
    config.set("delivery.tts_voices", {"ru": "Irina", "en": "Guy"})

    assert voice_for_locale(config).voice == "Irina"


def test_the_interface_language_is_used_when_no_answer_language_is_set() -> None:
    config = _config(app__language="it", app__answer_language="")
    config.set("delivery.tts_voices", {"it": "Alice"})

    assert voice_for_locale(config).voice == "Alice"


def test_the_profile_answer_language_drives_the_voice() -> None:
    """Each game profile can speak a language of its own, over the shared answer language."""
    config = _config(app__answer_language="en", delivery__tts_voices={"it": "Alice", "en": "Guy"})
    config.set("profiles.arpg.answer_language", "it")
    config.activate_profile("arpg")

    assert voice_for_locale(config).voice == "Alice"

    config.activate_profile("default")
    assert voice_for_locale(config).voice == "Guy"


def test_the_channel_rebuilds_the_speaker_when_the_profile_answer_language_changes() -> None:
    config = _config(
        delivery__tts_backend="system",
        delivery__tts_voices={"it": "female1", "en": "male1"},
    )
    config.set("profiles.arpg.answer_language", "it")
    channel = TtsChannel(config)
    first = channel.speaker

    config.activate_profile("arpg")
    second = channel.speaker
    channel.close()

    assert isinstance(first, SystemSpeaker) and first.voice == "male1"
    assert isinstance(second, SystemSpeaker) and second.voice == "female1"


@pytest.mark.parametrize(
    ("code", "expected"),
    [("ru_RU", ("ru-RU", "ru")), ("pt-br", ("pt-br", "pt")), ("", ("", "")), ("it", ("it", "it"))],
)
def test_a_locale_is_normalised_before_it_is_looked_up(
    code: str, expected: tuple[str, str]
) -> None:
    assert split_locale(code) == expected


def test_the_linux_voice_is_asked_for_the_language_and_a_known_voice_type() -> None:
    launcher = Launcher()
    speaker = SystemSpeaker(
        locale="ru-RU",
        voice="female1",
        platform="linux",
        which=lambda name: "/usr/bin/spd-say",
        launch=launcher,
    )
    speaker.speak("Поверни налево")

    command, _ = launcher.calls[0]
    assert command[:5] == ["/usr/bin/spd-say", "-r", "0", "-l", "ru"]
    assert command[5:7] == ["-y", "female1"]
    assert command[-1] == "Поверни налево"
    assert "language ru" in speaker.describe()


def test_a_voice_id_that_is_not_a_spd_type_is_ignored_out_loud() -> None:
    """`alloy` is an openai name: it must not be passed to spd-say as a voice type."""
    launcher = Launcher()
    speaker = SystemSpeaker(
        locale="it",
        voice="alloy",
        platform="linux",
        which=lambda name: "/usr/bin/spd-say",
        launch=launcher,
    )
    speaker.speak("ciao")

    command, _ = launcher.calls[0]
    assert "-y" not in command
    assert "-l" in command
    assert "ignored" in speaker.describe()


def test_the_windows_voice_is_selected_by_name_and_language() -> None:
    launcher = Launcher()
    speaker = SystemSpeaker(
        locale="de-DE", voice="Microsoft Katja", platform="win32", launch=launcher
    )
    speaker.speak("Links drehen")

    command, stdin_text = launcher.calls[0]
    script = " ".join(command)
    assert "SelectVoice('Microsoft Katja')" in script
    assert "CultureInfo]::new('de-DE')" in script
    assert stdin_text == "Links drehen"


def test_an_openai_speaker_sends_the_voice_resolved_for_the_language() -> None:
    config = _config(delivery__tts_backend="openai", delivery__tts_voices={"ru-RU": "nova"})
    requests: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(200, content=b"RIFFfake")

    played: list[str] = []
    speaker = OpenAISpeaker(
        config,
        locale="ru-RU",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        player=lambda path: played.append(str(path)) or "fake",
    )
    speaker.speak("Поверни налево")

    assert requests[0]["voice"] == "nova"
    assert played
    assert "nova" in speaker.describe()


def test_create_speaker_carries_the_locale_into_the_system_voice() -> None:
    config = _config(delivery__tts_backend="system", delivery__tts_voices={"ru": "female2"})
    config.set("app.answer_language", "ru-RU")

    speaker = create_speaker(config)

    assert isinstance(speaker, SystemSpeaker)
    assert speaker.language == "ru"
    assert speaker.voice == "female2"


class RecordingSpeaker:
    name = "recording"

    def __init__(self, spoken: list[str]) -> None:
        self.spoken = spoken

    def describe(self) -> str:
        return "recording speaker"

    def speak(self, text: str) -> None:
        self.spoken.append(text)

    def stop(self) -> None:
        """Nothing to stop: the recording is instantaneous."""


def test_the_channel_says_which_voice_it_queued_on() -> None:
    config = _config(delivery__tts_enabled=True, delivery__tts_voices={"it": "Alice"})
    config.set("app.answer_language", "it")
    spoken: list[str] = []
    channel = TtsChannel(config, speaker=RecordingSpeaker(spoken))
    from coachhud.delivery import Answer

    result = channel.deliver("tieni la corsia", Answer(text="tieni la corsia"), config)
    channel.wait_idle()
    channel.close()

    assert result.status == "sent"
    assert "recording speaker" in result.detail
    assert spoken == ["tieni la corsia"]


def test_the_channel_rebuilds_the_speaker_when_the_answer_language_changes() -> None:
    config = _config(delivery__tts_backend="system", delivery__tts_voices={"ru": "female2"})
    config.set("app.answer_language", "ru-RU")
    channel = TtsChannel(config)
    first = channel.speaker
    config.set("app.answer_language", "it")
    config.set("delivery.tts_voices", {"it": "male1"})

    second = channel.speaker
    channel.close()

    assert isinstance(first, SystemSpeaker) and first.language == "ru"
    assert isinstance(second, SystemSpeaker) and second.language == "it"
    assert second.voice == "male1"


def test_a_locale_with_no_voice_skips_the_speech_and_keeps_the_line() -> None:
    """Disabled voice must not break the answer: the reason is a line, not an exception."""
    config = _config(delivery__tts_enabled=True, delivery__tts_voice="")
    config.set("delivery.tts_voices", {})
    config.set("app.answer_language", "ru-RU")
    channel = TtsChannel(config)
    from coachhud.delivery import Answer

    result = channel.deliver("текст", Answer(text="текст"), config)
    channel.close()

    assert result.status == "skipped"
    assert "no voice for ru-RU" in result.detail
    assert channel.notice == result.detail


def test_the_profile_voice_wins_over_the_shared_language_map() -> None:
    """Switching game profile switches the voice, without editing the global map."""
    config = _config(delivery__tts_voices={"it-IT": "Alice", "it": "Irene"})
    config.set("app.answer_language", "it-IT")
    config.set("profiles.arpg.tts.voice", "nova")
    config.activate_profile("arpg")

    choice = voice_for_locale(config)

    assert choice.voice == "nova"
    assert choice.source == "profile"
    assert "profiles.arpg.tts.voice" in choice.describe()
    config.activate_profile("default")
    assert voice_for_locale(config).voice == "Alice"


def test_the_profile_rate_is_used_by_the_openai_speaker() -> None:
    config = _config(delivery__tts_backend="openai", delivery__tts_rate=1.0)
    config.set("profiles.arpg.tts.rate", 1.6)
    config.activate_profile("arpg")
    requests: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(200, content=b"RIFFfake")

    speaker = OpenAISpeaker(
        config,
        locale="en",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        player=lambda path: "fake",
    )
    speaker.speak("Hold the lane")

    assert requests[0]["speed"] == 1.6
    assert config.get("delivery.tts_rate") == 1.0


def test_the_channel_rebuilds_the_speaker_when_the_profile_changes() -> None:
    config = _config(delivery__tts_backend="system", delivery__tts_voices={"en": "male1"})
    config.set("profiles.arpg.tts.voice", "female2")
    config.set("profiles.arpg.tts.rate", 1.4)
    channel = TtsChannel(config)
    first = channel.speaker
    config.activate_profile("arpg")

    second = channel.speaker
    channel.close()

    assert isinstance(first, SystemSpeaker) and first.voice == "male1"
    assert isinstance(second, SystemSpeaker) and second.voice == "female2"
    assert second.rate == 1.4


def test_editing_the_rate_or_voice_on_the_same_profile_reaches_the_next_utterance() -> None:
    """A *Voice* page edit must not wait for a restart or a profile switch."""
    config = _config(delivery__tts_backend="system", delivery__tts_voices={"en": "male1"})
    channel = TtsChannel(config)
    first = channel.speaker
    assert channel.speaker is first

    config.set("delivery.tts_rate", 1.6)
    second = channel.speaker
    config.set("profiles.default.tts.voice", "female2")
    third = channel.speaker
    config.set("delivery.tts_volume", 0.4)
    fourth = channel.speaker
    channel.close()

    assert isinstance(first, SystemSpeaker) and first.rate == 1.0
    assert isinstance(second, SystemSpeaker) and second.rate == 1.6
    assert isinstance(third, SystemSpeaker) and third.voice == "female2"
    assert isinstance(fourth, SystemSpeaker) and fourth.volume == 0.4


def test_the_map_is_a_table_of_strings_the_schema_accepts() -> None:
    config = _config()
    assert config.get("delivery.tts_voices") == {}

    config.set("delivery.tts_voices", {"ru-RU": "Milena"})
    config.require_valid()
    assert "[delivery.tts_voices]" in config.to_toml()
    assert 'ru-RU = "Milena"' in config.to_toml()


def test_a_pair_from_the_command_line_becomes_the_map() -> None:
    config = _config()
    config.set("delivery.tts_voices", "ru-RU=Irina,ru=Milena")

    assert config.get("delivery.tts_voices") == {"ru-RU": "Irina", "ru": "Milena"}


def test_a_malformed_pair_is_rejected_with_the_shape_it_wants() -> None:
    config = _config()
    with pytest.raises(ConfigError) as error:
        config.set("delivery.tts_voices", "ru-RU")

    assert "ru-RU=Irina" in str(error.value)


def test_a_map_that_is_not_text_is_rejected() -> None:
    config = _config()
    config.data["delivery"]["tts_voices"] = {"ru": 3}

    problems = config.validate()

    assert any("delivery.tts_voices" in problem for problem in problems)


def test_the_map_survives_a_dump_and_load(tmp_path) -> None:
    from coachhud.config import load

    config = _config(delivery__tts_voices={"ru-RU": "Milena", "it": "Alice"})
    path = config.save(tmp_path / "config.toml")
    reloaded = load(path)

    assert reloaded.get("delivery.tts_voices") == {"ru-RU": "Milena", "it": "Alice"}
    assert reloaded.to_toml() == config.to_toml()


class LongSpeaker(RecordingSpeaker):
    """A voice that keeps talking until someone stops it, like a long answer."""

    def __init__(self) -> None:
        super().__init__([])
        self.stops = 0
        self._speaking = False

    def speak(self, text: str) -> None:
        super().speak(text)
        self._speaking = True

    def stop(self) -> None:
        self.stops += 1
        self._speaking = False

    def busy(self) -> bool:
        return self._speaking


def test_the_channel_says_when_it_is_speaking_and_when_it_has_stopped() -> None:
    from coachhud.delivery import Answer

    config = _config(delivery__tts_enabled=True)
    speaker = LongSpeaker()
    channel = TtsChannel(config, speaker=speaker)
    assert channel.speaking is False

    channel.deliver("tieni la corsia", Answer(text="tieni la corsia"), config)
    channel.wait_idle()

    assert channel.speaking is True
    assert channel.stop_speaking() is True
    assert channel.speaking is False
    channel.close()


def test_stopping_one_answer_is_not_a_mute() -> None:
    from coachhud.delivery import Answer

    config = _config(delivery__tts_enabled=True)
    speaker = LongSpeaker()
    channel = TtsChannel(config, speaker=speaker)
    channel.deliver("prima", Answer(text="prima"), config)
    channel.wait_idle()
    channel.stop_speaking()

    result = channel.deliver("seconda", Answer(text="seconda"), config)
    channel.wait_idle()
    channel.close()

    assert result.status == "sent"
    assert speaker.spoken[-1] == "seconda"
    assert channel.muted is False


def test_a_muted_channel_reports_nothing_speaking() -> None:
    from coachhud.delivery import Answer

    config = _config(delivery__tts_enabled=True)
    speaker = LongSpeaker()
    channel = TtsChannel(config, speaker=speaker)
    channel.deliver("tieni la corsia", Answer(text="tieni la corsia"), config)
    channel.wait_idle()

    channel.mute()

    assert channel.speaking is False
    assert channel.muted is True
    channel.close()
