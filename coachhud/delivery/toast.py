"""Transient popups: stacked, self-dismissing, click-through, no focus.

A toast is the lightweight channel: it appears in the configured corner, stays for
its duration and disappears on its own. It never activates, never receives a
click, never stacks beyond ``delivery.toast_max_queue`` and never animates when
reduced motion is on.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QFont, QFontMetrics, QGuiApplication
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from coachhud.delivery.anchors import Rect, stack_positions
from coachhud.delivery.qtutil import paint_surface
from coachhud.theme import Theme, surface_theme

if TYPE_CHECKING:  # pragma: no cover - typing only
    from coachhud.config import Config

PADDING = 12
RADIUS = 6
GAP = 8
TEXT_FLAGS = Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop


def monitor_rect(index: int) -> Rect:
    """Return the available geometry of the chosen monitor, falling back to the first one.

    The panel already opens on ``delivery.panel_monitor``; the toast uses the same
    numbering, and an index that no longer exists (a monitor was unplugged) falls back
    to the first screen instead of putting the popup off-screen.
    """
    screens = QGuiApplication.screens()
    if not screens:
        return Rect(0, 0, 1920, 1080)
    screen = screens[index] if 0 <= index < len(screens) else screens[0]
    geometry = screen.availableGeometry()
    return Rect(geometry.x(), geometry.y(), geometry.width(), geometry.height())


def _toast_rect(config: Config) -> Rect:
    """Return the monitor the toast stack grows from, as the configuration asks."""
    return monitor_rect(int(config.get("delivery.toast_monitor", 0) or 0))


class Toast(QWidget):
    """One transient popup; the manager owns its lifetime."""

    def __init__(self, config: Config, theme: Theme, on_closed: Any = None) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setObjectName("toast")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self.config = config
        self.theme = theme
        self._on_closed = on_closed
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.close)

        self.label = QLabel(self)
        self.label.setObjectName("answer")
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        self.label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        family = str(config.get("delivery.toast_font_family", "") or "") or str(
            config.get("delivery.panel_font_family", "") or ""
        )
        size = int(config.get("delivery.toast_font_size", 0) or 0)
        if size <= 0:
            size = int(config.get("delivery.panel_font_size", 14))
        font = QFont(family) if family else QFont()
        font.setPointSize(max(8, size))
        self.label.setFont(font)
        self.setStyleSheet(self._stylesheet())
        self.resize(self._width(), 1)

    def _stylesheet(self) -> str:
        # The surface itself is painted in paintEvent from the same tokens: the style
        # engine is the wrong place for it, because WA_TranslucentBackground makes Qt
        # skip a stylesheet background until the sheet has been resolved.
        return (
            "QLabel#answer {"
            f" color: {self.theme.color('text_strong')};"
            " background: transparent;"
            " }"
        )

    def _width(self) -> int:
        monitor = _toast_rect(self.config)
        margin = int(self.config.get("delivery.toast_margin", 24))
        return max(
            1, min(int(self.config.get("delivery.toast_width", 360)), monitor.width - 2 * margin)
        )

    def show_text(self, text: str) -> None:
        """Fill the toast with plain text and start its timer."""
        self.label.setText(text)
        width = self._width()
        metrics = QFontMetrics(self.label.font())
        bounds = metrics.boundingRect(
            QRect(0, 0, max(1, width - 2 * PADDING), 100_000), TEXT_FLAGS, text
        )
        height = max(bounds.height(), metrics.height()) + 2 * PADDING
        self.resize(width, height)
        self.label.setGeometry(PADDING, PADDING, width - 2 * PADDING, height - 2 * PADDING)
        self.show()
        self._timer.start(int(self.config.get("delivery.toast_duration_ms", 6000)))

    def paintEvent(self, event: Any) -> None:
        del event
        opacity = float(self.config.get("delivery.toast_opacity", 0.95))
        paint_surface(
            self,
            self.theme.color("elevated"),
            self.theme.color("border"),
            RADIUS,
            opacity=max(0.2, min(1.0, opacity)),
        )

    def closeEvent(self, event: Any) -> None:
        self._timer.stop()
        if callable(self._on_closed):
            self._on_closed(self)
        super().closeEvent(event)


class ToastManager:
    """Keeps at most ``toast_max_queue`` toasts on screen, nearest the corner first."""

    def __init__(self, config: Config, *, theme: Theme | None = None, factory: Any = None) -> None:
        self.config = config
        loaded, warning = surface_theme(
            str(config.get("app.theme", "") or ""),
            str(config.get("delivery.toast_theme", "") or ""),
        )
        self.theme = theme or loaded
        self.theme_warning = warning
        self._factory = factory or (lambda on_closed: Toast(config, self.theme, on_closed))
        self._toasts: list[Toast] = []
        self._laying_out = False

    @property
    def count(self) -> int:
        """Return how many toasts are on screen."""
        return len(self._toasts)

    @property
    def toasts(self) -> tuple[Toast, ...]:
        """Return the visible toasts, newest first (the UI and the tests read this)."""
        return tuple(self._toasts)

    def show_text(self, text: str) -> Rect | None:
        """Show one toast; return the rectangle it occupies, if it fits."""
        if not bool(self.config.get("delivery.toast_stack", True)):
            self.clear()
        toast = self._factory(self._remove)
        toast.show_text(text)
        self._toasts.insert(0, toast)
        self._enforce_queue()
        self._relayout()
        if toast not in self._toasts:
            return None
        if bool(self.config.get("delivery.toast_sound", False)):
            QApplication.beep()
        return Rect(toast.x(), toast.y(), toast.width(), toast.height())

    def clear(self) -> None:
        """Close every toast now."""
        for toast in list(self._toasts):
            self._toasts.remove(toast)
            toast.close()

    def hide(self) -> None:
        """Alias used by the router when the target window goes away."""
        self.clear()

    def _remove(self, toast: Toast) -> None:
        if toast in self._toasts:
            self._toasts.remove(toast)
        self._relayout()

    def _enforce_queue(self) -> None:
        maximum = max(1, int(self.config.get("delivery.toast_max_queue", 3)))
        while len(self._toasts) > maximum:
            oldest = self._toasts.pop()
            oldest.close()

    def _relayout(self) -> None:
        if self._laying_out:
            return
        self._laying_out = True
        try:
            visible = list(self._toasts)
            sizes = [(toast.width(), toast.height()) for toast in visible]
            rects = stack_positions(
                sizes,
                _toast_rect(self.config),
                str(self.config.get("delivery.toast_corner", "bottom-right")),
                int(self.config.get("delivery.toast_margin", 24)),
                GAP,
            )
            for toast, rect in zip(visible, rects, strict=False):
                toast.setGeometry(rect.x, rect.y, rect.width, rect.height)
            overflow = visible[len(rects) :]
            for toast in overflow:
                # No room left on the monitor: drop the toast instead of drawing
                # it over the edge of the screen.
                if toast in self._toasts:
                    self._toasts.remove(toast)
                toast.close()
        finally:
            self._laying_out = False


__all__ = ["GAP", "PADDING", "RADIUS", "Toast", "ToastManager", "monitor_rect"]
