"""Voice settings: which voice speaks, in which language, and where that came from.

The screen exists because "speak the answers" is useless if the voice reads Russian text
with an English accent. The map is edited here, one row per shipped locale, and the panel
resolves the chain live — exact locale, base language, default voice — so what the app will
do is visible before the first answer instead of discovered in the middle of a game.

The widget edits the configuration and nothing else: no synthesis, no audio device, no
subprocess. That is what keeps it usable in the headless gates.
"""

from __future__ import annotations

from coachhud.config import Config
from coachhud.delivery.tts import LINUX_VOICE_TYPES, split_locale, voice_for_locale
from coachhud.i18n import LANGUAGE_LABELS, Translator, available_languages
from coachhud.i18n import translator as make_translator

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Signal
    from PySide6.QtWidgets import (
        QFormLayout,
        QLabel,
        QLineEdit,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the voice settings need PySide6; install the runtime dependencies") from exc


class VoiceSettings(QWidget):
    """Edit ``[delivery] tts_voices`` with the fallback chain shown while typing."""

    changed = Signal()

    def __init__(
        self,
        config: Config | None = None,
        *,
        translator: Translator | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config or Config.defaults()
        self.translator = translator or make_translator(self.config.get("app.language", "en"))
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

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(self.hint)
        layout.addLayout(self.form)
        layout.addWidget(self.preview)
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
        answer = str(self.config.get("app.answer_language", "") or "").strip()
        return answer or str(self.config.get("app.language", "en"))

    def voices(self) -> dict[str, str]:
        """Return the map as typed: an empty field means "inherit"."""
        return {
            code: line.text().strip() for code, line in self.fields.items() if line.text().strip()
        }

    def _refresh_preview(self) -> None:
        """Say what this locale resolves to right now, or why nothing would be spoken."""
        drafted = Config.defaults()
        for key in ("app.language", "app.answer_language", "delivery.tts_voice"):
            drafted.set(key, self.config.get(key, drafted.get(key)))
        drafted.set("delivery.tts_voices", self.voices())
        choice = voice_for_locale(drafted, self.answer_locale())
        self.preview.setText(self.translator.text("voice.preview", detail=choice.describe()))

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
