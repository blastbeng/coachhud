"""The profiles screen: which game you are playing, and whether it is online.

A profile is the small layer the fair-play rules hang off — a game name, a play context, a
prompt override and a search mode — so it needs a screen that makes the online flag
deliberate and the switch one click. The list is the configuration: creating, renaming and
removing edit the in-memory tree and the window's normal save writes it, exactly like every
other page.

Switching is different on purpose. It emits :attr:`ProfilesPage.switchRequested` instead of
editing the tree, because the window has to re-apply the whole configuration, persist it and
refresh the pages that read the profile layer. The confirmation for an online profile lives
there too, so the status-bar switcher and this screen ask the same question.

The widget touches no display and no process: a test drives it with synthesized events and
reads the configuration back.
"""

from __future__ import annotations

from collections.abc import Callable

from coachhud.config import Config
from coachhud.config.schema import PROFILE_CONTEXTS
from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator
from coachhud.profiles import (
    Profile,
    ProfileError,
    create,
    remove,
    rename,
    set_answer_language,
    set_context,
    set_game,
    summaries,
)

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Signal
    from PySide6.QtWidgets import (
        QAbstractItemView,
        QComboBox,
        QFrame,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QLineEdit,
        QPushButton,
        QTableWidget,
        QTableWidgetItem,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "the profiles screen needs PySide6; install the runtime dependencies"
    ) from exc


class ProfilesPage(QWidget):
    """List, create, rename, remove and switch the game profiles of this configuration."""

    changed = Signal()
    switchRequested = Signal(str)
    #: Emitted with (old key, new key) after a rename, so the window can move the
    #: knowledge that is keyed by the profile id instead of orphaning it.
    renamed = Signal(str, str)

    def __init__(
        self,
        config: Config | None = None,
        *,
        translator: Translator | None = None,
        confirm: Callable[[str, str], bool] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config or Config.defaults()
        self.translator = translator or make_translator(self.config.get("app.language", "en"))
        self._confirm = confirm or self._ask
        text = self.translator.text

        self.list = QTableWidget(self)
        self.list.setObjectName("profilesList")
        self.list.setColumnCount(3)
        self.list.setHorizontalHeaderLabels(
            [
                text("profiles.column_name"),
                text("profiles.column_context"),
                text("profiles.column_state"),
            ]
        )
        self.list.verticalHeader().setVisible(False)
        self.list.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        # Every column shares the table instead of hugging its content. A content-sized
        # column is measured through the delegate's size hint, which leaves no room for the
        # padding this theme draws inside a cell: on a real Windows desktop the context then
        # rendered as `Single-…` while the hint said the text fitted. A share of the width
        # leaves hundreds of pixels of slack, at any font, DPI or language.
        for column in range(3):
            self.list.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeMode.Stretch
            )
        self.list.setMinimumHeight(160)
        self.list.setAccessibleName(text("profiles.column_name"))
        self.list.itemSelectionChanged.connect(self._on_selected)

        # --- the fields of the selected profile -----------------------------------
        self.game_edit = QLineEdit(self)
        self.game_edit.setClearButtonEnabled(True)
        self.game_edit.setAccessibleName(text("profiles.game"))
        self.game_edit.textEdited.connect(self._on_game_edited)

        self.context_box = QComboBox(self)
        self.context_box.setAccessibleName(text("profiles.context"))
        for context in PROFILE_CONTEXTS:
            self.context_box.addItem(text(f"profiles.context.{context}"), context)
        self.context_box.activated.connect(self._on_context_chosen)

        self.answer_edit = QLineEdit(self)
        self.answer_edit.setClearButtonEnabled(True)
        self.answer_edit.setPlaceholderText(text("profiles.answer_language_placeholder"))
        self.answer_edit.setAccessibleName(text("profiles.answer_language"))
        self.answer_edit.textEdited.connect(self._on_answer_edited)

        self.warning = QLabel(self)
        self.warning.setWordWrap(True)
        self.warning.setProperty("role", "warning")
        self.warning.setVisible(False)

        details = QFrame(self)
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.setSpacing(8)
        game_row = QHBoxLayout()
        game_row.setSpacing(8)
        game_row.addWidget(self._label("profiles.game"))
        game_row.addWidget(self.game_edit, 1)
        context_row = QHBoxLayout()
        context_row.setSpacing(8)
        context_row.addWidget(self._label("profiles.context"))
        context_row.addWidget(self.context_box, 0)
        context_row.addStretch(1)
        answer_row = QHBoxLayout()
        answer_row.setSpacing(8)
        answer_row.addWidget(self._label("profiles.answer_language"))
        answer_row.addWidget(self.answer_edit, 1)
        details_layout.addLayout(game_row)
        details_layout.addLayout(context_row)
        details_layout.addLayout(answer_row)
        details_layout.addWidget(self.warning)

        self.use_button = QPushButton(text("profiles.use"), self)
        self.use_button.setProperty("variant", "primary")
        self.use_button.clicked.connect(self.use_selected)
        self.remove_button = QPushButton(text("profiles.remove"), self)
        self.remove_button.setProperty("variant", "ghost")
        self.remove_button.clicked.connect(self.remove_selected)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(self.use_button)
        actions.addWidget(self.remove_button)
        actions.addStretch(1)

        # --- a new profile ---------------------------------------------------------
        self.name_edit = QLineEdit(self)
        self.name_edit.setClearButtonEnabled(True)
        self.name_edit.setPlaceholderText(text("profiles.new_name"))
        self.name_edit.setAccessibleName(text("profiles.new_name"))
        self.create_button = QPushButton(text("profiles.create"), self)
        self.create_button.clicked.connect(self.create_profile)
        new_row = QHBoxLayout()
        new_row.setSpacing(8)
        new_row.addWidget(self.name_edit, 1)
        new_row.addWidget(self.create_button)

        # --- renaming the selected profile ----------------------------------------
        self.rename_edit = QLineEdit(self)
        self.rename_edit.setClearButtonEnabled(True)
        self.rename_edit.setPlaceholderText(text("profiles.rename_hint"))
        self.rename_edit.setAccessibleName(text("profiles.rename_hint"))
        self.rename_button = QPushButton(text("profiles.rename"), self)
        self.rename_button.setProperty("variant", "ghost")
        self.rename_button.clicked.connect(self.rename_selected)
        rename_row = QHBoxLayout()
        rename_row.setSpacing(8)
        rename_row.addWidget(self.rename_edit, 1)
        rename_row.addWidget(self.rename_button)

        self.status = QLabel(self)
        self.status.setWordWrap(True)
        self.status.setProperty("role", "muted")

        heading = QLabel(text("profiles.title"), self)
        heading.setObjectName("cardTitle")
        lead = QLabel(text("profiles.lead"), self)
        lead.setWordWrap(True)
        lead.setProperty("role", "muted")

        card = QFrame(self)
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 14, 16, 14)
        card_layout.setSpacing(10)
        card_layout.addWidget(heading)
        card_layout.addWidget(lead)
        card_layout.addWidget(self.list)
        card_layout.addWidget(details)
        card_layout.addLayout(actions)
        card_layout.addWidget(self._label("profiles.create_title"))
        card_layout.addLayout(new_row)
        card_layout.addLayout(rename_row)
        card_layout.addWidget(self.status)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        layout.addWidget(card)
        layout.addStretch(1)

        self.refresh()

    # ------------------------------------------------------------------ helpers
    def _label(self, key: str) -> QLabel:
        label = QLabel(self.translator.text(key), self)
        label.setProperty("role", "muted")
        return label

    def _ask(self, title: str, body: str) -> bool:  # pragma: no cover - a modal in the gate
        from PySide6.QtWidgets import QMessageBox

        answer = QMessageBox.question(
            self,
            title,
            body,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def rows(self) -> tuple[Profile, ...]:
        """Return the profiles the list is showing."""
        return summaries(self.config)

    def selected(self) -> Profile | None:
        """Return the profile in the selected row, or None when nothing is selected."""
        row = self.list.currentRow()
        rows = self.rows()
        if 0 <= row < len(rows) and self.list.selectionModel().hasSelection():
            return rows[row]
        return None

    def _select(self, name: str) -> bool:
        for row, profile in enumerate(self.rows()):
            if profile.name == name:
                self.list.selectRow(row)
                return True
        return False

    # ------------------------------------------------------------------- render
    def refresh(self, select: str = "") -> tuple[Profile, ...]:
        """Rebuild the list from the configuration and select one row."""
        rows = self.rows()
        self.list.blockSignals(True)
        self.list.setRowCount(len(rows))
        for index, profile in enumerate(rows):
            name = QTableWidgetItem(f"{profile.label}  ({profile.name})")
            context = QTableWidgetItem(self.translator.text(f"profiles.context.{profile.context}"))
            state = QTableWidgetItem(
                self.translator.text(
                    "profiles.state_active" if profile.active else "profiles.state_idle"
                )
            )
            for column, item in enumerate((name, context, state)):
                # A share of the width is generous but finite: the tooltip keeps a long name
                # readable instead of letting the column decide how much of it survives.
                item.setToolTip(item.text())
                self.list.setItem(index, column, item)
        self.list.blockSignals(False)
        wanted = select or (rows[0].name if rows else "")
        if wanted:
            self._select(wanted)
        self._on_selected()
        return rows

    def _on_selected(self) -> None:
        profile = self.selected()
        for widget in (
            self.game_edit,
            self.context_box,
            self.answer_edit,
            self.use_button,
            self.remove_button,
            self.rename_edit,
            self.rename_button,
        ):
            widget.setEnabled(profile is not None)
        if profile is None:
            self.game_edit.clear()
            self.answer_edit.clear()
            self.warning.setVisible(False)
            return
        self.game_edit.setText(profile.game)
        self.context_box.setCurrentIndex(max(0, self.context_box.findData(profile.context)))
        self.answer_edit.setText(profile.answer_language)
        self.use_button.setEnabled(not profile.active)
        self.rename_edit.clear()
        self.rename_edit.setPlaceholderText(profile.name)
        self.warning.setText(self.translator.text("profiles.online_warning", name=profile.name))
        self.warning.setVisible(profile.online)

    # ------------------------------------------------------------------ actions
    def create_profile(self) -> str:
        """Create the profile named in the field; return its name or an empty string."""
        try:
            profile = create(
                self.config,
                self.name_edit.text(),
                game="",
                context=str(self.context_box.currentData() or "singleplayer"),
            )
        except ProfileError as exc:
            self.status.setText(self.translator.text("profiles.failed", detail=str(exc)))
            return ""
        self.name_edit.clear()
        self.refresh(select=profile.name)
        self.status.setText(self.translator.text("profiles.created", name=profile.name))
        self.changed.emit()
        return profile.name

    def rename_selected(self) -> str:
        """Rename the selected profile; return the new name or an empty string."""
        profile = self.selected()
        wanted = self.rename_edit.text().strip()
        if profile is None or not wanted:
            return ""
        try:
            moved = rename(self.config, profile.name, wanted)
        except ProfileError as exc:
            self.status.setText(self.translator.text("profiles.failed", detail=str(exc)))
            return ""
        self.refresh(select=moved.name)
        self.status.setText(
            self.translator.text("profiles.renamed", old=profile.name, new=moved.name)
        )
        self.renamed.emit(profile.name, moved.name)
        self.changed.emit()
        return moved.name

    def remove_selected(self) -> bool:
        """Remove the selected profile after a confirmation; return whether it went."""
        profile = self.selected()
        if profile is None:
            return False
        if not self._confirm(
            self.translator.text("profiles.confirm_remove_title"),
            self.translator.text("profiles.confirm_remove_body", name=profile.name),
        ):
            return False
        try:
            remove(self.config, profile.name)
        except ProfileError as exc:
            self.status.setText(self.translator.text("profiles.failed", detail=str(exc)))
            return False
        self.refresh()
        self.status.setText(self.translator.text("profiles.removed", name=profile.name))
        self.changed.emit()
        return True

    def use_selected(self) -> str:
        """Ask the window to make the selected profile active; return its name."""
        profile = self.selected()
        if profile is None:
            return ""
        self.switchRequested.emit(profile.name)
        return profile.name

    def _on_game_edited(self, text: str) -> None:
        profile = self.selected()
        if profile is None:
            return
        try:
            set_game(self.config, profile.name, text)
        except ProfileError as exc:  # pragma: no cover - the row came from the tree
            self.status.setText(self.translator.text("profiles.failed", detail=str(exc)))
            return
        self.changed.emit()

    def _on_answer_edited(self, text: str) -> None:
        profile = self.selected()
        if profile is None:
            return
        try:
            set_answer_language(self.config, profile.name, text)
        except ProfileError as exc:  # pragma: no cover - the row came from the tree
            self.status.setText(self.translator.text("profiles.failed", detail=str(exc)))
            return
        self.changed.emit()

    def _on_context_chosen(self, _index: int) -> None:
        profile = self.selected()
        if profile is None:
            return
        context = str(self.context_box.currentData() or "singleplayer")
        if context == "online" and not self._confirm(
            self.translator.text("profiles.confirm_online_title"),
            self.translator.text("profiles.confirm_online_body", name=profile.name),
        ):
            self.context_box.setCurrentIndex(max(0, self.context_box.findData(profile.context)))
            return
        try:
            set_context(self.config, profile.name, context)
        except ProfileError as exc:  # pragma: no cover - the combo only holds real values
            self.status.setText(self.translator.text("profiles.failed", detail=str(exc)))
            return
        self.refresh(select=profile.name)
        self.status.setText(
            self.translator.text(
                "profiles.context_set",
                name=profile.name,
                context=self.translator.text(f"profiles.context.{context}"),
            )
        )
        self.changed.emit()

    # ------------------------------------------------------------------ binding
    def apply_to_config(self, config: Config | None = None) -> Config:
        """Flush the typed game name of the selected row into ``config`` and return it."""
        target = config if config is not None else self.config
        self.config = target
        profile = self.selected()
        if profile is not None:
            set_game(target, profile.name, self.game_edit.text())
            set_answer_language(target, profile.name, self.answer_edit.text())
        return target


__all__ = ["ProfilesPage"]
