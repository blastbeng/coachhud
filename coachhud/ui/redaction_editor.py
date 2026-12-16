"""Draw the privacy masks over the preview, with the mouse.

A redaction region is only useful if the player can put it where the chat overlay
actually is, and a list of numbers is not a control: this page shows the last frame and
paints a rectangle wherever the pointer drags one. The region is stored as fractions of
the frame, so it survives a resize, and it is applied by the capture factory before
anything else sees the pixels — the preview, the change detector and the request share
the same masked frame.

The widget draws and records; it never captures, never sends and never writes a file.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from coachhud import i18n
from coachhud.capture.base import Frame
from coachhud.capture.redaction import Mask, parse_masks
from coachhud.theme import Theme, load_theme

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import QPoint, QRect, Qt, Signal
    from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
    from PySide6.QtWidgets import (
        QHBoxLayout,
        QLabel,
        QListWidget,
        QListWidgetItem,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "the redaction editor needs PySide6; install the runtime dependencies"
    ) from exc

if TYPE_CHECKING:  # pragma: no cover - typing only
    from coachhud.config import Config
    from coachhud.i18n import Translator

#: A drag smaller than this share of the frame is a click, not a region.
MIN_FRACTION = 0.01

#: How opaque the mask is over the frame: enough to hide what is under it, not opaque
#: black, so the player still sees where the region sits on the HUD.
MASK_ALPHA = 175


def mask_fill(theme: Theme) -> QColor:
    """Return the fill of a mask: the theme background, translucent over the frame."""
    colour = QColor(theme.color("background"))
    colour.setAlpha(MASK_ALPHA)
    return colour


def normalise(start: tuple[float, float], end: tuple[float, float]) -> Mask | None:
    """Return the region between two fractional points, or None when it is a click."""
    left, right = sorted((start[0], end[0]))
    top, bottom = sorted((start[1], end[1]))
    width = min(1.0, right) - max(0.0, left)
    height = min(1.0, bottom) - max(0.0, top)
    if width < MIN_FRACTION or height < MIN_FRACTION:
        return None
    return Mask(
        round(max(0.0, left), 3),
        round(max(0.0, top), 3),
        round(min(1.0 - max(0.0, left), width), 3),
        round(min(1.0 - max(0.0, top), height), 3),
    )


class MaskCanvas(QWidget):
    """The last frame with the masks painted on it; drag to add one."""

    drawn = Signal(object)

    def __init__(
        self,
        parent: QWidget | None = None,
        translator: Translator | None = None,
        theme: Theme | None = None,
    ) -> None:
        super().__init__(parent)
        self.theme = theme or load_theme()
        self.setMinimumHeight(180)
        self.setMinimumWidth(240)
        self.setAccessibleName(
            translator.text("capture.redaction_title") if translator else "Privacy masks"
        )
        self.setToolTip(translator.text("capture.redaction_hint") if translator else "")
        self._pixmap: QPixmap | None = None
        self._masks: tuple[Mask, ...] = ()
        self._start: tuple[float, float] | None = None
        self._current: tuple[float, float] | None = None

    def set_frame(self, frame: Frame) -> None:
        """Show the frame the mask will be drawn on."""
        image = QImage(
            frame.image.tobytes("raw", "RGB"),
            frame.width,
            frame.height,
            frame.width * 3,
            QImage.Format.Format_RGB888,
        )
        self._pixmap = QPixmap.fromImage(image.copy())
        self.update()

    def set_masks(self, masks: tuple[Mask, ...]) -> None:
        """Show exactly these regions."""
        self._masks = tuple(masks)
        self.update()

    def _frame_rect(self) -> QRect:
        """Return where the frame is painted, letter-boxed inside the widget."""
        if self._pixmap is None:
            return self.rect()
        scaled = self._pixmap.scaled(
            self.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        return QRect(
            (self.width() - scaled.width()) // 2,
            (self.height() - scaled.height()) // 2,
            scaled.width(),
            scaled.height(),
        )

    def _fraction(self, point: QPoint) -> tuple[float, float]:
        """Map a widget point to a fraction of the frame, clamped to it."""
        rect = self._frame_rect()
        if rect.width() <= 0 or rect.height() <= 0:
            return 0.0, 0.0
        x = (point.x() - rect.x()) / rect.width()
        y = (point.y() - rect.y()) / rect.height()
        return min(1.0, max(0.0, x)), min(1.0, max(0.0, y))

    def _box(self, mask: Mask) -> QRect:
        rect = self._frame_rect()
        x0, y0, x1, y1 = mask.box(rect.width(), rect.height())
        return QRect(rect.x() + x0, rect.y() + y0, max(1, x1 - x0), max(1, y1 - y0))

    def paintEvent(self, event: Any) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        rect = self._frame_rect()
        if self._pixmap is not None:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawPixmap(
                rect,
                self._pixmap.scaled(
                    rect.size(),
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                ),
            )
        fill = mask_fill(self.theme)
        painter.setPen(QPen(QColor(self.theme.color("border")), 1))
        painter.drawRect(rect.adjusted(0, 0, -1, -1))
        for mask in self._masks:
            box = self._box(mask)
            painter.fillRect(box, fill)
            painter.setPen(QPen(QColor(self.theme.color("error")), 1))
            painter.drawRect(box.adjusted(0, 0, -1, -1))
        if self._start is not None and self._current is not None:
            pending = normalise(self._start, self._current)
            if pending is not None:
                painter.fillRect(self._box(pending), fill)

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._start = self._fraction(event.position().toPoint())
            self._current = self._start
            self.update()

    def mouseMoveEvent(self, event: Any) -> None:
        if self._start is not None:
            self._current = self._fraction(event.position().toPoint())
            self.update()

    def mouseReleaseEvent(self, event: Any) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._start is None:
            return
        mask = normalise(self._start, self._fraction(event.position().toPoint()))
        self._start = None
        self._current = None
        self.update()
        if mask is not None:
            self.drawn.emit(mask)


class RedactionEditor(QWidget):
    """The masks of one configuration, drawn and listed, saved with the page."""

    def __init__(
        self,
        config: Config | None = None,
        translator: Translator | None = None,
        parent: QWidget | None = None,
        theme: Theme | None = None,
    ) -> None:
        super().__init__(parent)
        self.translator = translator
        self.config = config
        self.canvas = MaskCanvas(self, translator=translator, theme=theme)
        self.canvas.drawn.connect(self.add)
        self.list = QListWidget(self)
        self.list.setObjectName("redactionRegions")
        self.list.setMaximumHeight(104)
        self.list.setAccessibleName(
            translator.text("capture.redaction_title") if translator else "Privacy masks"
        )
        self.remove_button = QPushButton(
            translator.text("capture.redaction_remove") if translator else "Remove selected region",
            self,
        )
        self.remove_button.setObjectName("redactionRemove")
        self.remove_button.clicked.connect(self.remove_selected)
        self.status = QLabel(self)
        self.status.setObjectName("redactionStatus")
        self.status.setProperty("role", "muted")
        self.status.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.canvas)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.list, 1)
        row.addWidget(self.remove_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(row)
        layout.addWidget(self.status)
        if config is not None:
            self.load_from_config(config)

    # ------------------------------------------------------------------ state
    def regions(self) -> tuple[Mask, ...]:
        """Return the regions this page holds, in drawing order."""
        return tuple(
            self.list.item(row).data(Qt.ItemDataRole.UserRole) for row in range(self.list.count())
        )

    def add(self, mask: Mask) -> bool:
        """Add one region unless it is already there; return whether it was added."""
        existing = {region.describe() for region in self.regions()}
        if mask.describe() in existing:
            self._paint_status()
            return False
        item = QListWidgetItem(mask.describe(), self.list)
        item.setData(Qt.ItemDataRole.UserRole, mask)
        self._paint_status()
        return True

    def remove_selected(self) -> Mask | None:
        """Remove the selected region; return it, or None when nothing was selected."""
        row = self.list.currentRow()
        if row < 0:
            if self.translator is not None:
                self.status.setText(self.translator.text("capture.redaction_no_selection"))
            return None
        item = self.list.takeItem(row)
        mask = item.data(Qt.ItemDataRole.UserRole)
        self._paint_status()
        return mask

    def clear(self) -> None:
        """Forget every region."""
        self.list.clear()
        self._paint_status()

    def set_frame(self, frame: Frame) -> None:
        """Show the frame the masks are drawn on."""
        self.canvas.set_frame(frame)

    def load_from_config(self, config: Config) -> None:
        """Read the configured regions; invalid entries are dropped and counted."""
        self.config = config
        entries = [str(entry) for entry in (config.get("capture.redaction", []) or [])]
        masks = parse_masks(entries)
        self.list.clear()
        for mask in masks:
            item = QListWidgetItem(mask.describe(), self.list)
            item.setData(Qt.ItemDataRole.UserRole, mask)
        self._dropped = len(entries) - len(masks)
        self._paint_status()

    def apply_to_config(self, config: Config | None = None) -> Config:
        """Write the regions as fractions, which is what the factory reads."""
        target = config if config is not None else self.config
        if target is None:  # pragma: no cover - the window always passes one
            raise ValueError("no configuration to write the regions into")
        target.set("capture.redaction", [mask.describe() for mask in self.regions()])
        self.config = target
        return target

    def _paint_status(self) -> None:
        masks = self.regions()
        self.canvas.set_masks(masks)
        # A headless run has no translator of its own, and it still reads the catalogue:
        # an English fallback here would be the one string the pseudo-locale never sees.
        text = self.translator.text if self.translator is not None else i18n.tr
        if not masks:
            self.status.setText(text("capture.redaction_none"))
            return
        self.status.setText(text("capture.redaction_count", count=len(masks)))


__all__ = ["MIN_FRACTION", "MaskCanvas", "RedactionEditor", "mask_fill", "normalise"]
