"""The OBS-style window picker: list, preview, hover border — drawing only.

The dialog draws. It never sends input to the game, never takes focus from the
attached window after attachment, and the highlight is a click-through frame that
cannot be interacted with. Selecting a window only stores its identity in the
configuration; nothing is captured until the user asks for an answer.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from coachhud.capture.base import CaptureError, Frame
from coachhud.capture.identity import Identity, store_target
from coachhud.capture.targets import Target
from coachhud.picker.model import PickerModel
from coachhud.theme import Theme, load_theme, resolve_theme

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
    from PySide6.QtWidgets import (
        QAbstractItemView,
        QDialog,
        QDialogButtonBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QPushButton,
        QTreeWidget,
        QTreeWidgetItem,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the window picker needs PySide6; install the runtime dependencies") from exc

if TYPE_CHECKING:  # pragma: no cover - typing only
    from coachhud.config import Config

TARGET_ROLE = Qt.ItemDataRole.UserRole
PREVIEW_INTERVAL_MS = 600
#: A live portal stream is cheap to read, so the preview follows it at a real rate.
PREVIEW_INTERVAL_LIVE_MS = 200


class PreviewView(QLabel):
    """Preview of the attached window, with a focus-coloured border."""

    def __init__(
        self,
        parent: QWidget | None = None,
        theme: Theme | None = None,
        translator: Any = None,
    ) -> None:
        super().__init__(parent)
        self.theme = theme or load_theme()
        self._pixmap: QPixmap | None = None
        # The Ask page lives in a card narrower than 320px: a hard minimum there made the
        # preview spill over the labels below it. The layout decides the size.
        self.setMinimumSize(160, 90)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.set_translator(translator)

    def set_translator(self, translator: Any = None) -> None:
        """Install the vocabulary and show its idle message."""
        from coachhud.i18n import translator as make_translator

        self.translator = translator or make_translator()
        self._idle = self.translator.text("picker.preview_empty")
        if self._pixmap is None:
            self.setText(self._idle)

    def set_frame(self, frame: Frame) -> None:
        """Show a captured frame, scaled to the widget while keeping the ratio."""
        image = QImage(
            frame.image.tobytes("raw", "RGB"),
            frame.width,
            frame.height,
            frame.width * 3,
            QImage.Format.Format_RGB888,
        )
        self._pixmap = QPixmap.fromImage(image.copy())
        self.setText("")
        self.update()

    def show_message(self, text: str) -> None:
        """Replace the preview with an honest explanation."""
        self._pixmap = None
        self.setText(text)
        self.update()

    def paintEvent(self, event: Any) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self._pixmap is not None:
            scaled = self._pixmap.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            painter.drawPixmap(x, y, scaled)
        painter.setPen(QPen(QColor(self.theme.color("accent")), 2))
        painter.drawRect(self.rect().adjusted(1, 1, -2, -2))


class ScreenHighlighter(QWidget):
    """A click-through outline drawn over the selected window.

    It is a drawing surface only: transparent for input, never activated, never
    accepting focus. It disappears as soon as the picker closes.
    """

    def __init__(self, theme: Theme | None = None) -> None:
        self.theme = theme or load_theme()
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._label = ""

    def highlight(self, target: Target) -> None:
        """Draw the outline around a window's client area."""
        margin = 4
        self.setGeometry(
            target.left - margin,
            target.top - margin,
            target.width + 2 * margin,
            target.height + 2 * margin,
        )
        self._label = target.label
        self.show()
        self.raise_()
        self.update()

    def clear(self) -> None:
        """Remove the outline."""
        self.hide()
        self._label = ""

    def paintEvent(self, event: Any) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(self.theme.color("accent")), 3))
        painter.drawRect(self.rect().adjusted(1, 1, -2, -2))
        if self._label:
            painter.setFont(QFont(self.font().family(), 10))
            painter.setPen(QColor(self.theme.color("text_strong")))
            painter.drawText(12, 22, self._label)


class WindowPicker(QDialog):
    """Pick the window to attach: list, filter, preview and a hover border."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        model: PickerModel | None = None,
        enumerator: Any = None,
        config: Config | None = None,
    ) -> None:
        super().__init__(parent)
        from coachhud.capture.factory import create_enumerator, create_grabber
        from coachhud.config import Config

        self._config = config if config is not None else Config.defaults()
        from coachhud.i18n import translator as make_translator

        self.translator = make_translator(str(self._config.get("app.language", "en") or "en"))
        self.setWindowTitle(self.translator.text("picker.title"))
        self.resize(900, 560)
        self._enumerator = enumerator
        self._model = model if model is not None else PickerModel()
        self._theme, self._theme_warning = resolve_theme(
            str(self._config.get("app.theme", "") or "")
        )
        self._highlighter = ScreenHighlighter(theme=self._theme)

        self.filter = QLineEdit(self)
        self.filter.setPlaceholderText(self.translator.text("picker.filter"))
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)

        self.tree = QTreeWidget(self)
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(
            [
                self.translator.text("picker.columns.window"),
                self.translator.text("picker.columns.process"),
                self.translator.text("picker.columns.class"),
                self.translator.text("picker.columns.size"),
            ]
        )
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.itemSelectionChanged.connect(self._on_selection_changed)

        self.preview = PreviewView(self, theme=self._theme, translator=self.translator)
        self.status = QLabel(self)
        self.status.setWordWrap(True)

        refresh = QPushButton(self.translator.text("picker.refresh"), self)
        refresh.clicked.connect(self.refresh)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        # Qt's own standard buttons follow Qt's translations, and we load only ours, so the
        # label is set from the catalogue instead of leaving one English word in the dialog.
        cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel is not None:
            cancel.setText(self.translator.text("picker.cancel"))
        self.attach_button = buttons.addButton(
            self.translator.text("picker.attach"), QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.attach_button.setEnabled(False)
        buttons.accepted.connect(self._on_attach)
        buttons.rejected.connect(self.reject)

        toolbar = QHBoxLayout()
        toolbar.addWidget(self.filter, 1)
        toolbar.addWidget(refresh)

        side = QVBoxLayout()
        side.addWidget(self.preview, 1)
        side.addWidget(self.status)

        body = QHBoxLayout()
        body.addWidget(self.tree, 3)
        body.addLayout(side, 2)

        layout = QVBoxLayout(self)
        layout.addLayout(toolbar)
        layout.addLayout(body, 1)
        layout.addWidget(buttons)

        self._timer = QTimer(self)
        self._timer.setInterval(PREVIEW_INTERVAL_MS)
        self._timer.timeout.connect(self._tick_preview)
        self._enumerator = self._enumerator or create_enumerator(self._config)
        # The preview must use the backend that produced the list: a synthetic list
        # is previewed with synthetic frames, never a real screenshot of something
        # that happens to match by name. The Wayland portal is a third case: every
        # preview frame would be a new permission request, so the preview stays off.
        if self._enumerator.name == "fake":
            self._preview_backend = "fake"
        elif self._enumerator.name == "wayland_portal":
            self._preview_backend = "wayland_portal"
        else:
            self._preview_backend = None
        self._grabber_factory = lambda target: create_grabber(
            self._config, backend=self._preview_backend, target=target
        )
        # One grabber per listed window, kept for as long as the selection stays on it: a
        # live portal stream is opened once (one consent dialog, one PipeWire session) and
        # reused for every preview frame, never reopened per tick.
        self._preview_grabber: Any = None
        self._preview_handle = ""
        self._filled = False

    # -- public API -------------------------------------------------------

    def showEvent(self, event: Any) -> None:
        """List the windows the first time the dialog is shown.

        The list used to stay empty until the user pressed Refresh: the dialog was only
        populated by a call the window never made, and the tests made it themselves. A
        picker that opens on nothing reads as "you have no windows".
        """
        super().showEvent(event)
        if not self._filled:
            self.refresh()

    def refresh(self) -> None:
        """Re-enumerate the windows and repopulate the list."""
        self._filled = True
        try:
            targets = self._enumerator.list()
        except CaptureError as exc:
            self.status.setText(self.translator.text("picker.cannot_list", reason=exc))
            self._model.set_targets([])
            self._populate()
            return
        self._model.set_targets(targets)
        self._populate()
        if self._model.select_first_visible() is not None:
            self._select_row(0)
        self._on_selection_changed()

    def selected_target(self) -> Target | None:
        """Return the window the user chose."""
        return self._model.selected()

    def apply_to_config(self, config: Config) -> Identity:
        """Store the selected window's identity in the configuration."""
        target = self._model.selected()
        if target is None:
            raise CaptureError("no window selected")
        return store_target(config, target)

    # -- internals --------------------------------------------------------

    def _populate(self) -> None:
        self.tree.clear()
        for target in self._model.visible():
            item = QTreeWidgetItem(
                [
                    target.label,
                    target.process or "—",
                    target.window_class or "—",
                    f"{target.width}x{target.height}",
                ]
            )
            item.setData(0, TARGET_ROLE, target.handle)
            item.setToolTip(0, target.describe())
            self.tree.addTopLevelItem(item)
        self.status.setText(self._summary())

    def _summary(self) -> str:
        """Return the translated status line shown under the preview.

        ``PickerModel.summary()`` stays English and stays testable without Qt; the dialog
        is what the player reads, so it renders the same facts from the catalogue.
        """
        visible, total = self._model.counts()
        selected = self._model.selected()
        state = (
            self.translator.text("picker.selected", label=selected.label)
            if selected is not None
            else self.translator.text("picker.nothing_selected")
        )
        # The noun agrees with the number of windows in the list, so that is the count the
        # catalog's plural forms are chosen by.
        line = self.translator.text(
            "picker.summary", count=total, visible=visible, total=total, state=state
        )
        hidden = self._model.hidden_own
        if hidden:
            # This app's own windows are out of the list on purpose; say so instead of
            # letting the player wonder where they went.
            line += " " + self.translator.text("picker.hidden_own", count=hidden)
        return line

    def _select_row(self, index: int) -> None:
        if 0 <= index < self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(index))

    def _apply_filter(self, text: str) -> None:
        self._model.set_filter(text)
        selected = self._model.selected()
        self._populate()
        visible = {target.handle for target in self._model.visible()}
        if (selected is None or selected.handle not in visible) and (
            self._model.select_first_visible() is not None
        ):
            selected = self._model.selected()
        if selected is not None:
            for index in range(self.tree.topLevelItemCount()):
                if self.tree.topLevelItem(index).data(0, TARGET_ROLE) == selected.handle:
                    self._select_row(index)
                    break
        self._on_selection_changed()

    def _on_selection_changed(self) -> None:
        items = self.tree.selectedItems()
        handle = items[0].data(0, TARGET_ROLE) if items else ""
        if handle:
            self._model.select(handle)
        else:
            self._model.clear_selection()
        target = self._model.selected()
        self.attach_button.setEnabled(target is not None)
        self.status.setText(self._summary())
        if target is None:
            self._highlighter.clear()
            self.preview.show_message(self.translator.text("picker.preview_empty"))
            self._timer.stop()
            return
        self._highlighter.highlight(target)
        self._tick_preview()
        if self._preview_runs(target):
            self._timer.start()

    def _preview_runs(self, target: Any) -> bool:
        """Return True when the preview ticks for this target.

        Every non-portal backend can be read at will. A Wayland screen source can only be
        previewed when the live stream is running: without it every frame would be a new
        permission request, so the preview states the reason and stays still.
        """
        if self._preview_backend != "wayland_portal":
            return True
        return bool(getattr(self._grabber_for(target), "streaming", False))

    def _grabber_for(self, target: Any) -> Any:
        """Return the grabber of this target, opening a new one only when the choice moves."""
        handle = str(getattr(target, "handle", "") or "")
        if self._preview_grabber is None or self._preview_handle != handle:
            self._release_grabber()
            self._preview_grabber = self._grabber_factory(target)
            self._preview_handle = handle
            live = bool(getattr(self._preview_grabber, "streaming", False))
            self._timer.setInterval(PREVIEW_INTERVAL_LIVE_MS if live else PREVIEW_INTERVAL_MS)
        return self._preview_grabber

    def _release_grabber(self) -> None:
        """Close the preview grabber: a live stream holds a portal session and a socket."""
        grabber = self._preview_grabber
        self._preview_grabber = None
        self._preview_handle = ""
        self._timer.setInterval(PREVIEW_INTERVAL_MS)
        close = getattr(grabber, "close", None)
        if callable(close):
            close()

    def _tick_preview(self) -> None:
        target = self._model.selected()
        if target is None:
            return
        if not self._preview_runs(target):
            self.preview.show_message(self._portal_hint())
            self._timer.stop()
            return
        try:
            frame = self._grabber_for(target).grab()
        except Exception as exc:  # any backend failure must not crash the dialog
            self.preview.show_message(self.translator.text("picker.preview_failed", detail=exc))
            self._timer.stop()
            return
        self.preview.set_frame(frame)
        self.status.setText(f"{self._summary()} · {frame.describe()}")

    def _portal_hint(self) -> str:
        """Explain the Wayland screen source in the picker's own words."""
        from coachhud.i18n import translator as make_translator

        vocabulary = make_translator(str(self._config.get("app.language", "en") or "en"))
        return vocabulary.text("capture.portal_region")

    def _on_attach(self) -> None:
        if self._model.selected() is None:
            return
        self._timer.stop()
        self._highlighter.clear()
        self._release_grabber()
        self.accept()

    def done(self, result: int) -> None:
        self._timer.stop()
        self._highlighter.clear()
        self._release_grabber()
        super().done(result)

    def closeEvent(self, event: Any) -> None:
        self._timer.stop()
        self._highlighter.clear()
        self._release_grabber()
        super().closeEvent(event)


__all__ = ["PreviewView", "ScreenHighlighter", "WindowPicker"]
