"""Provider picker: choose a provider from the catalog and see what it can do.

This is a first-class screen, not a text field. Providers are grouped by tier,
the search box filters by id, label or family, and the detail pane states the
auth method, endpoint and capabilities. When the chosen model reports
``vision = no`` the pane says why it cannot be used and :meth:`apply_to_config`
writes nothing: vision is required in this product, so the entry is listed with
its reason and never activated.
"""

from __future__ import annotations

from coachhud.catalog import ProviderSpec, specs
from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator
from coachhud.ui.provider_info import VISION_BLOCKED_KEY, vision_blocked

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Qt, Signal
    from PySide6.QtWidgets import (
        QAbstractItemView,
        QDialog,
        QDialogButtonBox,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QLineEdit,
        QTreeWidget,
        QTreeWidgetItem,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "the provider picker needs PySide6; install the runtime dependencies"
    ) from exc

PROVIDER_ROLE = Qt.ItemDataRole.UserRole


class ProviderPicker(QDialog):
    """A catalog-driven provider selection dialog."""

    provider_selected = Signal(str)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        catalog: list[ProviderSpec] | None = None,
        buttons: bool = True,
        translator: Translator | None = None,
    ):
        super().__init__(parent)
        self.translator = translator or make_translator()
        text = self.translator.text
        if not buttons:
            # Embedded in a tab: behave as a plain child widget, not as a dialog.
            self.setWindowFlags(Qt.WindowType.Widget)
        else:
            self.setWindowTitle(text("picker.provider_title"))
        self.resize(760, 520)
        self._catalog = catalog if catalog is not None else list(specs())
        self._specs = {spec.id: spec for spec in self._catalog}

        self.search = QLineEdit(self)
        self.search.setPlaceholderText(text("picker.provider_filter"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)

        self.tree = QTreeWidget(self)
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(
            [
                text("picker.col_provider"),
                text("picker.col_id"),
                text("picker.col_vision"),
                text("picker.col_embeddings"),
            ]
        )
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setUniformRowHeights(True)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)

        self.title = QLabel(self)
        self.title.setWordWrap(True)
        self.details = QLabel(self)
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.notice = QLabel(self)
        self.notice.setWordWrap(True)
        self.notice.hide()

        self.buttons = QDialogButtonBox(self)
        self.buttons.addButton(QDialogButtonBox.StandardButton.Ok)
        self.buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.buttons.setVisible(buttons)

        # The side pane is its own widget so an embedding page can hide it as a
        # whole; hiding each label would leave an empty column behind.
        self.side = QWidget(self)
        right = QVBoxLayout(self.side)
        right.setContentsMargins(0, 0, 0, 0)
        right.addWidget(self.title)
        right.addWidget(self.details)
        right.addWidget(self.notice)
        right.addStretch(1)

        body = QHBoxLayout()
        body.addWidget(self.tree, 3)
        body.addWidget(self.side, 2)

        layout = QVBoxLayout(self)
        layout.addWidget(self.search)
        layout.addLayout(body, 1)
        layout.addWidget(self.buttons)

        self.tree.currentItemChanged.connect(self._on_current_changed)
        self._populate()
        self._select_first()

    # ------------------------------------------------------------------ build
    def _populate(self) -> None:
        self.tree.clear()
        roots: dict[str, QTreeWidgetItem] = {}
        for tier in ("A", "B", "C"):
            entries = [spec for spec in self._catalog if spec.tier == tier]
            if not entries:
                continue
            label = self.translator.text(f"picker.tier_{tier.lower()}")
            root = QTreeWidgetItem(self.tree, [label, "", "", ""])
            root.setFirstColumnSpanned(True)
            root.setFlags(root.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            roots[tier] = root
            for spec in entries:
                child = QTreeWidgetItem(
                    root,
                    [spec.label, spec.id, spec.vision, spec.embeddings],
                )
                child.setData(0, PROVIDER_ROLE, spec.id)
        self.tree.expandAll()

    def _select_first(self) -> None:
        for index in range(self.tree.topLevelItemCount()):
            root = self.tree.topLevelItem(index)
            if root is not None and root.childCount():
                self.tree.setCurrentItem(root.child(0))
                return

    # --------------------------------------------------------------- behaviour
    def _apply_filter(self, text: str) -> None:
        needle = text.strip().lower()
        for index in range(self.tree.topLevelItemCount()):
            root = self.tree.topLevelItem(index)
            if root is None:
                continue
            visible_children = 0
            for child_index in range(root.childCount()):
                child = root.child(child_index)
                spec = self._specs.get(str(child.data(0, PROVIDER_ROLE)))
                haystack = " ".join(
                    [child.text(0), child.text(1), spec.family if spec else ""]
                ).lower()
                matches = not needle or needle in haystack
                child.setHidden(not matches)
                visible_children += int(matches)
            root.setHidden(visible_children == 0)

    def _on_current_changed(self, current: QTreeWidgetItem | None) -> None:
        spec = self.selected_spec()
        if current is None or spec is None:
            return
        text = self.translator.text
        self.title.setText(f"<b>{spec.label}</b>")
        self.details.setText(
            text(
                "picker.details",
                id=spec.id,
                family=spec.family,
                tier=spec.tier,
                auth=spec.auth,
                url=spec.base_url or text("picker.built_from_region"),
                vision=spec.vision,
                streaming=spec.streaming,
                embeddings=spec.embeddings,
                model=spec.default_model,
            )
        )
        notice = text(VISION_BLOCKED_KEY) if vision_blocked(spec) else ""
        self.notice.setText(notice)
        self.notice.setVisible(bool(notice))
        self.provider_selected.emit(spec.id)

    def text_only_selected(self) -> bool:
        """Return True when the entry under the cursor cannot be activated."""
        spec = self.selected_spec()
        return spec is not None and vision_blocked(spec)

    def selected_spec(self) -> ProviderSpec | None:
        """Return the catalog entry under the cursor, if any."""
        item = self.tree.currentItem()
        if item is None:
            return None
        provider_id = item.data(0, PROVIDER_ROLE)
        return self._specs.get(str(provider_id)) if provider_id else None

    def select(self, provider_id: str) -> bool:
        """Select a provider by id; return False when it is not in the catalog."""
        for index in range(self.tree.topLevelItemCount()):
            root = self.tree.topLevelItem(index)
            if root is None:
                continue
            for child_index in range(root.childCount()):
                child = root.child(child_index)
                if child.data(0, PROVIDER_ROLE) == provider_id:
                    self.tree.setCurrentItem(child)
                    self.tree.scrollToItem(child, QAbstractItemView.ScrollHint.PositionAtCenter)
                    return True
        return False

    def apply_to_config(self, config) -> bool:
        """Write the selection into a configuration object.

        Returns False, having written nothing, when the entry cannot see the screen: a
        text-only model is listed with its reason, never made the coach.
        """
        spec = self.selected_spec()
        if spec is None:
            return False
        if vision_blocked(spec):
            return False
        config.set("provider.id", spec.id)
        # Leave the model empty so the catalog default is used, unless the
        # current model is still valid for this provider.
        if str(config.get("provider.model", "") or "") not in spec.model_ids():
            config.set("provider.model", "")
        if spec.api_key_env:
            config.set("provider.api_key_env", spec.api_key_env)
        # The catalog states the capability, so the form never shows a stale guess.
        config.set("provider.vision", spec.vision)
        return True


__all__ = ["ProviderPicker"]
