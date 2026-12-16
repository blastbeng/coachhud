"""The probe allowlist and its consent, as controls instead of a TOML edit.

The live capture probe refuses to guess a window, and the allowlist that narrows its
candidate list is a saved setting. It used to exist only in ``config.toml``: the Window
page showed a probe button, could only ever turn the consent *on*, and never wrote it, so
the next start asked the same question while the documentation promised the page had
stored the answer. This widget makes both visible — the entries as a list the pointer can
add to and remove from, the consent as a state with a revoke that is written immediately.

It never captures, never enumerates windows and never launches anything: it holds two
configuration values, and the window saves them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from coachhud.capture.probe import clean_allowlist_entry

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Qt, Signal
    from PySide6.QtWidgets import (
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the probe settings need PySide6; install the runtime dependencies") from exc

if TYPE_CHECKING:  # pragma: no cover - typing only
    from coachhud.config import Config
    from coachhud.i18n import Translator

#: Fallbacks, so the widget is constructible in a test with no translator at all.
_FALLBACK = {
    "capture.probe_allowlist": "Probe allowlist",
    "capture.probe_allowlist_add": "Add",
    "capture.probe_allowlist_remove": "Remove selected",
    "capture.probe_allowlist_empty": "No entry: every ordinary window is offered.",
    "capture.probe_allowlist_count": "Entries that narrow the list: {count}.",
    "capture.probe_allowlist_invalid": (
        "{entry} is not a process name or a window title: write the name without a path "
        "or a wildcard."
    ),
    "capture.probe_allowlist_duplicate": "{entry} is already on the list.",
    "capture.probe_allowlist_removed": "{entry} was removed from the list.",
    "capture.probe_consent_on": "A live capture probe was confirmed on this machine.",
    "capture.probe_consent_off": "No live capture probe was confirmed on this machine yet.",
    "capture.probe_revoke": "Withdraw consent",
    "capture.probe_revoked": "The consent was withdrawn: the next probe asks again.",
}


class ProbeSettings(QWidget):
    """The allowlist of one configuration and the consent the probe needs."""

    #: Emitted after the consent flips, so the window can write it at once.
    consent_changed = Signal(bool)

    def __init__(
        self,
        config: Config | None = None,
        translator: Translator | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.translator = translator
        self.config = config
        self.list = QListWidget(self)
        self.list.setObjectName("probeAllowlist")
        self.list.setMaximumHeight(92)
        self.list.setAccessibleName(self._text("capture.probe_allowlist"))
        self.input = QLineEdit(self)
        self.input.setObjectName("probeAllowlistInput")
        self.input.setPlaceholderText(self._text("capture.probe_allowlist"))
        self.add_button = QPushButton(self._text("capture.probe_allowlist_add"), self)
        self.add_button.setObjectName("probeAllowlistAdd")
        # ``clicked`` carries a ``checked`` flag the field's contents must not be replaced by.
        self.add_button.clicked.connect(lambda: self.add_entry())
        self.remove_button = QPushButton(self._text("capture.probe_allowlist_remove"), self)
        self.remove_button.setObjectName("probeAllowlistRemove")
        self.remove_button.clicked.connect(self.remove_selected)
        self.status = QLabel(self)
        self.status.setObjectName("probeAllowlistStatus")
        self.status.setProperty("role", "muted")
        self.status.setWordWrap(True)
        self.consent = QLabel(self)
        self.consent.setObjectName("probeConsent")
        self.consent.setWordWrap(True)
        self.revoke_button = QPushButton(self._text("capture.probe_revoke"), self)
        self.revoke_button.setObjectName("probeRevoke")
        self.revoke_button.clicked.connect(self.revoke_consent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.list)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.input, 1)
        row.addWidget(self.add_button, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.remove_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(row)
        layout.addWidget(self.status)
        consent_row = QHBoxLayout()
        consent_row.setSpacing(8)
        consent_row.addWidget(self.consent, 1)
        consent_row.addWidget(self.revoke_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(consent_row)
        if config is not None:
            self.load_from_config(config)

    # ------------------------------------------------------------------ state
    def entries(self) -> tuple[str, ...]:
        """Return the allowlist entries this page holds, in the order added."""
        return tuple(self.list.item(row).text() for row in range(self.list.count()))

    def add_entry(self, text: str | None = None) -> str:
        """Add one entry from the field; return it, or an empty string when refused."""
        raw = self.input.text() if text is None else text
        value, problem = clean_allowlist_entry(raw)
        if problem:
            self.status.setText(self._text("capture.probe_allowlist_invalid", entry=raw.strip()))
            return ""
        existing = {entry.casefold() for entry in self.entries()}
        if value.casefold() in existing:
            self.status.setText(self._text("capture.probe_allowlist_duplicate", entry=value))
            return ""
        self.list.addItem(QListWidgetItem(value))
        self.input.clear()
        self._paint_status()
        return value

    def remove_selected(self) -> str:
        """Remove the selected entry; return it, or an empty string when nothing was chosen."""
        row = self.list.currentRow()
        if row < 0:
            self.status.setText(self._text("capture.probe_allowlist_empty"))
            return ""
        item = self.list.takeItem(row)
        removed = item.text()
        self._paint_status()
        self.status.setText(self._text("capture.probe_allowlist_removed", entry=removed))
        return removed

    def revoke_consent(self) -> bool:
        """Withdraw the saved consent and say so; return whether it was granted before."""
        granted = bool(self.config.get("capture.probe_consent", False)) if self.config else False
        if self.config is not None:
            self.config.set("capture.probe_consent", False)
        self._paint_consent()
        if granted:
            self.status.setText(self._text("capture.probe_revoked"))
        self.consent_changed.emit(False)
        return granted

    # -------------------------------------------------------------- config io
    def load_from_config(self, config: Config) -> None:
        """Read the allowlist and the consent the configuration holds."""
        self.config = config
        entries = [str(entry) for entry in (config.get("capture.probe_allowlist", []) or [])]
        self.list.clear()
        for entry in entries:
            cleaned, problem = clean_allowlist_entry(entry)
            if not problem:
                self.list.addItem(QListWidgetItem(cleaned))
        self._paint_status()
        self._paint_consent()

    def apply_to_config(self, config: Config | None = None) -> Config:
        """Write the allowlist back, in the order the page shows it."""
        target = config if config is not None else self.config
        if target is None:  # pragma: no cover - the window always passes one
            raise ValueError("no configuration to write the probe allowlist into")
        target.set("capture.probe_allowlist", list(self.entries()))
        self.config = target
        return target

    # ----------------------------------------------------------------- paint
    def _paint_status(self) -> None:
        entries = self.entries()
        if not entries:
            self.status.setText(self._text("capture.probe_allowlist_empty"))
            return
        self.status.setText(self._text("capture.probe_allowlist_count", count=len(entries)))

    def _paint_consent(self) -> None:
        granted = bool(self.config.get("capture.probe_consent", False)) if self.config else False
        self.consent.setText(
            self._text("capture.probe_consent_on" if granted else "capture.probe_consent_off")
        )
        self.revoke_button.setEnabled(granted)

    def _text(self, key: str, **values: Any) -> str:
        if self.translator is not None:
            return self.translator.text(key, **values)
        template = _FALLBACK.get(key, key)
        return template.format(**values) if values else template


__all__ = ["ProbeSettings"]
