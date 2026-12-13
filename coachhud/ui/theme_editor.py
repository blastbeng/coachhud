"""The theme picker and the token editor, with a preview painted from the tokens.

A theme is data, so the editor is a table of tokens and a preview: editing a token
repaints the preview immediately, ``Use this theme`` writes the id into the
configuration, and edited tokens are saved as a user theme instead of touching the
shipped files. ``Reset to the shipped tokens`` reads the file on disk again.
"""

from __future__ import annotations

from coachhud.config import Config
from coachhud.delivery.qtutil import qcolor
from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator
from coachhud.theme import (
    DEFAULT_THEME_ID,
    TOKEN_NAMES,
    Theme,
    ThemeError,
    available_theme_ids,
    load_theme,
    resolve_theme,
    save_theme,
    validate_theme,
)

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import QRect, Qt, Signal
    from PySide6.QtGui import QPainter
    from PySide6.QtWidgets import (
        QComboBox,
        QFormLayout,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the theme editor needs PySide6; install the runtime dependencies") from exc

CUSTOM_THEME_ID = "custom"


def is_colour(value: str) -> bool:
    """Return True for ``#RRGGBB`` and ``#RRGGBBAA``, the only accepted forms."""
    text = value.strip()
    if not text.startswith("#") or len(text) not in {7, 9}:
        return False
    return all(character in "0123456789abcdefABCDEF" for character in text[1:])


class ThemePreview(QWidget):
    """A small mock of the application window, painted with the current tokens."""

    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self.setMinimumSize(320, 200)

    def set_theme(self, theme: Theme) -> None:
        """Use ``theme`` from the next repaint on."""
        self._theme = theme
        self.update()

    @property
    def theme(self) -> Theme:
        """Return the theme this preview is painted with."""
        return self._theme

    def paintEvent(self, event: object) -> None:
        token = self._theme.tokens
        painter = QPainter(self)
        painter.fillRect(self.rect(), qcolor(token["background"]))
        frame = self.rect().adjusted(6, 6, -6, -6)
        painter.fillRect(frame, qcolor(token["surface"]))
        painter.setPen(qcolor(token["border"]))
        painter.drawRect(frame)

        bar = QRect(frame.left(), frame.top(), frame.width(), 24)
        painter.fillRect(bar, qcolor(token["activity_bar"]))
        tab = QRect(bar.left() + 8, bar.top() + 4, 88, 18)
        painter.fillRect(tab, qcolor(token["surface"]))
        painter.setPen(qcolor(token["text_strong"]))
        painter.drawText(tab.adjusted(6, 0, 0, 0), int(Qt.AlignmentFlag.AlignVCenter), "CoachHUD")

        button = QRect(frame.right() - 96, bar.bottom() + 12, 80, 24)
        painter.fillRect(button, qcolor(token["accent"]))
        painter.drawText(button, int(Qt.AlignmentFlag.AlignCenter), "Ask now")

        painter.setPen(qcolor(token["text"]))
        painter.drawText(
            frame.left() + 12,
            button.bottom() + 24,
            "Take the left path and keep the cooldown for the boss.",
        )
        painter.setPen(qcolor(token["text_muted"]))
        painter.drawText(
            frame.left() + 12, button.bottom() + 44, "attached window · panel · 3 lines"
        )

        dot = QRect(frame.left() + 12, frame.bottom() - 20, 8, 8)
        for token_name in ("success", "warning", "error"):
            painter.fillRect(dot, qcolor(token[token_name]))
            dot.moveLeft(dot.left() + 16)
        painter.end()


class ThemeEditor(QWidget):
    """Pick a theme, edit its tokens, preview and apply."""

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

        self.picker = QComboBox(self)
        self.picker.setToolTip("Themes shipped with CoachHUD plus the ones you saved.")
        self.picker.currentIndexChanged.connect(self._on_picked)

        self.editors: dict[str, QLineEdit] = {}
        self.swatches: dict[str, QLabel] = {}
        form = QFormLayout()
        for name in TOKEN_NAMES:
            edit = QLineEdit(self)
            edit.setMaxLength(9)
            edit.setAccessibleName(name)
            edit.textChanged.connect(self._on_token_changed)
            swatch = QLabel(self)
            swatch.setFixedSize(28, 18)
            row = QHBoxLayout()
            row.addWidget(swatch)
            row.addWidget(edit, 1)
            form.addRow(name.replace("_", " "), row)
            self.editors[name] = edit
            self.swatches[name] = swatch

        self.preview = ThemePreview(load_theme(DEFAULT_THEME_ID), self)
        self.preview.setAccessibleName(self.translator.text("theme.preview"))

        self.reset_button = QPushButton(self.translator.text("theme.reset"), self)
        self.reset_button.clicked.connect(self.reset_tokens)
        self.apply_button = QPushButton(self.translator.text("theme.apply"), self)
        self.apply_button.setDefault(True)
        self.apply_button.clicked.connect(lambda: self.apply_to_config())

        self.status = QLabel(self)
        self.status.setWordWrap(True)
        self.status.setProperty("role", "muted")

        actions = QHBoxLayout()
        actions.addWidget(self.reset_button)
        actions.addWidget(self.apply_button)
        actions.addStretch(1)

        right = QVBoxLayout()
        right.addWidget(QLabel(self.translator.text("theme.preview")))
        right.addWidget(self.preview, 1)

        left = QVBoxLayout()
        left.addWidget(QLabel(self.translator.text("theme.picker")))
        left.addWidget(self.picker)
        left.addWidget(QLabel(self.translator.text("theme.tokens")))
        left.addLayout(form)
        left.addStretch(1)

        body = QHBoxLayout()
        body.addLayout(left, 1)
        body.addLayout(right, 1)

        layout = QVBoxLayout(self)
        layout.addLayout(body, 1)
        layout.addLayout(actions)
        layout.addWidget(self.status)

        self._refresh_picker()
        self.load_from_config(self.config)

    # ---------------------------------------------------------------- selection
    def _refresh_picker(self, select: str = "") -> None:
        current = select or str(self.picker.currentData() or "")
        self.picker.blockSignals(True)
        self.picker.clear()
        for theme_id in available_theme_ids():
            try:
                label = load_theme(theme_id).label
            except ThemeError:
                label = theme_id
            self.picker.addItem(f"{label} ({theme_id})", theme_id)
        self.picker.setCurrentIndex(max(0, self.picker.findData(current)))
        self.picker.blockSignals(False)

    def select(self, theme_id: str) -> bool:
        """Select a theme by id; return False when it is not on disk."""
        position = self.picker.findData(theme_id)
        if position < 0:
            return False
        self.picker.setCurrentIndex(position)
        return True

    def _on_picked(self) -> None:
        theme, warning = resolve_theme(str(self.picker.currentData() or DEFAULT_THEME_ID))
        self._show(theme)
        self.status.setText(warning)
        self.changed.emit()

    def _show(self, theme: Theme) -> None:
        for name in TOKEN_NAMES:
            edit = self.editors[name]
            edit.blockSignals(True)
            edit.setText(theme.tokens[name])
            edit.blockSignals(False)
        self.preview.set_theme(theme)
        self._paint_swatches()

    def _paint_swatches(self) -> None:
        for name, value in self.tokens().items():
            colour = value if is_colour(value) else "transparent"
            self.swatches[name].setStyleSheet(f"background-color: {colour};")

    def _on_token_changed(self) -> None:
        self._paint_swatches()
        problem = self._first_problem()
        self.status.setText(problem)
        self.status.setProperty("role", "error" if problem else "muted")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        if not problem:
            self.preview.set_theme(self.theme())
        self.changed.emit()

    def _first_problem(self) -> str:
        payload = {"id": "preview", "label": "preview", "tokens": self.tokens()}
        for problem in validate_theme(payload):
            token = problem.split(":")[0].removeprefix("theme.tokens.")
            if token in TOKEN_NAMES:
                return self.translator.text("theme.invalid", token=token)
            return problem
        return ""

    # ------------------------------------------------------------------ binding
    def tokens(self) -> dict[str, str]:
        """Return the tokens as the editor shows them."""
        return {name: edit.text().strip() for name, edit in self.editors.items()}

    def theme(self) -> Theme:
        """Return the edited theme; an invalid token keeps the value loaded from disk."""
        base, _ = resolve_theme(str(self.picker.currentData() or DEFAULT_THEME_ID))
        tokens = dict(base.tokens)
        for name, value in self.tokens().items():
            if is_colour(value):
                tokens[name] = value
        return Theme(id=base.id, label=base.label, tokens=tokens)

    def load_from_config(self, config: Config) -> None:
        """Show the theme of ``config``."""
        self.config = config
        theme, warning = resolve_theme(str(config.get("app.theme", "") or DEFAULT_THEME_ID))
        self._refresh_picker(select=theme.id)
        self._show(theme)
        self.status.setText(warning)

    def reset_tokens(self) -> None:
        """Reload the tokens of the selected theme from disk."""
        theme, warning = resolve_theme(str(self.picker.currentData() or DEFAULT_THEME_ID))
        self._show(theme)
        self.status.setText(warning)

    def apply_to_config(self, config: Config | None = None) -> Config:
        """Write the chosen theme id, saving edited tokens as a user theme."""
        target = config if config is not None else self.config
        chosen = str(self.picker.currentData() or DEFAULT_THEME_ID)
        tokens = self.theme().tokens
        try:
            shipped = load_theme(chosen).tokens
        except ThemeError:
            shipped = {}

        theme_id = chosen
        if tokens != shipped:
            save_theme(
                Theme(
                    id=CUSTOM_THEME_ID,
                    label=self.translator.text("theme.custom"),
                    tokens=tokens,
                )
            )
            theme_id = CUSTOM_THEME_ID
            self._refresh_picker(select=theme_id)
            self._show(self.theme())
            self.status.setText(self.translator.text("theme.saved", theme=theme_id))

        target.set("app.theme", theme_id)
        target.require_valid()
        self.config = target
        return target


__all__ = ["CUSTOM_THEME_ID", "ThemeEditor", "ThemePreview", "is_colour"]
