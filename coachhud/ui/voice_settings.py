"""Voice settings: which voice speaks, in which language, and where that came from.

The screen exists because "speak the answers" is useless if the voice reads Russian text
with an English accent. The map is edited here, one row per shipped locale, and the panel
resolves the chain live — exact locale, base language, default voice — so what the app will
do is visible before the first answer instead of discovered in the middle of a game.

The widget edits the configuration and nothing else: no synthesis, no audio device, no
subprocess. That is what keeps it usable in the headless gates.
"""

from __future__ import annotations

from collections.abc import Callable

from coachhud.config import Config, ConfigError
from coachhud.delivery.base import SENT, ChannelResult
from coachhud.delivery.tts import (
    LINUX_VOICE_TYPES,
    create_speaker,
    split_locale,
    voice_for_locale,
)
from coachhud.i18n import LANGUAGE_LABELS, Translator, available_languages
from coachhud.i18n import translator as make_translator

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Qt, Signal
    from PySide6.QtWidgets import (
        QFormLayout,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the voice settings need PySide6; install the runtime dependencies") from exc

#: What an audition speaks: one fixed, game-free sentence per locale, so a wrong voice or a
#: wrong accent is heard from this tab instead of in the middle of a match.
SAMPLE_KEY = "voice.audition_text"


class VoiceSettings(QWidget):
    """Edit ``[delivery] tts_voices`` with the fallback chain shown while typing."""

    changed = Signal()

    def __init__(
        self,
        config: Config | None = None,
        *,
        translator: Translator | None = None,
        speaker: Callable[[str], ChannelResult] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config or Config.defaults()
        self.translator = translator or make_translator(self.config.get("app.language", "en"))
        #: The window hands over the channel the answers speak through, so the audition and
        #: the stop control share one speaker. Without it the tab builds its own.
        self._speak = speaker or self._speak_here
        text = self.translator.text

        self.hint = QLabel(text("voice.hint"))
        self.hint.setWordWrap(True)
        self.hint.setProperty("role", "muted")

        self.form = QFormLayout()
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.fields: dict[str, QLineEdit] = {}
        for code in self._locales():
            line = QLineEdit(self)
            line.setClearButtonEnabled(True)
            line.setPlaceholderText(text("voice.inherit"))
            line.setAccessibleName(f"{text('voice.row')} {code}")
            line.textChanged.connect(self._refresh_preview)
            line.textChanged.connect(self.changed)
            self.fields[code] = line
            self.form.addRow(self._label_for(code), line)

        self.preview = QLabel(self)
        self.preview.setWordWrap(True)
        self.preview.setObjectName("voicePreview")

        self.audition_button = QPushButton(text("voice.audition"), self)
        self.audition_button.setObjectName("auditionVoiceButton")
        self.audition_button.setToolTip(text("voice.audition_hint"))
        self.audition_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.audition_button.clicked.connect(self.audition)
        self.audition_status = QLabel("", self)
        self.audition_status.setObjectName("auditionStatus")
        self.audition_status.setWordWrap(True)
        audition_row = QHBoxLayout()
        audition_row.setSpacing(8)
        audition_row.addWidget(self.audition_button)
        audition_row.addWidget(self.audition_status, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(self.hint)
        layout.addLayout(self.form)
        layout.addWidget(self.preview)
        layout.addLayout(audition_row)
        self.load_from_config(self.config)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _locales() -> list[str]:
        """Return the rows: every shipped locale, plus the base languages that differ.

        The base language is a real step of the chain — ``ru`` speaks for ``ru-RU`` — so it
        needs a row of its own; a base language that is also a shipped locale (``it``) keeps
        the single row it already has.
        """
        shipped = list(available_languages())
        bases = {split_locale(code)[1] for code in shipped}
        return sorted({*shipped, *bases})

    def _label_for(self, code: str) -> str:
        """Return the row label for one locale: its own name, then the code."""
        name = LANGUAGE_LABELS.get(code, code)
        return f"{name} ({code})" if name != code else code

    def answer_locale(self) -> str:
        """Return the language the answers are written in, and so what the voice reads."""
        return self.config.answer_language_code()

    def voices(self) -> dict[str, str]:
        """Return the map as typed: an empty field means "inherit"."""
        return {
            code: line.text().strip() for code, line in self.fields.items() if line.text().strip()
        }

    def _drafted(self) -> Config:
        """Return the configuration as typed, so the preview and the audition agree."""
        drafted = Config.defaults()
        for key in (
            "app.language",
            "app.answer_language",
            "delivery.tts_voice",
            "delivery.tts_backend",
            "delivery.tts_rate",
            "delivery.tts_volume",
            "delivery.tts_enabled",
        ):
            if self.config.get(key, None) is not None:
                drafted.set(key, self.config.get(key))
        profile = str(getattr(self.config, "active_profile", "default") or "default")
        if profile not in drafted.profiles():
            drafted.set(f"profiles.{profile}.game", "")
        drafted.activate_profile(profile)
        profile_answer = str(self.config.profile(profile).get("answer_language", "") or "").strip()
        if profile_answer:
            drafted.set(f"profiles.{profile}.answer_language", profile_answer)
        # The profile layer is the most specific voice choice the player can make, so the
        # preview and the audition have to read it too — otherwise the panel names the
        # global map while the channel speaks the profile's voice.
        for key, value in self.config.profile_tts(profile).items():
            try:
                drafted.set_profile_tts(key, value, profile)
            except ConfigError:
                continue
        drafted.set("delivery.tts_voices", self.voices())
        return drafted

    def refresh(self) -> None:
        """Recompute the preview against the current configuration, keeping the typed rows."""
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        """Say what this locale resolves to right now, or why nothing would be spoken."""
        choice = voice_for_locale(self._drafted(), self.answer_locale())
        self.preview.setText(self.translator.text("voice.preview", detail=choice.describe()))

    # ------------------------------------------------------------------ audition
    def sample_text(self) -> str:
        """Return the sentence an audition reads, in the language the answers use.

        The sample follows the answer language rather than the interface one: the voice
        is chosen for the answer language, so hearing it read anything else would not
        prove what the player is about to hear.
        """
        return make_translator(self.answer_locale()).text(SAMPLE_KEY)

    def audition(self) -> str:
        """Read the sample through the configured voice and say what happened."""
        sample = self.sample_text()
        result = self._speak(sample)
        if result.status == SENT:
            self.audition_status.setText(self.translator.text("voice.audition_sent"))
        else:
            self.audition_status.setText(
                self.translator.text("voice.audition_skipped", reason=result.detail)
            )
        return sample

    def _speak_here(self, text: str) -> ChannelResult:
        """Speak without a channel, for a tab used outside the window (tests, dialogs)."""
        drafted = self._drafted()
        if not drafted.get("delivery.tts_enabled"):
            return ChannelResult("tts", "skipped", "delivery.tts_enabled is off")
        speaker = create_speaker(drafted, self.answer_locale())
        speaker.speak(text)
        return ChannelResult("tts", SENT, speaker.describe())

    # ------------------------------------------------------------------ binding
    def load_from_config(self, config: Config) -> None:
        """Show the stored map without writing anything back."""
        self.config = config
        stored = config.get("delivery.tts_voices", {}) or {}
        if not isinstance(stored, dict):
            stored = {}
        lowered = {str(key).lower(): str(value) for key, value in stored.items()}
        # A locale the user added by hand is not in the shipped list and would otherwise
        # be invisible here, and saving the form would then silently drop it.
        for key in stored:
            code = str(key)
            if code in self.fields:
                continue
            line = QLineEdit(self)
            line.setClearButtonEnabled(True)
            line.setAccessibleName(f"{self.translator.text('voice.row')} {code}")
            line.textChanged.connect(self._refresh_preview)
            line.textChanged.connect(self.changed)
            self.fields[code] = line
            self.form.addRow(self._label_for(code), line)
        for code, line in self.fields.items():
            line.blockSignals(True)
            try:
                line.setText(lowered.get(code.lower(), ""))
            finally:
                line.blockSignals(False)
        self._refresh_preview()

    def apply_to_config(self, config: Config | None = None) -> Config:
        """Write the map into ``config`` and return it."""
        target = config if config is not None else self.config
        target.set("delivery.tts_voices", self.voices())
        self.config = target
        return target

    def accepted_voice_types(self) -> tuple[str, ...]:
        """Return the voice ids the Linux system voice understands as a voice type."""
        return tuple(sorted(LINUX_VOICE_TYPES))

    def resolved_locale(self) -> tuple[str, str]:
        """Return the answer locale split into locale and base language."""
        return split_locale(self.answer_locale())


__all__ = ["VoiceSettings"]
