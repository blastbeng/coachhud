"""Voices: the system backend and an OpenAI-compatible speech endpoint, offline."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest

from coachhud.config import Config
from coachhud.delivery import DeliveryError
from coachhud.delivery.tts import (
    NullSpeaker,
    OpenAISpeaker,
    SystemSpeaker,
    create_speaker,
    play_audio_file,
)


class FakeProcess:
    def __init__(self) -> None:
        self.terminated = False

    def poll(self) -> int | None:
        return None

    def terminate(self) -> None:
        self.terminated = True


class Launcher:
    """Records what the speaker asked the operating system to run."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], str | None, FakeProcess]] = []

    def __call__(self, command: list[str], text: str | None) -> FakeProcess:
        process = FakeProcess()
        self.calls.append((command, text, process))
        return process


def test_the_windows_voice_uses_the_speech_synthesizer() -> None:
    launcher = Launcher()
    speaker = SystemSpeaker(rate=1.5, volume=0.5, platform="win32", launch=launcher)
    speaker.speak("Rotate left now")

    command, stdin_text, _ = launcher.calls[0]
    script = " ".join(command)
    # Windows PowerShell does not load System.Speech by default: the synthesized
    # command must load it before New-Object, or the voice fails with TypeNotFound.
    assert "Add-Type -AssemblyName System.Speech" in script
    assert script.index("Add-Type -AssemblyName System.Speech") < script.index("SpeechSynthesizer")
    assert "SpeechSynthesizer" in script
    assert ".Rate=5" in script
    assert ".Volume=50" in script
    assert stdin_text == "Rotate left now"
    assert "Windows" in speaker.describe()


def test_a_missing_linux_voice_is_reported_actionably() -> None:
    speaker = SystemSpeaker(platform="linux", which=lambda name: None)
    with pytest.raises(DeliveryError) as error:
        speaker.speak("hello")
    assert "spd-say" in str(error.value)


def test_the_linux_voice_uses_spd_say() -> None:
    launcher = Launcher()
    speaker = SystemSpeaker(
        rate=1.5, platform="linux", which=lambda name: "/usr/bin/spd-say", launch=launcher
    )
    speaker.speak("hello")

    command, stdin_text, _ = launcher.calls[0]
    assert command[0] == "/usr/bin/spd-say"
    assert command[1:3] == ["-r", "50"]
    # ``-w`` waits for the utterance, so the process stays alive to be stopped.
    assert command[-2:] == ["-w", "hello"]
    assert stdin_text is None


def test_linux_stop_cancels_the_speech_dispatcher_queue() -> None:
    launcher = Launcher()
    speaker = SystemSpeaker(
        platform="linux", which=lambda name: "/usr/bin/spd-say", launch=launcher
    )
    speaker.speak("one")
    speaker.stop()
    assert launcher.calls[0][2].terminated is True
    assert launcher.calls[1][0] == ["/usr/bin/spd-say", "-C"]
    assert launcher.calls[1][1] is None


def test_stopping_a_silent_linux_voice_sends_no_cancel() -> None:
    launcher = Launcher()
    speaker = SystemSpeaker(
        platform="linux", which=lambda name: "/usr/bin/spd-say", launch=launcher
    )
    speaker.stop()
    assert launcher.calls == []


def test_stop_terminates_the_voice() -> None:
    launcher = Launcher()
    speaker = SystemSpeaker(platform="win32", launch=launcher)
    speaker.speak("one")
    speaker.speak("two")  # a new sentence stops the previous one
    assert launcher.calls[0][2].terminated is True
    speaker.stop()
    assert launcher.calls[1][2].terminated is True


def _speech_config(**overrides: object) -> Config:
    config = Config.defaults()
    config.set("provider.base_url", "https://gateway.example/v1")
    for path, value in overrides.items():
        config.set(path.replace("__", "."), value)
    return config


def test_openai_speech_posts_wav_and_plays_it(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("COACH_API_KEY", "test-key")
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["authorization"] = request.headers.get("authorization")
        seen["payload"] = json.loads(request.content)
        return httpx.Response(200, content=b"RIFF-wav-bytes")

    played: list[Path] = []

    def player(path: Path) -> str:
        played.append(path)
        return "fake-player"

    speaker = OpenAISpeaker(
        _speech_config(delivery__tts_voice="nova", delivery__tts_model="tts-1-hd"),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        player=player,
    )
    speaker.speak("Hold the corner")

    assert seen["url"] == "https://gateway.example/v1/audio/speech"
    assert seen["authorization"] == "Bearer test-key"
    payload = seen["payload"]
    assert payload["voice"] == "nova"
    assert payload["model"] == "tts-1-hd"
    assert payload["input"] == "Hold the corner"
    assert payload["response_format"] == "wav"
    assert played and played[0].read_bytes() == b"RIFF-wav-bytes"
    assert "nova" in speaker.describe()
    speaker.stop()
    assert not played[0].exists()


def test_openai_speech_reports_http_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="bad key")

    speaker = OpenAISpeaker(
        _speech_config(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        player=lambda path: "unused",
    )
    with pytest.raises(DeliveryError) as error:
        speaker.speak("hello")
    assert "HTTP 401" in str(error.value)
    assert "delivery.tts_model" in str(error.value)


def test_openai_speech_needs_a_base_url() -> None:
    speaker = OpenAISpeaker(Config.defaults(), client=httpx.Client(), player=lambda path: "unused")
    with pytest.raises(DeliveryError) as error:
        speaker.speak("hello")
    assert "provider.base_url" in str(error.value)


def test_a_provider_without_speech_is_reported_before_the_request() -> None:
    config = _speech_config()
    config.set("provider.id", "deepseek")
    speaker = OpenAISpeaker(config, client=httpx.Client(), player=lambda path: "unused")
    with pytest.raises(DeliveryError) as error:
        speaker.speak("hello")
    assert "deepseek" in str(error.value)
    assert "delivery.tts_backend = system" in str(error.value)


def test_openai_speech_caps_the_spoken_text() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["input"] = json.loads(request.content)["input"]
        return httpx.Response(200, content=b"RIFF")

    speaker = OpenAISpeaker(
        Config.defaults(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        player=lambda path: "unused",
    )
    speaker.config.set("provider.base_url", "https://gateway.example/v1")
    speaker.config.set("delivery.tts_max_chars", 50)
    speaker.max_chars = 50
    speaker.speak("word " * 200)
    assert len(captured["input"]) < 100
    assert captured["input"].endswith("… (truncated)")


def test_no_audio_player_is_reported(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr("shutil.which", lambda name: None)
    with pytest.raises(DeliveryError) as error:
        play_audio_file(tmp_path / "answer.wav")
    assert "aplay" in str(error.value)


def test_create_speaker_follows_the_configuration() -> None:
    assert isinstance(create_speaker(Config.defaults()), SystemSpeaker)
    assert isinstance(create_speaker(_speech_config(delivery__tts_backend="openai")), OpenAISpeaker)


def test_an_unknown_backend_degrades_to_a_null_speaker() -> None:
    config = Config.defaults()
    config.data["delivery"]["tts_backend"] = "telepathy"
    speaker = create_speaker(config)
    assert isinstance(speaker, NullSpeaker)
    with pytest.raises(DeliveryError):
        speaker.speak("hello")
