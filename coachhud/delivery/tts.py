"""Spoken answers: the platform voice or an OpenAI-compatible ``/audio/speech``.

Speaking is fire-and-forget: the command or the audio player is started and the
caller returns immediately, so a long sentence never stalls the app and never
takes focus from the game. ``stop()`` is the instant mute.
"""

from __future__ import annotations

import contextlib
import shutil
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx

from coachhud.catalog import CatalogError, ProviderSpec, get_spec
from coachhud.config import Config
from coachhud.delivery.base import DeliveryError
from coachhud.delivery.spoken import split_locale
from coachhud.delivery.templates import brief
from coachhud.providers import ProviderError, ProviderRequestError
from coachhud.providers.openai_compatible import OpenAICompatibleProvider
from coachhud.providers.transport import HttpTransport
from coachhud.security import spawn

#: The voice ids speech-dispatcher understands as a voice type (`spd-say -y`). Anything else
#: is not passed, and the speaker says so: a `ru-RU` key maps to a language there, not to a
#: name, while Windows SAPI and the openai backend take a real voice name.
LINUX_VOICE_TYPES: frozenset[str] = frozenset(
    {
        "male1",
        "male2",
        "male3",
        "female1",
        "female2",
        "female3",
        "child_male",
        "child_female",
    }
)


@dataclass(frozen=True)
class VoiceChoice:
    """The voice one locale resolves to, and where it came from.

    The chain is the documented one: the exact locale, then its base language, then the
    global default, and only then nothing — in which case the answer is not spoken and the
    reason travels with the report instead of vanishing.
    """

    locale: str
    voice: str
    source: str
    key: str = ""

    @property
    def speaks(self) -> bool:
        """Return True when a voice was found for this locale."""
        return bool(self.voice)

    def describe(self) -> str:
        """Return a one-line explanation of the choice, for the UI and `--doctor`."""
        if not self.speaks:
            return (
                f"no voice for {self.locale}: set delivery.tts_voices.{self.locale}, "
                f"delivery.tts_voices.{self.locale.split('-')[0]} or delivery.tts_voice"
            )
        where = {
            "profile": f"profiles.{self.key}.tts.voice",
            "exact": f"delivery.tts_voices.{self.key}",
            "language": f"delivery.tts_voices.{self.key} (base language)",
            "default": "delivery.tts_voice",
        }.get(self.source, self.source)
        return f"{self.voice} for {self.locale} (from {where})"


def voice_for_locale(config: Config, locale: str | None = None) -> VoiceChoice:
    """Resolve the voice for ``locale``, falling back one documented step at a time.

    The locale defaults to the answer language, which defaults to the UI language: the voice
    follows what the model writes, not the language of the menus.
    """
    code = (
        locale
        or str(config.get("app.answer_language", "") or "")
        or str(config.get("app.language", "en"))
    )
    full, base = split_locale(code)
    # The profile layer is the most specific thing a player can say: the voice chosen for one
    # game wins over the shared per-language map, so switching profile switches the voice.
    reader = getattr(config, "profile_tts", None)
    overrides = reader() if callable(reader) else {}
    profile_voice = ""
    if isinstance(overrides, dict):
        profile_voice = str(overrides.get("voice", "") or "").strip()
    if profile_voice:
        profile_name = str(getattr(config, "active_profile", "") or "")
        return VoiceChoice(locale=full, voice=profile_voice, source="profile", key=profile_name)
    table = config.get("delivery.tts_voices", {}) or {}
    if not isinstance(table, dict):
        table = {}
    lowered = {str(key).replace("_", "-").lower(): str(value) for key, value in table.items()}
    for candidate, source in ((full, "exact"), (base, "language")):
        found = lowered.get(candidate.lower(), "")
        if found:
            return VoiceChoice(locale=full, voice=found, source=source, key=candidate)
    default = str(config.get("delivery.tts_voice", "") or "").strip()
    if default:
        return VoiceChoice(locale=full, voice=default, source="default")
    return VoiceChoice(locale=full, voice="", source="none")


def rate_for_config(config: Config) -> float:
    """Return the speech rate: the profile override wins, then ``delivery.tts_rate``."""
    global_rate = float(config.get("delivery.tts_rate", 1.0))
    reader = getattr(config, "tts_value", None)
    if callable(reader):
        return float(reader("rate", global_rate))
    return global_rate


class Speaker(Protocol):
    """Anything that can speak text aloud."""

    name: str

    def describe(self) -> str: ...

    def speak(self, text: str) -> None: ...

    def stop(self) -> None: ...

    def busy(self) -> bool: ...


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

    def busy(self) -> bool:
        """A null speaker never speaks."""
        return False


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
        locale: str = "",
        voice: str = "",
        platform: str | None = None,
        which: Callable[[str], str | None] = shutil.which,
        launch: Callable[..., spawn.Process | None] | None = None,
    ) -> None:
        self.rate = float(rate)
        self.volume = float(volume)
        self.locale, self.language = split_locale(locale)
        self.voice = str(voice or "").strip()
        self.platform = platform or sys.platform
        self._which = which
        self._launch = launch or spawn.start_speaker
        self._process: spawn.Process | None = None

    @property
    def voice_type(self) -> str:
        """Return the voice as speech-dispatcher takes it, or "" when it is not one."""
        return self.voice if self.voice.lower() in LINUX_VOICE_TYPES else ""

    def describe(self) -> str:
        """Return which system voice backend would be used, and for which language."""
        if self.platform == "win32":
            spoken = f" for {self.locale}" if self.locale else ""
            asked = f", asked for {self.voice}" if self.voice else ""
            return f"system voice (Windows SpeechSynthesizer{spoken}{asked})"
        executable = self._which("spd-say")
        if not executable:
            return "system voice unavailable: install speech-dispatcher (spd-say)"
        detail = f", language {self.language}" if self.language else ""
        if self.voice and not self.voice_type:
            detail += f", voice {self.voice} is not a speech-dispatcher voice type and is ignored"
        elif self.voice_type:
            detail += f", voice type {self.voice_type}"
        return f"system voice (spd-say at {executable}{detail})"

    def _select_voice(self) -> str:
        """Return the PowerShell that picks the requested voice, or the one for the locale.

        A voice name that is not installed is not an error and never a silent swap: the
        language selection stays in force, and `describe()` says the name was unknown.
        """
        if self.voice:
            name = self.voice.replace("'", "''")
            return (
                f"$named=$s.GetInstalledVoices() | Where-Object {{$_.VoiceInfo.Name -eq '{name}'}};"
                "if ($named) { $s.SelectVoice('"
                + name
                + "') }"
                + (self._select_language() if self.locale else "")
            )
        return self._select_language() if self.locale else ""

    def _select_language(self) -> str:
        """Return the PowerShell that asks SAPI for a voice of this language."""
        return (
            "try { $s.SelectVoiceByHints("
            "[System.Speech.Synthesis.VoiceGender]::NotSet,"
            "[System.Speech.Synthesis.VoiceAge]::NotSet, 0,"
            f"[System.Globalization.CultureInfo]::new('{self.locale}')) }} catch {{ }};"
        )

    def _command(self, text: str) -> tuple[list[str], str | None]:
        """Return the command and the text to feed on stdin, if any."""
        if self.platform == "win32":
            # PowerShell does not load the System.Speech assembly on its own: without
            # this line New-Object fails with TypeNotFound and the voice never speaks.
            script = (
                "$ErrorActionPreference='Stop';"
                "Add-Type -AssemblyName System.Speech;"
                "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                + self._select_voice()
                + f"$s.Rate={_sapi_rate(self.rate)};"
                f"$s.Volume={_volume_percent(self.volume)};"
                "$s.Speak([Console]::In.ReadToEnd())"
            )
            return (["powershell", "-NoProfile", "-NonInteractive", "-Command", script], text)

        executable = self._which("spd-say")
        if not executable:
            raise DeliveryError(self.describe())
        command = [executable, "-r", str(_spd_rate(self.rate))]
        if self.language:
            command += ["-l", self.language]
        if self.voice_type:
            command += ["-y", self.voice_type]
        # ``-w`` keeps the process alive until the sentence is spoken: without it
        # spd-say queues the text and exits at once, so there was no process to
        # terminate and ``stop()`` could not silence what was already queued.
        command += ["-w", text]
        return (command, None)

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
        if self.platform != "win32":
            self._cancel_linux_speech()

    def _cancel_linux_speech(self) -> None:
        """Cancel what speech-dispatcher still has queued for this client."""
        executable = self._which("spd-say")
        if not executable:
            return
        with contextlib.suppress(Exception):
            cancel = self._launch([executable, "-C"], None)
            wait = getattr(cancel, "wait", None)
            if callable(wait):
                wait(timeout=1)

    def busy(self) -> bool:
        """Return True while the system voice is still speaking."""
        return self._process is not None and self._process.poll() is None


class FilePlayer:
    """Play a WAV file in the background, and keep the handle so it can be stopped.

    A callable so that ``OpenAISpeaker(player=...)`` keeps its simple signature, and an
    object so that ``stop()`` really silences the audio instead of only deleting the file:
    before this, stopping a spoken cloud answer left the sound playing to its end.
    """

    name = "file"

    def __init__(self) -> None:
        self._process: spawn.Process | None = None
        self._winsound = False

    def __call__(self, path: Path) -> str:
        """Start playing ``path`` and return the player that took it."""
        if sys.platform == "win32":
            import winsound

            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
            self._winsound = True
            return "winsound"

        for command in (
            ("paplay",),
            ("aplay", "-q"),
            ("ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"),
        ):
            executable = shutil.which(command[0])
            if executable:
                self._process = spawn.start_player([executable, *command[1:], str(path)])
                return command[0]
        path.unlink(missing_ok=True)
        raise DeliveryError(
            "no audio player found: install alsa-utils (aplay) or pulseaudio-utils (paplay), "
            "or switch delivery.tts_backend to system"
        )

    def busy(self) -> bool:
        """Return True while the player is still making sound."""
        if self._winsound:
            return True
        return self._process is not None and self._process.poll() is None

    def stop(self) -> None:
        """Silence the player immediately."""
        process, self._process = self._process, None
        if process is not None and process.poll() is None:
            with contextlib.suppress(OSError):
                process.terminate()
        if self._winsound:
            import winsound

            with contextlib.suppress(RuntimeError):
                winsound.PlaySound(None, winsound.SND_PURGE)
            self._winsound = False


#: The default player, callable with a path exactly like the function it replaces.
play_audio_file = FilePlayer()


class OpenAISpeaker:
    """Speech through an OpenAI-compatible ``/audio/speech`` endpoint."""

    name = "openai"

    def __init__(
        self,
        config: Config,
        *,
        locale: str | None = None,
        client: httpx.Client | None = None,
        player: Callable[[Path], str] = play_audio_file,
    ) -> None:
        self.config = config
        self.model = str(config.get("delivery.tts_model", "tts-1"))
        self.choice = voice_for_locale(config, locale)
        self.voice = self.choice.voice or "alloy"
        self.rate = rate_for_config(config)
        self.max_chars = int(config.get("delivery.tts_max_chars", 600))
        self.locale = locale or self.choice.locale
        self._client = client
        self._player = player
        self._last_file: Path | None = None
        self._process: spawn.Process | None = None

    def describe(self) -> str:
        """Return the voice and model in use, and where the voice came from."""
        return f"openai voice {self.voice} ({self.model}, {self.choice.describe()})"

    def _spec(self) -> ProviderSpec | None:
        provider_id = str(self.config.get("provider.id", "echo") or "echo")
        if provider_id == "echo":
            return None
        try:
            return get_spec(provider_id)
        except CatalogError:
            return None

    def _provider(self) -> OpenAICompatibleProvider:
        """Return the family adapter that owns speech for this configuration.

        Speech is part of the provider contract — ``speak(text, voice, locale)`` — so the
        URL, the key, the auth header and the failure text come from the same adapter a
        chat request uses instead of a second HTTP client living in delivery. A provider
        id that no catalog entry names still has a documented endpoint in
        ``provider.base_url``, so it is described as the custom OpenAI-compatible one
        rather than refused: the catalog decides the path, the configuration decides
        where it points.
        """
        base = str(self.config.get("provider.base_url", "") or "").strip()
        spec = self._spec() or ProviderSpec(
            id=str(self.config.get("provider.id", "openai-compatible") or "openai-compatible"),
            label="OpenAI-compatible",
            family="openai_compatible",
            tier="B",
            base_url=base,
        )
        return OpenAICompatibleProvider(
            self.config,
            spec,
            transport=HttpTransport(self._client),
            model=self.model,
        )

    def _write_temp(self, payload: bytes) -> Path:
        if self._last_file is not None:
            self._last_file.unlink(missing_ok=True)
        handle, name = tempfile.mkstemp(prefix="coachhud-tts-", suffix=".wav")
        with open(handle, "wb") as stream:
            stream.write(payload)
        self._last_file = Path(name)
        return self._last_file

    def speak(self, text: str) -> None:
        """Ask the provider for the audio, then hand it to the player without blocking."""
        spoken = brief(" ".join(text.split()), None, max_chars=self.max_chars)
        if not spoken:
            raise DeliveryError("there is nothing to speak")
        try:
            audio = self._provider().speak(spoken, voice=self.voice, locale=self.locale)
        except ProviderRequestError as exc:
            raise DeliveryError(
                f"{exc} Check delivery.tts_model, delivery.tts_voice and the provider key."
            ) from exc
        except ProviderError as exc:
            raise DeliveryError(str(exc)) from exc
        self._player(self._write_temp(audio))

    def stop(self) -> None:
        """Stop a running player and drop the temporary file."""
        process, self._process = self._process, None
        if process is not None and process.poll() is None:
            with contextlib.suppress(OSError):
                process.terminate()
        stop = getattr(self._player, "stop", None)
        if callable(stop):
            stop()
        if self._last_file is not None:
            self._last_file.unlink(missing_ok=True)
            self._last_file = None

    def busy(self) -> bool:
        """Return True while the audio is still playing."""
        if self._process is not None and self._process.poll() is None:
            return True
        busy = getattr(self._player, "busy", None)
        return bool(busy()) if callable(busy) else False


def create_speaker(config: Config, locale: str | None = None) -> Speaker:
    """Return the speaker the configuration asks for, voiced for ``locale``."""
    backend = str(config.get("delivery.tts_backend", "system"))
    rate = rate_for_config(config)
    volume = float(config.get("delivery.tts_volume", 1.0))
    choice = voice_for_locale(config, locale)
    if backend == "openai":
        return OpenAISpeaker(config, locale=locale)
    if backend == "system":
        return SystemSpeaker(rate=rate, volume=volume, locale=choice.locale, voice=choice.voice)
    return NullSpeaker(f"unknown tts backend {backend!r} (use system or openai)")


__all__ = [
    "LINUX_VOICE_TYPES",
    "FilePlayer",
    "NullSpeaker",
    "OpenAISpeaker",
    "Speaker",
    "SystemSpeaker",
    "VoiceChoice",
    "create_speaker",
    "play_audio_file",
    "rate_for_config",
    "split_locale",
    "voice_for_locale",
]
