"""The settings surface: a navigation list on the left, one page on the right.

A window with every tab at the top is a wall: everything is always there and none of it
is findable. This dialog is the same screens, grouped into five readable sections from
:mod:`coachhud.ui.sections` and opened from one button, so the daily window stays about
the attached window and the next question.

The dialog owns no state. The pages are the very widgets the window builds, the save goes
through the window's own ``save()``, and the status line below the list is the same
sentence the window would show. That keeps one source of truth for every field.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator
from coachhud.ui.sections import SECTION_GROUPS, SECTION_KEYS

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Qt, Signal
    from PySide6.QtWidgets import (
        QDialog,
        QFrame,
        QHBoxLayout,
        QLabel,
        QListWidget,
        QListWidgetItem,
        QPushButton,
        QScrollArea,
        QStackedWidget,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "the settings dialog needs PySide6; install the runtime dependencies"
    ) from exc

ROLE = Qt.ItemDataRole.UserRole

#: The smallest the dialog may get when its pages are narrower than this. Below the width a
#: page asks for, the page scrolls sideways instead of showing its controls, and a minimum
#: the content does not fit is not a minimum: it is a window that truncates itself.
MIN_WIDTH = 760
#: And the widest, so the dialog still fits a 1024-wide laptop screen in a language whose
#: labels are half again as long as the English ones. Past this the page scrolls sideways,
#: which a wide monospace editor needs anyway, instead of the window outgrowing the screen.
MAX_WIDTH = 1000
MIN_HEIGHT = 520
#: Room for the page's own vertical scroll bar, which eats into the viewport it needs.
SCROLLBAR_ALLOWANCE = 20


class SettingsDialog(QDialog):
    """The five groups and thirteen pages of the configuration, in one modal."""

    sectionChanged = Signal(str)

    def __init__(
        self,
        pages: Mapping[str, QWidget],
        translator: Translator | None = None,
        *,
        on_save: Callable[[], object] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.translator = translator or make_translator("en")
        self.pages = dict(pages)
        self._on_save = on_save
        self.setWindowTitle(self.translator.text("settings.title"))
        self.setObjectName("settingsDialog")
        self.resize(1040, 760)
        self.setMinimumSize(MIN_WIDTH, MIN_HEIGHT)

        heading = QLabel(self.translator.text("settings.title"), self)
        heading.setProperty("role", "title")
        subtitle = QLabel(self.translator.text("settings.lead"), self)
        subtitle.setProperty("role", "muted")
        subtitle.setWordWrap(True)

        self.nav = QListWidget(self)
        self.nav.setObjectName("navList")
        self.nav.setAccessibleName(self.translator.text("settings.title"))
        self.nav.setFixedWidth(232)
        self.nav.setFrameShape(QListWidget.Shape.NoFrame)

        # Every page scrolls inside the stack. Without it the dialog's minimum height is the
        # tallest page it holds — which on a 1366x768 laptop is taller than the screen — and
        # the window ends up clamped by the platform instead of fitting.
        self.stack = QStackedWidget(self)
        self._scrolls: dict[str, QScrollArea] = {}
        for label_key, keys in SECTION_GROUPS:
            header = QListWidgetItem(self.translator.text(label_key))
            header.setFlags(Qt.ItemFlag.NoItemFlags)
            self.nav.addItem(header)
            for key in keys:
                page = self.pages.get(key)
                if page is None:
                    continue
                item = QListWidgetItem(self.translator.text(f"tab.{key}"))
                item.setData(ROLE, key)
                self.nav.addItem(item)
                scroll = QScrollArea(self)
                scroll.setWidgetResizable(True)
                scroll.setFrameShape(QFrame.Shape.NoFrame)
                scroll.setWidget(page)
                self._scrolls[key] = scroll
                self.stack.addWidget(scroll)
        self.nav.currentItemChanged.connect(self._on_current_changed)

        self.status = QLabel(self)
        self.status.setProperty("role", "muted")
        self.status.setWordWrap(True)
        self.close_button = QPushButton(self.translator.text("settings.close"), self)
        self.close_button.setProperty("variant", "ghost")
        self.close_button.clicked.connect(self.accept)
        self.save_button = QPushButton(self.translator.text("save.button"), self)
        self.save_button.setProperty("variant", "primary")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self.save)

        footer = QHBoxLayout()
        footer.setSpacing(10)
        footer.addWidget(self.status, 1)
        footer.addWidget(self.close_button)
        footer.addWidget(self.save_button)

        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(self.nav, 0)
        body.addWidget(self.stack, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)
        layout.addWidget(heading)
        layout.addWidget(subtitle)
        layout.addLayout(body, 1)
        layout.addLayout(footer)

        self._body_spacing = body.spacing()
        self.refresh_minimum_width()

        first = self.nav.item(1)
        self.nav.setCurrentItem(first if first is not None else self.nav.item(0))

    # ------------------------------------------------------------------ state
    def refresh_minimum_width(self) -> None:
        """Re-measure the pages after a stylesheet or font change.

        The dialog is built before the window applies its theme, so the first measurement
        sees unstyled widgets. Styling adds button padding and font weight, which can widen
        a page past the initial minimum; re-running the measurement keeps the minimum a
        real minimum instead of leaving the first themed frame scrolling sideways.
        """
        layout = self.layout()
        if not isinstance(layout, QVBoxLayout):
            return
        self.setMinimumWidth(
            min(
                MAX_WIDTH,
                max(
                    MIN_WIDTH,
                    self._narrowest_width(
                        self._scrolls.values(),
                        self.nav.width(),
                        self._body_spacing,
                        layout,
                    ),
                ),
            )
        )
        if self.width() < self.minimumWidth():
            # The opening size was chosen before the pages were measured; a longer locale can
            # push the minimum past it, and the first frame is then the one that must grow.
            self.resize(self.minimumWidth(), self.height())

    @staticmethod
    def _narrowest_width(scrolls: object, nav_width: int, spacing: int, layout: QVBoxLayout) -> int:
        """Return the width at which no page needs to scroll sideways.

        Measured from the pages instead of written down once: the same page is wider in
        German than in English, and a theme with a larger font makes it wider again, so a
        constant would be wrong for the first locale that outgrows it.
        """
        margins = layout.contentsMargins()
        sides = margins.left() + margins.right()
        needed = max(
            (
                scroll.widget().minimumSizeHint().width()
                for scroll in scrolls  # type: ignore[attr-defined]
                if scroll.widget() is not None
            ),
            default=0,
        )
        return needed + SCROLLBAR_ALLOWANCE + nav_width + spacing + sides

    def current_key(self) -> str:
        """Return the section key currently shown, or an empty string."""
        item = self.nav.currentItem()
        if item is None:
            return ""
        return str(item.data(ROLE) or "")

    def selected_label(self) -> str:
        """Return the label of the row selected in the navigation list."""
        item = self.nav.currentItem()
        return item.text() if item is not None else ""

    def open_section(self, key: str) -> bool:
        """Select one section by key; return False when it does not exist."""
        for row in range(self.nav.count()):
            item = self.nav.item(row)
            if str(item.data(ROLE) or "") == key:
                self.nav.setCurrentItem(item)
                return True
        return False

    def _on_current_changed(self, current: QListWidgetItem | None, _previous: object) -> None:
        if current is None or not current.data(ROLE):
            return
        key = str(current.data(ROLE))
        scroll = self._scrolls.get(key)
        if scroll is not None:
            self.stack.setCurrentWidget(scroll)
        self.sectionChanged.emit(key)

    def current_page(self) -> QWidget | None:
        """Return the configured page the dialog is showing, not its scroll wrapper."""
        key = self.current_key()
        return self.pages.get(key)

    # ----------------------------------------------------------------- action
    def save(self) -> object:
        """Ask the window to save, and show what happened in the dialog's own footer."""
        if self._on_save is None:
            return None
        outcome = self._on_save()
        parent = self.parent()
        message = getattr(parent, "status", None)
        if message is not None:
            self.status.setText(message.text())
        return outcome


__all__ = ["ROLE", "SECTION_GROUPS", "SECTION_KEYS", "SettingsDialog"]
