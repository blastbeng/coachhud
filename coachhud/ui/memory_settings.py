"""Memory settings and browser: switches, collections, entries, export/import.

Two widgets, one screen. :class:`MemorySettings` edits ``[memory]`` and the
collection list; :class:`MemoryBrowser` shows what was actually stored, lets the
user search, edit and delete it and exports or imports a JSON file. Both take the
store from the caller, so the GUI owns the lifetime and the tests can point them at
a temporary database. Nothing here can send a memory anywhere: only the ask
pipeline adds recalled text to a prompt.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from coachhud.config import Config, memory_db_path
from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator
from coachhud.memory import MemoryError, MemoryStore
from coachhud.ui.form import show_from_start

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Qt, Signal
    from PySide6.QtWidgets import (
        QCheckBox,
        QComboBox,
        QDoubleSpinBox,
        QFileDialog,
        QFormLayout,
        QGroupBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QMessageBox,
        QPushButton,
        QSpinBox,
        QTableWidget,
        QTableWidgetItem,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the memory settings need PySide6; install the runtime dependencies") from exc

NOTICE = (
    "Memory stores text only: never a screenshot, never a frame. Writes are redacted and "
    "deduplicated, the database stays on this machine, and a recalled memory leaves it only "
    "as prompt text to the provider you chose."
)

COLLECTION_CHOICES = ("global", "game", "session")


class MemorySettings(QWidget):
    """Edit ``[memory]``: switches, backend, limits, collections and weights."""

    changed = Signal()

    def __init__(
        self,
        config: Config | None = None,
        *,
        translator: Translator | None = None,
        store_factory: Callable[[], MemoryStore] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config or Config.defaults()
        self._store_factory = store_factory
        self.translator = translator or make_translator(self.config.get("app.language", "en"))
        self._weights: dict[str, float] = {}
        text = self.translator.text

        self.enabled = QCheckBox(text("memory.enabled"))
        self.notice = QLabel(text("memory.notice"))
        self.notice.setWordWrap(True)

        self.backend = QComboBox()
        self.backend.addItems(["sqlite", "chroma"])
        self.chroma_url = QLineEdit()
        self.chroma_url.setPlaceholderText(text("memory.chroma_placeholder"))
        self.chroma_url.setClearButtonEnabled(True)
        self.env_hint = QLabel()
        self.env_hint.setWordWrap(True)
        # Read-only on purpose: the file is opened on start, so switching it from here
        # would point the next run at a second database while this one keeps writing the
        # first. Showing which file is in use is the part that was missing.
        self.db_path = QLineEdit(self)
        self.db_path.setReadOnly(True)
        self.db_path_hint = QLabel(self)
        self.db_path_hint.setWordWrap(True)

        self.embeddings = QComboBox()
        self.embeddings.addItems(["local", "provider"])
        self.embeddings_model = QLineEdit()
        self.embeddings_model.setPlaceholderText(text("memory.embeddings_placeholder"))

        self.top_k = self._spin(1, 20)
        self.min_similarity = self._double(0.0, 1.0, 2)
        self.max_entries = self._spin(10, 100_000)
        self.ttl_days = self._spin(0, 3650)
        # Only shown when an upgraded configuration still has to accept the limit: the
        # count is a real one, read from the store, and the button is the confirmation.
        self.ttl_pending = QLabel()
        self.ttl_pending.setWordWrap(True)
        self.ttl_confirm = QPushButton(text("memory.ttl_confirm"))
        self.ttl_confirm.clicked.connect(self._confirm_ttl)
        self.ttl_status = QLabel()
        self.ttl_status.setWordWrap(True)
        self.ttl_status.setVisible(False)
        self.dedupe = QCheckBox(text("memory.dedupe"))
        self.autocapture = QCheckBox(text("memory.autocapture"))

        self.collections = QListWidget(self)
        self.collections.setToolTip(text("memory.collections_hint"))
        self.weight = self._double(0.0, 10.0, 2)
        self.weight.setToolTip(text("memory.weight_hint"))

        form = QFormLayout()
        form.addRow(text("memory.backend"), self.backend)
        form.addRow(text("memory.chroma_url"), self.chroma_url)
        form.addRow(self.env_hint)
        form.addRow(text("memory.db_path"), self.db_path)
        form.addRow(self.db_path_hint)
        form.addRow(text("memory.embeddings"), self.embeddings)
        form.addRow(text("memory.embeddings_model"), self.embeddings_model)
        form.addRow(text("memory.top_k"), self.top_k)
        form.addRow(text("memory.min_similarity"), self.min_similarity)
        form.addRow(text("memory.max_entries"), self.max_entries)
        form.addRow(text("memory.ttl"), self.ttl_days)
        form.addRow(self.ttl_pending)
        form.addRow(self.ttl_confirm)
        form.addRow(self.ttl_status)
        form.addRow(self.dedupe)
        form.addRow(self.autocapture)

        collections_box = QGroupBox(text("memory.collections_title"))
        collections_layout = QHBoxLayout()
        collections_layout.addWidget(self.collections)
        collections_layout.addWidget(QLabel(text("memory.weight")))
        collections_layout.addWidget(self.weight)
        collections_box.setLayout(collections_layout)

        layout = QVBoxLayout(self)
        layout.addWidget(self.enabled)
        layout.addWidget(self.notice)
        layout.addWidget(collections_box)
        layout.addLayout(form)
        layout.addStretch(1)

        self.enabled.toggled.connect(self._emit)
        self.backend.currentTextChanged.connect(self._backend_changed)
        self.embeddings.currentTextChanged.connect(self._emit)
        self.chroma_url.textChanged.connect(self._emit)
        self.embeddings_model.textChanged.connect(self._emit)
        self.dedupe.toggled.connect(self._emit)
        self.autocapture.toggled.connect(self._emit)
        for widget in (self.top_k, self.max_entries, self.ttl_days):
            widget.valueChanged.connect(self._emit)
        for widget in (self.min_similarity, self.weight):
            widget.valueChanged.connect(self._emit)
        self.collections.itemChanged.connect(self._emit)
        self.collections.currentItemChanged.connect(self._show_weight)
        self.weight.valueChanged.connect(self._store_weight)

        self.load_from_config(self.config)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _spin(minimum: int, maximum: int) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        return spin

    @staticmethod
    def _double(minimum: float, maximum: float, decimals: int) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(minimum, maximum)
        spin.setDecimals(decimals)
        spin.setSingleStep(0.1)
        return spin

    def _emit(self) -> None:
        self.changed.emit()

    def _backend_changed(self, name: str) -> None:
        remote = name == "chroma"
        self.chroma_url.setEnabled(remote)
        self.env_hint.setVisible(remote)
        self._emit()

    def _show_weight(self) -> None:
        item = self.collections.currentItem()
        if item is None:
            return
        self.weight.blockSignals(True)
        self.weight.setValue(self._weights.get(item.text(), 1.0))
        self.weight.blockSignals(False)

    def _store_weight(self, value: float) -> None:
        item = self.collections.currentItem()
        if item is None:
            return
        self._weights[item.text()] = float(value)

    def collection_names(self) -> list[str]:
        """Return the checked collections in list order."""
        names: list[str] = []
        for row in range(self.collections.count()):
            item = self.collections.item(row)
            if item.checkState() == Qt.CheckState.Checked:
                names.append(item.text())
        return names

    def _set_collections(self, names: list[str]) -> None:
        wanted = [name for name in names if name.strip()]
        ordered = list(dict.fromkeys(wanted))
        for name in COLLECTION_CHOICES:
            if name not in ordered:
                ordered.append(name)
        self.collections.blockSignals(True)
        self.collections.clear()
        for name in ordered:
            item = QListWidgetItem(name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if name in wanted else Qt.CheckState.Unchecked)
            self.collections.addItem(item)
        self.collections.blockSignals(False)

    # ---------------------------------------------------------------------- ttl
    def _open_store(self) -> MemoryStore | None:
        """Open the store on demand; a backend that cannot open is not an error here."""
        if self._store_factory is None:
            return None
        try:
            return self._store_factory()
        except MemoryError:
            return None

    def _refresh_ttl_pending(self) -> None:
        """Show the confirmation row only while an upgraded configuration needs it."""
        text = self.translator.text
        days = int(self.config.get("memory.ttl_days", 0) or 0)
        confirmed = bool(self.config.get("memory.ttl_confirmed", True))
        visible = days > 0 and not confirmed
        self.ttl_pending.setVisible(visible)
        self.ttl_confirm.setVisible(visible)
        if not visible:
            return
        pending = 0
        store = self._open_store()
        if store is not None:
            store.config.set("memory.ttl_days", days)
            try:
                pending = store.pending_expiry()
            finally:
                store.close()
        self.ttl_pending.setText(text("memory.ttl_pending", count=pending, days=days))
        self.ttl_confirm.setText(text("memory.ttl_confirm", days=days))

    def _confirm_ttl(self) -> None:
        """Apply the limit once, for real: expire now and remember the choice."""
        self.apply_to_config()
        self.config.set("memory.ttl_confirmed", True)
        removed = 0
        store = self._open_store()
        if store is not None:
            store.config.set("memory.ttl_days", self.ttl_days.value())
            try:
                removed = store.apply_expiry()
            finally:
                store.close()
        self.ttl_status.setText(self.translator.text("memory.ttl_confirmed", count=removed))
        self.ttl_status.setVisible(True)
        self._refresh_ttl_pending()
        self.changed.emit()

    # ------------------------------------------------------------------ binding
    def _show_db_path(self, config: Config) -> None:
        """Show the file the store opens, and the folder it follows when none is set."""
        configured = str(config.get("memory.db_path", "") or "").strip()
        database = Path(configured).expanduser() if configured else memory_db_path()
        show_from_start(self.db_path, str(database))
        self.db_path.setToolTip(str(database))
        self.db_path_hint.setText(
            self.translator.text("memory.db_path_hint", path=str(memory_db_path()))
        )

    def load_from_config(self, config: Config) -> None:
        """Show the values of ``config`` without changing them."""
        self.config = config
        self.enabled.setChecked(bool(config.get("memory.enabled", False)))
        self.backend.setCurrentText(str(config.get("memory.backend", "sqlite") or "sqlite"))
        show_from_start(self.chroma_url, str(config.get("memory.chroma_url", "") or ""))
        env_name = str(config.get("memory.chroma_url_env", "COACH_CHROMA_URL") or "")
        self.env_hint.setText(self.translator.text("memory.env_hint", variable=env_name))
        self._show_db_path(config)
        self.embeddings.setCurrentText(str(config.get("memory.embeddings", "local") or "local"))
        self.embeddings_model.setText(str(config.get("memory.embeddings_model", "") or ""))
        self.top_k.setValue(int(config.get("memory.top_k", 5)))
        self.min_similarity.setValue(float(config.get("memory.min_similarity", 0.2)))
        self.max_entries.setValue(int(config.get("memory.max_entries", 5000)))
        self.ttl_days.setValue(int(config.get("memory.ttl_days", 0)))
        self._refresh_ttl_pending()
        self.dedupe.setChecked(bool(config.get("memory.dedupe", True)))
        self.autocapture.setChecked(bool(config.get("memory.autocapture", False)))
        self._weights = {}
        for entry in config.get("memory.weights") or []:
            name, _, value = str(entry).partition("=")
            if name.strip():
                try:
                    self._weights[name.strip()] = float(value)
                except ValueError:
                    continue
        self._set_collections([str(name) for name in (config.get("memory.collections") or [])])
        self._backend_changed(self.backend.currentText())
        self._show_weight()

    def apply_to_config(self, config: Config | None = None) -> Config:
        """Write the widget values into ``config`` and return it."""
        target = config if config is not None else self.config
        target.set("memory.enabled", self.enabled.isChecked())
        target.set("memory.backend", self.backend.currentText())
        target.set("memory.chroma_url", self.chroma_url.text().strip())
        target.set("memory.embeddings", self.embeddings.currentText())
        target.set("memory.embeddings_model", self.embeddings_model.text().strip())
        target.set("memory.top_k", self.top_k.value())
        target.set("memory.min_similarity", round(self.min_similarity.value(), 2))
        target.set("memory.max_entries", self.max_entries.value())
        target.set("memory.ttl_days", self.ttl_days.value())
        target.set("memory.dedupe", self.dedupe.isChecked())
        target.set("memory.autocapture", self.autocapture.isChecked())
        target.set("memory.collections", self.collection_names())
        weights = [
            f"{name}={self._weights[name]:g}"
            for name in self.collection_names()
            if name in self._weights and self._weights[name] != 1.0
        ]
        target.set("memory.weights", weights)
        target.require_valid()
        self.config = target
        return target


class MemoryBrowser(QWidget):
    """What the model remembered: list, search, edit, delete, export and import."""

    changed = Signal()

    def __init__(
        self,
        store: MemoryStore | None = None,
        *,
        store_factory: Callable[[], MemoryStore] | None = None,
        translator: Translator | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._store = store
        self._factory = store_factory
        self._entries: list = []
        self.translator = translator or make_translator()
        text = self.translator.text

        self.collection = QComboBox()
        self.collection.addItem(text("memory.all"))
        self.collection.addItems(COLLECTION_CHOICES)
        self.search = QLineEdit()
        self.search.setPlaceholderText(text("memory.filter"))
        self.search.setClearButtonEnabled(True)

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(
            [
                text("memory.column_when"),
                text("memory.column_collection"),
                text("memory.column_text"),
            ]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.refresh_button = QPushButton(text("common.refresh"))
        self.delete_button = QPushButton(text("common.delete_selected"))
        self.forget_button = QPushButton(text("common.delete_all"))
        self.export_button = QPushButton(text("common.export"))
        self.import_button = QPushButton(text("common.import"))
        self.refresh_button.clicked.connect(self.refresh)
        self.delete_button.clicked.connect(self.delete_selected)
        self.forget_button.clicked.connect(self.delete_all)
        self.export_button.clicked.connect(self.export_dialog)
        self.import_button.clicked.connect(self.import_dialog)

        actions = QHBoxLayout()
        for button in (
            self.refresh_button,
            self.delete_button,
            self.forget_button,
            self.export_button,
            self.import_button,
        ):
            actions.addWidget(button)
        actions.addStretch(1)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(text("memory.browser_title")))
        row = QHBoxLayout()
        row.addWidget(QLabel(text("memory.collection")))
        row.addWidget(self.collection)
        row.addWidget(self.search)
        layout.addLayout(row)
        layout.addWidget(self.table)
        layout.addLayout(actions)
        layout.addWidget(self.status)

        self.collection.currentTextChanged.connect(lambda _name: self.refresh())
        self.search.textChanged.connect(lambda _text: self.refresh())

    # ------------------------------------------------------------------ access
    def store(self) -> MemoryStore:
        """Return the store, building it from the factory on first use."""
        if self._store is None:
            if self._factory is None:
                raise MemoryError("the memory browser has no store to read")
            self._store = self._factory()
        return self._store

    def reset_store(self) -> None:
        """Drop the cached store, so the next refresh reads the configured database."""
        self._store = None

    def _selected_collection(self) -> str | None:
        name = self.collection.currentText()
        return None if name in ("", self.translator.text("memory.all")) else name

    def selected_texts(self) -> list[str]:
        """Return the text of the selected rows."""
        rows = {index.row() for index in self.table.selectedIndexes()}
        return [self._entries[row].text for row in sorted(rows) if row < len(self._entries)]

    # ----------------------------------------------------------------- actions
    def refresh(self) -> None:
        """Reload the table from the store, applying the collection and the filter."""
        try:
            store = self.store()
            entries = store.entries(self._selected_collection(), limit=500)
        except MemoryError as exc:
            self.status.setText(self.translator.text("memory.unavailable", detail=str(exc)))
            self._entries = []
            self.table.setRowCount(0)
            return
        needle = self.search.text().strip().lower()
        if needle:
            entries = [entry for entry in entries if needle in entry.text.lower()]
        self._entries = entries
        self.table.setRowCount(len(entries))
        now = store.now()
        from coachhud.memory import age_label

        for row, entry in enumerate(entries):
            self.table.setItem(row, 0, QTableWidgetItem(age_label(now - entry.updated_at)))
            self.table.setItem(row, 1, QTableWidgetItem(entry.collection))
            self.table.setItem(row, 2, QTableWidgetItem(entry.text))
        stats = store.stats()
        self.status.setText(
            self.translator.text("memory.shown", shown=len(entries), stats=stats.describe())
        )

    def delete_selected(self) -> int:
        """Delete the selected rows and refresh; return the count."""
        rows = {index.row() for index in self.table.selectedIndexes()}
        removed = 0
        for row in sorted(rows):
            if row < len(self._entries):
                removed += self.store().forget(self._entries[row].id)
        self.refresh()
        self.changed.emit()
        return removed

    def delete_all(self) -> int:
        """Delete every entry in the selected collection (or all of them)."""
        removed = self.store().forget(collection=self._selected_collection())
        self.refresh()
        self.changed.emit()
        return removed

    def export_to(self, path: str | Path) -> Path:
        """Write the export JSON to ``path`` and return it."""
        target = Path(path).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(self.store().export(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        self.status.setText(self.translator.text("memory.exported", path=str(target)))
        return target

    def import_from(self, path: str | Path) -> tuple[int, int]:
        """Merge an export file back in; return (imported, skipped)."""
        payload = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
        imported, skipped = self.store().import_(payload)
        self.refresh()
        self.changed.emit()
        return imported, skipped

    def export_dialog(self) -> None:
        """Ask for a path and export; a cancelled dialog changes nothing."""
        text = self.translator.text
        path, _filter = QFileDialog.getSaveFileName(
            self, text("memory.export_title"), "memory.json", text("common.json_filter")
        )
        if path:
            self.export_to(path)

    def import_dialog(self) -> None:
        """Ask for a path and import; a cancelled dialog changes nothing."""
        text = self.translator.text
        path, _filter = QFileDialog.getOpenFileName(
            self, text("memory.import_title"), "", text("common.json_filter")
        )
        if not path:
            return
        try:
            imported, skipped = self.import_from(path)
        except (OSError, ValueError, MemoryError) as exc:
            QMessageBox.warning(self, text("memory.import_failed"), str(exc))
            return
        self.status.setText(text("memory.imported", imported=imported, skipped=skipped))


__all__ = ["COLLECTION_CHOICES", "NOTICE", "MemoryBrowser", "MemorySettings"]
