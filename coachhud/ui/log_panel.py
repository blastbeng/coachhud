"""The in-app log viewer: where every line of the app ends up instead of a console.

The panel is a plain read-only monospace view with three sources: the application log
fed by :mod:`coachhud.applog`, the request log (``requests.jsonl``) and the MCP call log
(``mcp-calls.jsonl``). The JSONL files are read newest-first through their own stores, so
what the panel shows is exactly the redacted record that was written. It polls the
selected source on a timer only while it is visible, so a closed panel costs nothing, and
it never rewrites the text when the source has not changed — that keeps the scroll
position and the selection where the user left them.

Nothing here is model output, so nothing here is rendered: plain text, no links, no
markdown. A line coming from a screenshot or a web page is already redacted and shown as
data like any other.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from coachhud import applog
from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator
from coachhud.mcpclient.calllog import MCPCallLog
from coachhud.pipeline.log import RequestLog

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

#: How often a visible panel re-reads the active source.
REFRESH_MS = 900

#: The sources the viewer offers, as translation keys and stable data names.
SOURCES: tuple[tuple[str, str], ...] = (
    ("log.source_app", "app"),
    ("log.source_requests", "requests"),
    ("log.source_mcp", "mcp"),
)


def format_record(record: Mapping[str, Any]) -> str:
    """Render one JSONL record as one plain-text line of ``key=value`` pairs."""
    parts: list[str] = []
    for key, value in record.items():
        if isinstance(value, bool):
            rendered = "yes" if value else "no"
        elif value is None:
            rendered = ""
        elif isinstance(value, (dict, list, tuple)):
            rendered = json.dumps(value, ensure_ascii=False, sort_keys=True)
        else:
            rendered = str(value).replace("\n", " ")
        parts.append(f"{key}={rendered}")
    return "  ".join(parts)


class LogPanel(QWidget):
    """A collapsible window on the application logs, with a source and a level filter."""

    def __init__(
        self,
        translator: Translator | None = None,
        *,
        parent: QWidget | None = None,
        request_log: RequestLog | None = None,
        call_log: MCPCallLog | None = None,
    ) -> None:
        super().__init__(parent)
        self.translator = translator or make_translator("en")
        self._shown: str = ""
        self._request_log = request_log
        self._call_log = call_log
        self.setObjectName("logPanel")

        title = QLabel(self.translator.text("log.title"), self)
        title.setObjectName("cardTitle")
        hint = QLabel(self.translator.text("log.hint"), self)
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)

        self.source = QComboBox(self)
        for key, name in SOURCES:
            self.source.addItem(self.translator.text(key), name)
        self.source.setAccessibleName(self.translator.text("log.source"))
        self.source.currentIndexChanged.connect(lambda _index: self._source_changed())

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
        head.addWidget(self.copy_button)
        head.addWidget(self.open_button)
        head.addWidget(self.clear_button)

        filters = QHBoxLayout()
        filters.setSpacing(8)
        filters.addWidget(QLabel(self.translator.text("log.source"), self))
        filters.addWidget(self.source)
        filters.addWidget(QLabel(self.translator.text("log.level"), self))
        filters.addWidget(self.level)
        filters.addStretch(1)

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
        layout.addLayout(filters)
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

    def current_source(self) -> str:
        """Return the selected source: ``app``, ``requests`` or ``mcp``."""
        return str(self.source.currentData() or "app")

    def request_log(self) -> RequestLog:
        """Return the request log the viewer reads, creating the default on demand."""
        if self._request_log is None:
            self._request_log = RequestLog()
        return self._request_log

    def call_log(self) -> MCPCallLog:
        """Return the MCP call log the viewer reads, creating the default on demand."""
        if self._call_log is None:
            self._call_log = MCPCallLog()
        return self._call_log

    def active_file(self) -> Path:
        """Return the file behind the selected source."""
        source = self.current_source()
        if source == "requests":
            return self.request_log().path
        if source == "mcp":
            return self.call_log().path
        return applog.log_file()

    def _source_changed(self) -> None:
        self.level.setEnabled(self.current_source() == "app")
        self._shown = ""
        self.refresh()

    def text(self) -> str:
        """Return the lines currently shown."""
        return self.view.toPlainText()

    def refresh(self) -> str:
        """Re-read the active source and update the view when it changed."""
        source = self.current_source()
        if source == "requests":
            lines = [format_record(record) for record in self.request_log().entries()]
            empty = "log.empty_requests"
        elif source == "mcp":
            lines = [format_record(record) for record in self.call_log().entries()]
            empty = "log.empty_mcp"
        else:
            lines = applog.recent(minimum=self.minimum_level())
            empty = "log.empty"
        body = "\n".join(lines) if lines else self.translator.text(empty)
        if body != self._shown:
            self._shown = body
            self.view.setPlainText(body)
            bar = self.view.verticalScrollBar()
            bar.setValue(bar.maximum())
        path = self.active_file()
        if path.is_file():
            self.status.setText(
                self.translator.text("log.file", path=str(path), size=path.stat().st_size)
            )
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
        """Empty the selected source: the in-memory buffer or the JSONL file."""
        source = self.current_source()
        if source == "requests":
            self.request_log().clear()
        elif source == "mcp":
            self.call_log().clear()
        else:
            applog.clear()
        self._shown = ""
        self.refresh()

    def open_file(self) -> Path | None:
        """Open the selected log file with the desktop's own application."""
        path = self.active_file()
        if not path.is_file():
            self.status.setText(self.translator.text("log.no_file", path=str(path)))
            return None
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        self.status.setText(
            self.translator.text("log.file", path=str(path), size=path.stat().st_size)
        )
        return path


__all__ = ["REFRESH_MS", "SOURCES", "LogPanel", "format_record"]
