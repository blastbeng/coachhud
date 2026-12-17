"""What the coach learned: the facts of this game and this session, in the open.

A learned fact is the one thing an answer is checked against, so it cannot live only in
a database the player never sees. This panel lists every fact the prompt currently
carries — the statement, its source (``user-corrected`` or ``observed-by-app``), its
scope and its age — and lets the player change the value, forget one fact, forget a
whole scope, and export or import the whole set.

It reads the store only when it is refreshed, and a store that cannot open is a line in
the status text: the coach keeps answering with fewer facts, and nothing here becomes a
crash.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator
from coachhud.memory import FactError, FactStore, age_label
from coachhud.memory.facts import SCOPE_SESSION

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Signal
    from PySide6.QtWidgets import (
        QComboBox,
        QFileDialog,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMessageBox,
        QPushButton,
        QTableWidget,
        QTableWidgetItem,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the learned panel needs PySide6; install the runtime dependencies") from exc


class LearnedPanel(QWidget):
    """List, edit, forget, export and import the facts the coach carries."""

    #: Emitted after the facts changed, so the window can refresh what it shows.
    changed = Signal()

    def __init__(
        self,
        translator: Translator | None = None,
        *,
        store: FactStore | None = None,
        store_factory: Callable[[], FactStore] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.translator = translator or make_translator("en")
        self._store = store
        self._factory = store_factory
        self._facts: list = []
        self.setObjectName("learnedPanel")
        text = self.translator.text

        title = QLabel(text("coach.learning.panel_title"), self)
        title.setObjectName("cardTitle")
        hint = QLabel(text("coach.learning.panel_hint"), self)
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)

        self.search = QLineEdit(self)
        self.search.setObjectName("learnedSearch")
        self.search.setPlaceholderText(text("coach.learning.filter"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _text: self.refresh())

        self.scope = QComboBox(self)
        self.scope.setObjectName("learnedScope")
        self.scope.addItem(text("coach.learning.scope_all"), "")
        self.scope.addItem(text("coach.learning.scope_game"), "game")
        self.scope.addItem(text("coach.learning.scope_session"), "session")
        self.scope.currentIndexChanged.connect(lambda _index: self.refresh())

        self.table = QTableWidget(0, 4, self)
        self.table.setObjectName("learnedTable")
        self.table.setHorizontalHeaderLabels(
            [
                text("coach.learning.column_fact"),
                text("coach.learning.column_source"),
                text("coach.learning.column_scope"),
                text("coach.learning.column_age"),
            ]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setMinimumHeight(160)
        self.table.currentCellChanged.connect(lambda *_args: self.show_selected())

        self.value = QLineEdit(self)
        self.value.setObjectName("learnedValue")
        self.value.setAccessibleName(text("coach.learning.save"))
        self.save_button = QPushButton(text("coach.learning.save"), self)
        self.save_button.setObjectName("learnedSave")
        self.save_button.clicked.connect(self.save_value)

        edit_row = QHBoxLayout()
        edit_row.addWidget(QLabel(text("coach.learning.column_fact"), self))
        edit_row.addWidget(self.value, 1)
        edit_row.addWidget(self.save_button)

        self.remember_button = QPushButton(text("coach.learning.remember_game"), self)
        self.remember_button.setObjectName("learnedRemember")
        self.remember_button.clicked.connect(self.remember_selected)
        edit_row.addWidget(self.remember_button)

        self.forget_button = QPushButton(text("common.delete_selected"), self)
        self.forget_button.setObjectName("learnedForgetSelected")
        self.forget_button.clicked.connect(self.forget_selected)
        self.forget_session_button = QPushButton(text("coach.learning.scope_session"), self)
        self.forget_session_button.setObjectName("learnedForgetSession")
        self.forget_session_button.setToolTip(text("coach.learning.forget_scope"))
        self.forget_session_button.clicked.connect(lambda: self.forget_scope("session"))
        self.forget_game_button = QPushButton(text("coach.learning.scope_game"), self)
        self.forget_game_button.setObjectName("learnedForgetGame")
        self.forget_game_button.setToolTip(text("coach.learning.forget_scope"))
        self.forget_game_button.clicked.connect(lambda: self.forget_scope("game"))
        self.refresh_button = QPushButton(text("common.refresh"), self)
        self.refresh_button.setObjectName("learnedRefresh")
        self.refresh_button.clicked.connect(self.refresh)
        self.export_button = QPushButton(text("common.export"), self)
        self.export_button.setObjectName("learnedExport")
        self.export_button.clicked.connect(self.export_dialog)
        self.import_button = QPushButton(text("common.import"), self)
        self.import_button.setObjectName("learnedImport")
        self.import_button.clicked.connect(self.import_dialog)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(self.forget_button)
        actions.addWidget(self.forget_session_button)
        actions.addWidget(self.forget_game_button)
        actions.addWidget(self.refresh_button)
        actions.addWidget(self.export_button)
        actions.addWidget(self.import_button)
        actions.addStretch(1)

        self.status = QLabel(self)
        self.status.setObjectName("learnedStatus")
        self.status.setProperty("role", "muted")
        self.status.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(title)
        layout.addWidget(hint)
        filters = QHBoxLayout()
        filters.addWidget(self.scope)
        filters.addWidget(self.search, 1)
        layout.addLayout(filters)
        layout.addWidget(self.table)
        layout.addLayout(edit_row)
        layout.addLayout(actions)
        layout.addWidget(self.status)

    # ------------------------------------------------------------------- store
    def store(self) -> FactStore:
        """Return the fact store, building it from the factory on first use."""
        if self._store is None:
            if self._factory is None:
                raise FactError("the learned panel has no store to read")
            self._store = self._factory()
        return self._store

    def reset_store(self) -> None:
        """Drop the cached store, so the next refresh reads the configured facts."""
        if self._store is not None:
            self._store.close()
        self._store = None

    # ------------------------------------------------------------------- reads
    def _selected_scope(self) -> str | None:
        value = str(self.scope.currentData() or "")
        return value or None

    def selected_fact(self):
        """Return the fact under the cursor, or ``None``."""
        row = self.table.currentRow()
        if 0 <= row < len(self._facts):
            return self._facts[row]
        return None

    def refresh(self) -> None:
        """Reload the table from the store, applying the scope filter and the search."""
        text = self.translator.text
        try:
            store = self.store()
            facts = store.facts(scope=self._selected_scope(), limit=500)
            now = store.now()
        except (FactError, OSError) as exc:
            self.status.setText(text("coach.learning.unavailable", detail=str(exc)))
            self._facts = []
            self.table.setRowCount(0)
            return
        needle = self.search.text().strip().lower()
        if needle:
            facts = [
                fact
                for fact in facts
                if needle in f"{fact.key} {fact.value} {fact.evidence}".lower()
            ]
        self._facts = facts
        self.table.setRowCount(len(facts))
        for row, fact in enumerate(facts):
            self.table.setItem(row, 0, QTableWidgetItem(f"{fact.key} = {fact.value}"))
            self.table.setItem(row, 1, QTableWidgetItem(fact.source))
            self.table.setItem(row, 2, QTableWidgetItem(fact.scope))
            self.table.setItem(row, 3, QTableWidgetItem(age_label(now - fact.updated_at)))
        self.status.setText(text("coach.learning.shown", shown=len(facts), stats=store.describe()))
        if not facts and not needle:
            self.status.setText(text("coach.learning.empty"))
        self.show_selected()

    def show_selected(self) -> str:
        """Put the selected fact's value in the editor and return it."""
        fact = self.selected_fact()
        self.value.setText(fact.value if fact is not None else "")
        self.value.setEnabled(fact is not None)
        self.save_button.setEnabled(fact is not None)
        self.remember_button.setEnabled(fact is not None and fact.scope == SCOPE_SESSION)
        self.forget_button.setEnabled(fact is not None)
        return self.value.text()

    # ----------------------------------------------------------------- actions
    def save_value(self) -> str:
        """Store the edited value against the selected fact and refresh the table."""
        text = self.translator.text
        fact = self.selected_fact()
        if fact is None:
            self.status.setText(text("coach.learning.no_selection"))
            return ""
        value = self.value.text().strip()
        if not value:
            self.status.setText(text("coach.learning.no_selection"))
            return ""
        try:
            store = self.store()
            updated = store.learn(
                fact.key,
                value,
                scope=fact.scope,
                source=fact.source,
                evidence=fact.evidence,
                weight=fact.weight,
            )
        except (FactError, OSError) as exc:
            self.status.setText(text("coach.learning.unavailable", detail=str(exc)))
            return ""
        self.refresh()
        self.changed.emit()
        message = text("coach.learning.saved", key=fact.key, value=value)
        self.status.setText(message)
        return message if updated is not None else ""

    def remember_selected(self) -> str:
        """Promote the selected session fact to this game and refresh the table."""
        text = self.translator.text
        fact = self.selected_fact()
        if fact is None or fact.scope != SCOPE_SESSION:
            self.status.setText(text("coach.learning.no_selection"))
            return ""
        try:
            promoted = self.store().promote(fact.id)
        except (FactError, OSError) as exc:
            self.status.setText(text("coach.learning.unavailable", detail=str(exc)))
            return ""
        if promoted is None:
            self.status.setText(text("coach.learning.no_selection"))
            return ""
        self.refresh()
        self.changed.emit()
        message = text("coach.learning.promoted", key=promoted.key, value=promoted.value)
        self.status.setText(message)
        return message

    def forget_selected(self) -> int:
        """Forget the selected fact and return how many went away."""
        fact = self.selected_fact()
        if fact is None:
            self.status.setText(self.translator.text("coach.learning.no_selection"))
            return 0
        return self._forget(lambda store: store.forget(fact.id))

    def forget_scope(self, scope: str) -> int:
        """Forget every fact of one scope and return how many went away."""
        return self._forget(lambda store: store.forget(scope=scope))

    def _forget(self, action: Callable[[FactStore], int]) -> int:
        try:
            removed = action(self.store())
        except (FactError, OSError) as exc:
            self.status.setText(self.translator.text("coach.learning.unavailable", detail=str(exc)))
            return 0
        self.refresh()
        self.changed.emit()
        self.status.setText(self.translator.text("coach.learning.forgotten", count=removed))
        return removed

    def export_to(self, path: str | Path) -> Path:
        """Write the export JSON to ``path`` and return it."""
        target = Path(path).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = self.store().export()
        target.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        self.status.setText(self.translator.text("memory.exported", path=str(target)))
        return target

    def import_from(self, path: str | Path) -> tuple[int, int]:
        """Merge an export file back in and return ``(imported, skipped)``."""
        payload = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
        imported, skipped = self.store().import_(payload)
        self.refresh()
        self.changed.emit()
        return imported, skipped

    def export_dialog(self) -> None:
        """Ask for a path and export; a cancelled dialog changes nothing."""
        path, _filter = QFileDialog.getSaveFileName(
            self,
            self.translator.text("coach.learning.panel_title"),
            "learned.json",
            self.translator.text("common.json_filter"),
        )
        if path:
            self.export_to(path)

    def import_dialog(self) -> None:
        """Ask for a path and import; a cancelled dialog changes nothing."""
        path, _filter = QFileDialog.getOpenFileName(
            self,
            self.translator.text("coach.learning.panel_title"),
            "",
            self.translator.text("common.json_filter"),
        )
        if not path:
            return
        try:
            imported, skipped = self.import_from(path)
        except (OSError, ValueError, FactError) as exc:
            QMessageBox.warning(self, self.translator.text("memory.import_failed"), str(exc))
            return
        self.status.setText(
            self.translator.text("memory.imported", imported=imported, skipped=skipped)
        )


__all__ = ["LearnedPanel"]
