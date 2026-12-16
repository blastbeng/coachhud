"""The answer history, browsable: search it, copy one, export it, delete it.

The answers are already written to ``history.jsonl`` by the history channel; this
panel is the window on that file, so a stored answer no longer needs the file
system to be read. It reads the store only when it is shown or refreshed, never on a
timer: a closed panel costs nothing, and the file is small by construction.

Nothing here is model output that the app has to render: an answer is shown as plain
text, exactly as it was stored, with no links and no markdown. The store is the only
collaborator, so a test points it at a temporary file.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from coachhud.delivery.history import HistoryStore
from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator
from coachhud.prompts import MODE_ASK, MODE_COACH

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Qt, Signal
    from PySide6.QtGui import QFont, QGuiApplication
    from PySide6.QtWidgets import (
        QFileDialog,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QPlainTextEdit,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the history panel needs PySide6; install the runtime dependencies") from exc

#: Where a record keeps its row data, so a selection survives a refresh.
ROLE = Qt.ItemDataRole.UserRole


def human_size(size: int) -> str:
    """Return a compact file size, the way the status line reads it."""
    if size < 0:
        size = 0
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} kB"
    return f"{size / (1024 * 1024):.1f} MB"


def short_time(value: str) -> str:
    """Return ``YYYY-MM-DD HH:MM`` for a stored timestamp, or the value unchanged.

    A record written by an older build, or by hand, must not break the list: an
    unparsable time is shown as it is instead of raising inside a row.
    """
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        return datetime.fromisoformat(text).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return text


def row_title(record: dict[str, Any], mode_label: str = "") -> str:
    """Return the one line that identifies a record in the list."""
    game = str(record.get("game") or record.get("profile") or "default").strip()
    # A coaching tick asks the same internal question every interval: the record says the
    # coach pushed it, and replaying that question would only crowd the list.
    question = " ".join(str(record.get("question") or "").split())
    if str(record.get("mode") or "") == MODE_COACH:
        question = ""
    if len(question) > 90:
        question = question[:87].rstrip() + "…"
    stamp = short_time(str(record.get("time") or ""))
    head = f"{stamp} · {game}" if stamp else game
    if mode_label:
        head = f"{head} · {mode_label}"
    return f"{head}\n{question}" if question else head


class HistoryPanel(QWidget):
    """A collapsible window on the stored answers, with search, copy and export."""

    #: Emitted after the stored answers changed, so the window can refresh its badges.
    changed = Signal()

    def __init__(
        self,
        translator: Translator | None = None,
        *,
        store: HistoryStore | None = None,
        store_factory: Callable[[], HistoryStore] | None = None,
        save_chooser: Callable[[str, str, str], str | None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.translator = translator or make_translator("en")
        self._store = store
        self._store_factory = store_factory
        self._save_chooser = save_chooser
        self._records: list[dict[str, Any]] = []
        self._armed = False
        self.setObjectName("historyPanel")

        title = QLabel(self.translator.text("history.title"), self)
        title.setObjectName("cardTitle")
        hint = QLabel(self.translator.text("history.hint"), self)
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)

        self.search = QLineEdit(self)
        self.search.setObjectName("historySearch")
        self.search.setPlaceholderText(self.translator.text("history.search_placeholder"))
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName(self.translator.text("history.search_placeholder"))
        self.search.textChanged.connect(lambda _text: self.refresh())

        self.refresh_button = QPushButton(self.translator.text("common.refresh"), self)
        self.refresh_button.clicked.connect(lambda: self.refresh())
        self.copy_button = QPushButton(self.translator.text("shell.copy"), self)
        self.copy_button.setToolTip(self.translator.text("history.copy_hint"))
        self.copy_button.clicked.connect(self.copy)
        self.export_json_button = QPushButton(self.translator.text("history.export_json"), self)
        self.export_json_button.clicked.connect(self.export_json)
        self.export_markdown_button = QPushButton(
            self.translator.text("history.export_markdown"), self
        )
        self.export_markdown_button.clicked.connect(self.export_markdown)
        self.delete_button = QPushButton(self.translator.text("common.delete_all"), self)
        self.delete_button.setToolTip(self.translator.text("history.delete_hint"))
        self.delete_button.clicked.connect(self.on_delete_clicked)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(self.search, 1)
        actions.addWidget(self.refresh_button)
        actions.addWidget(self.copy_button)
        actions.addWidget(self.export_json_button)
        actions.addWidget(self.export_markdown_button)
        actions.addWidget(self.delete_button)

        self.list = QListWidget(self)
        self.list.setObjectName("historyList")
        self.list.setAccessibleName(self.translator.text("history.title"))
        self.list.setMinimumWidth(300)
        self.list.setMaximumWidth(420)
        self.list.currentRowChanged.connect(lambda _row: self.show_selected())

        self.preview = QPlainTextEdit(self)
        self.preview.setObjectName("historyPreview")
        self.preview.setReadOnly(True)
        self.preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.preview.setPlaceholderText(self.translator.text("history.select_hint"))
        self.preview.setAccessibleName(self.translator.text("history.title"))
        font = QFont("Consolas")
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setPointSize(9)
        self.preview.setFont(font)

        columns = QHBoxLayout()
        columns.setSpacing(10)
        columns.addWidget(self.list, 0)
        columns.addWidget(self.preview, 1)

        self.status = QLabel(self)
        self.status.setProperty("role", "muted")
        self.status.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        layout.addWidget(title)
        layout.addWidget(hint)
        layout.addLayout(actions)
        layout.addLayout(columns, 1)
        layout.addWidget(self.status)
        self.setMinimumHeight(240)
        self.refresh()

    # ------------------------------------------------------------------- store
    def store(self) -> HistoryStore:
        """Return the store the panel reads, building it on first use."""
        if self._store is None:
            self._store = (
                self._store_factory() if self._store_factory is not None else HistoryStore()
            )
        return self._store

    def reset_store(self) -> None:
        """Forget the store, so the next visit re-reads its path."""
        self._store = None

    # -------------------------------------------------------------------- view
    def records(self) -> list[dict[str, Any]]:
        """Return the records currently listed."""
        return list(self._records)

    def mode_label(self, record: dict[str, Any]) -> str:
        """Return how the record was produced: the coach pushed it, or the player asked.

        A record read from an older build carries no mode and gets no label at all rather
        than a guess.
        """
        mode = str(record.get("mode") or "").strip()
        if mode == MODE_COACH:
            return self.translator.text("history.mode_coach")
        if mode == MODE_ASK:
            return self.translator.text("history.mode_ask")
        return ""

    def refresh(self) -> list[dict[str, Any]]:
        """Re-read the history for the current query and repaint the list."""
        query = self.search.text().strip()
        try:
            self._records = self.store().search(query)
            size = self.store().size_bytes()
        except Exception as exc:  # a broken file is a state the panel reports
            self._records = []
            self.list.clear()
            self.preview.clear()
            self.status.setText(self.translator.text("history.failed", detail=str(exc)))
            return []
        selected = self.selected_record()
        self.list.blockSignals(True)
        self.list.clear()
        for record in self._records:
            item = QListWidgetItem(row_title(record, self.mode_label(record)))
            item.setData(ROLE, record)
            item.setToolTip(str(record.get("time") or ""))
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.status.setText(
            self.translator.text("history.count", count=len(self._records), size=human_size(size))
        )
        if not self._records:
            self.preview.clear()
            if query:
                self.status.setText(self.translator.text("history.no_match"))
                self.preview.setPlaceholderText(self.translator.text("history.no_match"))
            else:
                self.preview.setPlaceholderText(self.translator.text("history.empty"))
        elif selected is not None:
            self.preview.setPlaceholderText(self.translator.text("history.select_hint"))
            self.select(selected)
        else:
            self.preview.setPlaceholderText(self.translator.text("history.select_hint"))
            self.list.setCurrentRow(0)
        self.show_selected()
        return self._records

    def selected_record(self) -> dict[str, Any] | None:
        """Return the record under the selection, or None."""
        row = self.list.currentRow()
        if 0 <= row < len(self._records):
            return self._records[row]
        item = self.list.currentItem()
        if item is None:
            return None
        payload = item.data(ROLE)
        return payload if isinstance(payload, dict) else None

    def select(self, record: dict[str, Any]) -> bool:
        """Select the row holding ``record``; return whether it was found."""
        for row, candidate in enumerate(self._records):
            if candidate == record:
                self.list.setCurrentRow(row)
                return True
        return False

    def show_selected(self) -> str:
        """Paint the selected answer as plain text; return what is shown."""
        record = self.selected_record()
        if record is None:
            self.preview.clear()
            return ""
        game = str(record.get("game") or record.get("profile") or "")
        stamp = short_time(str(record.get("time") or ""))
        mode = self.mode_label(record)
        head = " · ".join(part for part in (stamp, game, mode) if part)
        question = str(record.get("question") or "").strip()
        if str(record.get("mode") or "") == MODE_COACH:
            question = ""
        lines = [head] if head else []
        if question:
            lines.extend(["", f"> {question}"])
        lines.extend(["", str(record.get("answer") or "").strip()])
        body = "\n".join(lines).strip()
        self.preview.setPlainText(body)
        return body

    # ---------------------------------------------------------------- actions
    def copy(self) -> str:
        """Put the selected answer on the clipboard; return what was copied."""
        body = self.show_selected()
        if not body:
            self.status.setText(self.translator.text("history.copy_empty"))
            return ""
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(body)
        self.status.setText(self.translator.text("shell.copied"))
        return body

    def export_json(self) -> Path | None:
        """Ask where to write the JSON export, then write it."""
        return self._export("json")

    def export_markdown(self) -> Path | None:
        """Ask where to write the Markdown export, then write it."""
        return self._export("markdown")

    def _export(self, kind: str) -> Path | None:
        text = self.translator.text
        if kind == "markdown":
            suggested, filters = "coachhud-history.md", text("common.markdown_filter")
        else:
            suggested, filters = "coachhud-history.json", text("common.json_filter")
        target = self.choose_path(text("history.export_title"), suggested, filters)
        if not target:
            return None
        return self.export_to(target, kind=kind)

    def set_save_chooser(self, chooser: Callable[[str, str, str], str | None] | None) -> None:
        """Answer the export path without a dialog, as a walkthrough or a test does."""
        self._save_chooser = chooser

    def choose_path(self, title: str, suggested: str, filters: str) -> str:
        """Return the path to export to; a test or the walkthrough answers it."""
        if self._save_chooser is not None:
            return self._save_chooser(title, suggested, filters) or ""
        path, _chosen = QFileDialog.getSaveFileName(self, title, suggested, filters)
        return path or ""

    def export_to(self, path: str | Path, *, kind: str = "json") -> Path | None:
        """Write the whole history to ``path`` and report what happened."""
        try:
            if kind == "markdown":
                written = self.store().export_markdown(Path(path))
            else:
                written = self.store().export_json(Path(path))
        except OSError as exc:
            self.status.setText(self.translator.text("history.export_failed", detail=str(exc)))
            return None
        count = len(self.store().entries())
        self.status.setText(
            self.translator.text("history.exported", count=count, path=str(written))
        )
        return written

    def on_delete_clicked(self) -> int:
        """Arm the delete on the first click, delete on the second."""
        if not self._armed:
            self._armed = True
            self.delete_button.setText(self.translator.text("history.delete_armed"))
            self.status.setText(self.translator.text("history.delete_hint"))
            return 0
        self._armed = False
        self.delete_button.setText(self.translator.text("common.delete_all"))
        return self.delete_all()

    def delete_all(self) -> int:
        """Delete every stored answer and repaint; return how many rows went away."""
        removed = len(self._records)
        try:
            self.store().clear()
        except OSError as exc:
            self.status.setText(self.translator.text("history.delete_failed", detail=str(exc)))
            return 0
        self._armed = False
        self.delete_button.setText(self.translator.text("common.delete_all"))
        self.refresh()
        self.status.setText(self.translator.text("history.cleared"))
        self.changed.emit()
        return removed


__all__ = ["ROLE", "HistoryPanel", "human_size", "row_title", "short_time"]
