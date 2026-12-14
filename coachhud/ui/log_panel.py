"""The in-app log viewer: where every line of the app ends up instead of a console.

The panel is a plain read-only monospace view fed by :mod:`coachhud.applog`. It polls the
ring buffer on a timer only while it is visible, so a closed panel costs nothing, and it
never rewrites the text when the buffer has not changed — that keeps the scroll position
and the selection where the user left them.

Nothing here is model output, so nothing here is rendered: plain text, no links, no
markdown. A line coming from a screenshot or a web page is already redacted and shown as
data like any other.
"""

from __future__ import annotations

from pathlib import Path

from coachhud import applog
from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import QTimer, QUrl
    from PySide6.QtGui import QDesktopServices, QFont, QGuiApplication
    from PySide6.QtWidgets import (
        QComboBox,
        QHBoxLayout,
        QLabel,
        QPlainTextEdit,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the log panel needs PySide6; install the runtime dependencies") from exc

#: How often a visible panel re-reads the ring buffer.
REFRESH_MS = 900


class LogPanel(QWidget):
    """A collapsible window on the application log, with a level filter and a copy."""

    def __init__(
        self,
        translator: Translator | None = None,
        *,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.translator = translator or make_translator("en")
        self._shown: str = ""
        self.setObjectName("logPanel")

        title = QLabel(self.translator.text("log.title"), self)
        title.setObjectName("cardTitle")
        hint = QLabel(self.translator.text("log.hint"), self)
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)

        self.level = QComboBox(self)
        for name in applog.LEVELS:
            self.level.addItem(name, name)
        self.level.setCurrentIndex(applog.LEVELS.index("INFO"))
        self.level.setAccessibleName(self.translator.text("log.level"))
        self.level.currentIndexChanged.connect(lambda _index: self.refresh())

        self.copy_button = QPushButton(self.translator.text("log.copy"), self)
        self.copy_button.clicked.connect(self.copy)
        self.open_button = QPushButton(self.translator.text("log.open"), self)
        self.open_button.clicked.connect(self.open_file)
        self.clear_button = QPushButton(self.translator.text("log.clear"), self)
        self.clear_button.clicked.connect(self.clear)

        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(QLabel(self.translator.text("log.level"), self))
        head.addWidget(self.level)
        head.addWidget(self.copy_button)
        head.addWidget(self.open_button)
        head.addWidget(self.clear_button)

        self.view = QPlainTextEdit(self)
        self.view.setObjectName("logView")
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        font = QFont("Consolas")
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setPointSize(9)
        self.view.setFont(font)
        self.view.setAccessibleName(self.translator.text("log.title"))
        self.view.setMinimumHeight(110)

        self.status = QLabel(self)
        self.status.setProperty("role", "muted")
        self.status.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        layout.addLayout(head)
        layout.addWidget(hint)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.status)

        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------------ state
    def minimum_level(self) -> str:
        """Return the level the filter is set to."""
        return str(self.level.currentData() or applog.DEFAULT_LEVEL)

    def text(self) -> str:
        """Return the lines currently shown."""
        return self.view.toPlainText()

    def refresh(self) -> str:
        """Re-read the ring buffer and update the view when it changed."""
        lines = applog.recent(minimum=self.minimum_level())
        body = "\n".join(lines) if lines else self.translator.text("log.empty")
        if body != self._shown:
            self._shown = body
            self.view.setPlainText(body)
            bar = self.view.verticalScrollBar()
            bar.setValue(bar.maximum())
        if applog.file_exists():
            self.status.setText(self.translator.text("log.file", path=str(applog.log_file())))
        else:
            self.status.setText("")
        return body

    def showEvent(self, event: object) -> None:  # pragma: no cover - Qt callback
        super().showEvent(event)  # type: ignore[arg-type]
        self._timer.start()
        self.refresh()

    def hideEvent(self, event: object) -> None:  # pragma: no cover - Qt callback
        super().hideEvent(event)  # type: ignore[arg-type]
        self._timer.stop()

    # ---------------------------------------------------------------- actions
    def copy(self) -> str:
        """Put the visible lines on the clipboard."""
        body = self.refresh()
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(body)
        self.status.setText(self.translator.text("log.copied"))
        return body

    def clear(self) -> None:
        """Empty the in-memory buffer (the file keeps its history)."""
        applog.clear()
        self._shown = ""
        self.refresh()

    def open_file(self) -> Path | None:
        """Open the log file with the desktop's own application."""
        path = applog.log_file()
        if not path.is_file():
            self.status.setText(self.translator.text("log.no_file", path=str(path)))
            return None
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        self.status.setText(self.translator.text("log.file", path=str(path)))
        return path


__all__ = ["REFRESH_MS", "LogPanel"]
