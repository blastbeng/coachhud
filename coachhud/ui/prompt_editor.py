"""Editor for the system prompt: monospace text, variable legend, live preview.

The shipped default is read-only; what this screen writes is an override in the user
configuration, never in the repository. The template is validated with the same
function the pipeline uses, so a mistyped ``{{gmae}}`` is refused here instead of
failing an ask, and the preview renders against the same sample context the docs use.
"""

from __future__ import annotations

from pathlib import Path

from coachhud.config import Config, ConfigError
from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator
from coachhud.memory import correction_prompts_enabled
from coachhud.pipeline.prompt import (
    PROMPT_VARIABLES,
    PromptError,
    preview_prompt,
    validate_prompt,
)
from coachhud.pipeline.store import (
    PromptState,
    effective_prompt,
    prompt_diff,
    reset_prompt,
    set_prompt,
)

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Signal
    from PySide6.QtGui import QFont, QFontDatabase
    from PySide6.QtWidgets import (
        QGridLayout,
        QLabel,
        QPlainTextEdit,
        QPushButton,
        QSplitter,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the prompt editor needs PySide6; install the runtime dependencies") from exc

SAMPLE_ORIGIN = "sample"


def monospace_font() -> QFont:
    """Return a fixed-pitch font, without naming a family that may not be installed."""
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    font.setStyleHint(QFont.StyleHint.Monospace)
    return font


class PromptEditor(QWidget):
    """Edit, validate, preview, save, diff and reset the system prompt."""

    changed = Signal()

    def __init__(
        self,
        config: Config | None = None,
        *,
        translator: Translator | None = None,
        path: str | Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config or Config.defaults()
        self.translator = translator or make_translator(self.config.get("app.language", "en"))
        self.path = path

        self.origin = QLabel(self)
        self.origin.setProperty("role", "muted")
        self.notice = QLabel(self.translator.text("prompt.updated"))
        self.notice.setWordWrap(True)
        self.notice.setProperty("role", "warning")
        self.notice.hide()

        self.editor = QPlainTextEdit(self)
        self.editor.setFont(monospace_font())
        self.editor.setTabChangesFocus(False)
        self.editor.setAccessibleName(self.translator.text("prompt.title"))
        self.editor.textChanged.connect(self._on_edited)

        self.legend = QLabel(
            self.translator.text("prompt.legend", variables=", ".join(PROMPT_VARIABLES))
        )
        self.legend.setWordWrap(True)
        self.legend.setProperty("role", "muted")

        self.preview = QPlainTextEdit(self)
        self.preview.setFont(monospace_font())
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName(self.translator.text("prompt.preview"))

        self.save_global = QPushButton(self.translator.text("prompt.save_global"), self)
        self.save_global.clicked.connect(lambda: self.save("global"))
        self.save_profile = QPushButton(self.translator.text("prompt.save_profile"), self)
        self.save_profile.clicked.connect(lambda: self.save("profile"))
        self.reset_button = QPushButton(self.translator.text("prompt.reset"), self)
        self.reset_button.clicked.connect(self.reset)
        self.diff_button = QPushButton(self.translator.text("prompt.diff"), self)
        self.diff_button.clicked.connect(self.show_diff)

        self.status = QLabel(self)
        self.status.setWordWrap(True)

        splitter = QSplitter(self)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel(self.translator.text("prompt.title")))
        left_layout.addWidget(self.editor, 1)
        left_layout.addWidget(self.legend)
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.addWidget(QLabel(self.translator.text("prompt.preview")))
        right_layout.addWidget(self.preview, 1)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([520, 420])

        # Two rows of two, not one row of four: the four captions side by side are wider
        # than the page at the minimum window size in a long locale (Russian needs 880px of
        # buttons alone), and a row that does not wrap forces a horizontal scroll bar.
        actions = QGridLayout()
        actions.setHorizontalSpacing(8)
        actions.setVerticalSpacing(6)
        actions.addWidget(self.save_global, 0, 0)
        actions.addWidget(self.save_profile, 0, 1)
        actions.addWidget(self.diff_button, 1, 0)
        actions.addWidget(self.reset_button, 1, 1)
        actions.setColumnStretch(2, 1)

        layout = QVBoxLayout(self)
        layout.addWidget(self.origin)
        layout.addWidget(self.notice)
        layout.addWidget(splitter, 1)
        layout.addLayout(actions)
        layout.addWidget(self.status)

        self.refresh()

    # ------------------------------------------------------------------- state
    def refresh(self) -> None:
        """Load the prompt in use into the editor and refresh the preview."""
        try:
            state = effective_prompt(self.config)
        except (PromptError, ConfigError) as exc:
            self.status.setText(self.translator.text("prompt.invalid", detail=str(exc)))
            return
        self.editor.blockSignals(True)
        self.editor.setPlainText(state.text)
        self.editor.blockSignals(False)
        self._describe(state)

    def _describe(self, state: PromptState) -> None:
        self.origin.setText(self.translator.text("prompt.origin", origin=state.describe()))
        self.notice.setVisible(state.updated)
        self.refresh_preview()

    def refresh_preview(self) -> None:
        """Render the editor text against the sample context, or show the error."""
        try:
            validate_prompt(self.editor.toPlainText())
        except PromptError as exc:
            self.preview.setPlainText(self.translator.text("prompt.invalid", detail=str(exc)))
            return
        self.preview.setPlainText(
            preview_prompt(
                self.editor.toPlainText(),
                switches={"correction_prompts": correction_prompts_enabled(self.config)},
            )
        )

    def _on_edited(self) -> None:
        self.refresh_preview()
        self.changed.emit()

    # ----------------------------------------------------------------- actions
    def save(self, target: str = "global") -> PromptState | None:
        """Validate and save the editor text as the global or the profile override."""
        try:
            saved = set_prompt(
                self.config, self.editor.toPlainText(), target=target, path=self.path
            )
        except (PromptError, ConfigError) as exc:
            self.status.setText(self.translator.text("prompt.invalid", detail=str(exc)))
            return None
        state = effective_prompt(self.config)
        self._describe(state)
        self.status.setText(f"{self.translator.text('prompt.saved', origin=state.origin)} {saved}")
        self.changed.emit()
        return state

    def reset(self) -> PromptState | None:
        """Clear both overrides and go back to the shipped default."""
        try:
            saved = reset_prompt(self.config, path=self.path)
        except ConfigError as exc:
            self.status.setText(self.translator.text("prompt.invalid", detail=str(exc)))
            return None
        self.refresh()
        self.status.setText(f"{self.translator.text('prompt.saved', origin='default')} {saved}")
        self.changed.emit()
        return effective_prompt(self.config)

    def show_diff(self) -> str:
        """Put the unified diff against the shipped default in the preview pane."""
        diff = prompt_diff(self.config)
        if not diff:
            self.preview.setPlainText("")
            self.status.setText(self.translator.text("prompt.origin", origin="shipped default"))
            return ""
        self.preview.setPlainText(diff)
        return diff

    def load_from_config(self, config: Config) -> None:
        """Point the editor at another configuration."""
        self.config = config
        self.refresh()


__all__ = ["SAMPLE_ORIGIN", "PromptEditor", "monospace_font"]
