"""Spoken answers: the platform voice or an OpenAI-compatible ``/audio/speech``.

Speaking is fire-and-forget: the command or the audio player is started and the
caller returns immediately, so a long sentence never stalls the app and never
takes focus from the game. ``stop()`` is the instant mute.
"""

from __future__ import annotations

import contextlib
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

import httpx

from coachhud.catalog import CatalogError, ProviderSpec, get_spec
from coachhud.config import Config
from coachhud.delivery.base import DeliveryError
from coachhud.delivery.templates import brief
from coachhud.providers.keys import resolve_api_key

SPEECH_TIMEOUT_S = 30.0


class Speaker(Protocol):
    """Anything that can speak text aloud."""

    name: str

    def describe(self) -> str: ...

    def speak(self, text: str) -> None: ...

    def stop(self) -> None: ...


class NullSpeaker:
    """No voice available: every attempt fails with the reason."""

    name = "none"

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def describe(self) -> str:
        return self.reason

    def speak(self, text: str) -> None:
        """Fail with the reason collected at creation time."""
        raise DeliveryError(self.reason)

    def stop(self) -> None:
        """A null speaker has nothing to stop."""


def _sapi_rate(rate: float) -> int:
    """Map 0.5-2.0 to the SAPI range -10..10."""
    return max(-10, min(10, round((rate - 1.0) * 10)))


def _spd_rate(rate: float) -> int:
    """Map 0.5-2.0 to the speech-dispatcher range -100..100."""
    return max(-100, min(100, round((rate - 1.0) * 100)))


def _volume_percent(volume: float) -> int:
    return max(0, min(100, round(volume * 100)))


class SystemSpeaker:
    """The voice the operating system already has."""

    name = "system"

    def __init__(
        self,
        rate: float = 1.0,
        volume: float = 1.0,
        *,
        platform: str | None = None,
        which: Callable[[str], str | None] = shutil.which,
        launch: Callable[..., subprocess.Popen | None] | None = None,
    ) -> None:
        self.rate = float(rate)
        self.volume = float(volume)
        self.platform = platform or sys.platform
        self._which = which
        self._launch = launch or self._popen
        self._process: subprocess.Popen | None = None

    def describe(self) -> str:
        """Return which system voice backend would be used."""
        if self.platform == "win32":
            return "system voice (Windows SpeechSynthesizer)"
        executable = self._which("spd-say")
        if executable:
            return f"system voice (spd-say at {executable})"
        return "system voice unavailable: install speech-dispatcher (spd-say)"

    def _command(self, text: str) -> tuple[list[str], str | None]:
        """Return the command and the text to feed on stdin, if any."""
        if self.platform == "win32":
            script = (
                "$ErrorActionPreference='Stop';"
                "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                f"$s.Rate={_sapi_rate(self.rate)};"
                f"$s.Volume={_volume_percent(self.volume)};"
                "$s.Speak([Console]::In.ReadToEnd())"
            )
            return (["powershell", "-NoProfile", "-NonInteractive", "-Command", script], text)

        executable = self._which("spd-say")
        if not executable:
            raise DeliveryError(self.describe())
        return ([executable, "-r", str(_spd_rate(self.rate)), text], None)

    @staticmethod
    def _popen(command: list[str], text: str | None) -> subprocess.Popen:
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE if text is not None else subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        if text is not None and process.stdin is not None:
            with contextlib.suppress(BrokenPipeError, OSError):
                process.stdin.write(text)
                process.stdin.close()
        return process

    def speak(self, text: str) -> None:
        """Start speaking and return; ``stop()`` cancels it."""
        spoken = " ".join(text.split())
        if not spoken:
            raise DeliveryError("there is nothing to speak")
        command, stdin_text = self._command(spoken)
        self.stop()
        try:
            self._process = self._launch(command, stdin_text)
        except OSError as exc:
            raise DeliveryError(f"cannot start the system voice: {exc}") from exc

    def stop(self) -> None:
        """Stop the voice immediately."""
        process, self._process = self._process, None
        if process is None or process.poll() is not None:
            return
        with contextlib.suppress(OSError):
            process.terminate()


def play_audio_file(path: Path) -> str:
    """Play a WAV file in the background and return the player that took it."""
    if sys.platform == "win32":
        import winsound

        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
        return "winsound"

    for command in (
        ("paplay",),
        ("aplay", "-q"),
        ("ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"),
    ):
        executable = shutil.which(command[0])
        if executable:
            subprocess.Popen(
                [executable, *command[1:], str(path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return command[0]
    path.unlink(missing_ok=True)
    raise DeliveryError(
        "no audio player found: install alsa-utils (aplay) or pulseaudio-utils (paplay), "
        "or switch delivery.tts_backend to system"
    )


class OpenAISpeaker:
    """Speech through an OpenAI-compatible ``/audio/speech`` endpoint."""

    name = "openai"

    def __init__(
        self,
        config: Config,
        *,
        client: httpx.Client | None = None,
        player: Callable[[Path], str] = play_audio_file,
    ) -> None:
        self.config = config
        self.model = str(config.get("delivery.tts_model", "tts-1"))
        self.voice = str(config.get("delivery.tts_voice", "alloy"))
        self.rate = float(config.get("delivery.tts_rate", 1.0))
        self.max_chars = int(config.get("delivery.tts_max_chars", 600))
        self._client = client
        self._player = player
        self._last_file: Path | None = None
        self._process: subprocess.Popen | None = None

    def describe(self) -> str:
        """Return the voice and model in use."""
        return f"openai voice {self.voice} ({self.model})"

    def _spec(self) -> ProviderSpec | None:
        provider_id = str(self.config.get("provider.id", "echo") or "echo")
        if provider_id == "echo":
            return None
        try:
            return get_spec(provider_id)
        except CatalogError:
            return None

    def endpoint(self) -> tuple[str, dict[str, str]]:
        """Return the speech URL and headers, or explain what is missing."""
        spec = self._spec()
        base = str(self.config.get("provider.base_url", "") or "").strip()
        if not base and spec is not None:
            base = spec.base_url.strip()
        if not base:
            raise DeliveryError(
                "the openai speech backend needs provider.base_url: point it at an "
                "OpenAI-compatible endpoint that serves /audio/speech"
            )
        headers = {"Content-Type": "application/json"}
        key = resolve_api_key(self.config, spec)
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return f"{base.rstrip('/')}/audio/speech", headers

    def _write_temp(self, payload: bytes) -> Path:
        if self._last_file is not None:
            self._last_file.unlink(missing_ok=True)
        handle, name = tempfile.mkstemp(prefix="coachhud-tts-", suffix=".wav")
        with open(handle, "wb") as stream:
            stream.write(payload)
        self._last_file = Path(name)
        return self._last_file

    def speak(self, text: str) -> None:
        """Fetch the audio and hand it to the player without blocking."""
        spoken = brief(" ".join(text.split()), None, max_chars=self.max_chars)
        if not spoken:
            raise DeliveryError("there is nothing to speak")
        url, headers = self.endpoint()
        payload = {
            "model": self.model,
            "voice": self.voice,
            "input": spoken,
            "speed": self.rate,
            "response_format": "wav",
        }
        client = self._client or httpx.Client(timeout=SPEECH_TIMEOUT_S)
        try:
            response = client.post(url, headers=headers, json=payload)
        except httpx.HTTPError as exc:
            raise DeliveryError(f"speech request failed: {exc}") from exc
        if response.status_code != 200:
            detail = response.text.strip()[:200] or "no detail"
            raise DeliveryError(
                f"speech endpoint returned HTTP {response.status_code}: {detail}. "
                "Check delivery.tts_model, delivery.tts_voice and the provider key."
            )
        if not response.content:
            raise DeliveryError("the speech endpoint returned an empty body")
        self._player(self._write_temp(response.content))

    def stop(self) -> None:
        """Stop a running player and drop the temporary file."""
        process, self._process = self._process, None
        if process is not None and process.poll() is None:
            with contextlib.suppress(OSError):
                process.terminate()
        if self._last_file is not None:
            self._last_file.unlink(missing_ok=True)
            self._last_file = None


def create_speaker(config: Config) -> Speaker:
    """Return the speaker the configuration asks for."""
    backend = str(config.get("delivery.tts_backend", "system"))
    rate = float(config.get("delivery.tts_rate", 1.0))
    volume = float(config.get("delivery.tts_volume", 1.0))
    if backend == "openai":
        return OpenAISpeaker(config)
    if backend == "system":
        return SystemSpeaker(rate=rate, volume=volume)
    return NullSpeaker(f"unknown tts backend {backend!r} (use system or openai)")


__all__ = [
    "NullSpeaker",
    "OpenAISpeaker",
    "Speaker",
    "SystemSpeaker",
    "create_speaker",
    "play_audio_file",
]
