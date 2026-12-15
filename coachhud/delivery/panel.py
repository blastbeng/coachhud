"""The in-game overlay panel: click-through, no-activate, plain text.

The panel is a frameless, translucent, taskbar-less window that is transparent to
input and never activates: it cannot take focus from the game, it cannot receive a
click meant for the game, and it shows plain text only — no HTML, no clickable
link. Positions, margins and sizes follow :mod:`coachhud.delivery.anchors`; Qt
scales logical pixels with the monitor DPI and the font is expressed in points.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QPropertyAnimation, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QLabel, QWidget

from coachhud.delivery.anchors import Rect, place
from coachhud.delivery.qtutil import paint_styled_background, rgba
from coachhud.theme import Theme, surface_theme

if TYPE_CHECKING:  # pragma: no cover - typing only
    from coachhud.config import Config

PADDING = 14
RADIUS = 6
TEXT_FLAGS = Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop


def _screen_rect(config: Config) -> Rect:
    """Return the geometry of the configured monitor, in logical pixels."""
    screens = QGuiApplication.screens()
    if not screens:
        return Rect(0, 0, 1920, 1080)
    index = int(config.get("delivery.panel_monitor", 0))
    screen = screens[index] if 0 <= index < len(screens) else screens[0]
    geometry = screen.availableGeometry()
    return Rect(geometry.x(), geometry.y(), geometry.width(), geometry.height())


class AnswerPanel(QWidget):
    """One overlay panel, reused for every answer."""

    def __init__(self, config: Config, *, theme: Theme | None = None) -> None:
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        if config.get("delivery.panel_always_on_top"):
            flags |= Qt.WindowType.WindowStaysOnTopHint
        if config.get("delivery.panel_no_activate"):
            flags |= Qt.WindowType.WindowDoesNotAcceptFocus

        super().__init__(None, flags)
        self.setObjectName("panel")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        # A plain QWidget only paints the background a stylesheet gives it when this
        # attribute is set; without it the panel was text on fully transparent pixels.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self.config = config
        loaded, warning = surface_theme(
            str(config.get("app.theme", "") or ""),
            str(config.get("delivery.panel_theme", "") or ""),
        )
        self.theme = theme or loaded
        self.theme_warning = warning
        self.reduced_motion = bool(config.get("app.reduced_motion", False))
        self._animation: QPropertyAnimation | None = None

        self.label = QLabel(self)
        self.label.setObjectName("answer")
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        self.label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        family = str(config.get("delivery.panel_font_family", "") or "")
        font = QFont(family) if family else QFont()
        font.setPointSize(int(config.get("delivery.panel_font_size", 14)))
        self.label.setFont(font)

        self.setStyleSheet(self._stylesheet())

        if config.get("delivery.panel_shadow"):
            shadow = QGraphicsDropShadowEffect(self)
            shadow.setBlurRadius(24)
            shadow.setOffset(0, 2)
            shadow.setColor(QColor(self.theme.color("shadow")))
            self.setGraphicsEffect(shadow)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide_answer)

    # -- public API -------------------------------------------------------

    def show_text(self, text: str) -> Rect:
        """Show one answer and return the rectangle it occupies."""
        self.label.setText(text)
        self._layout_for_text()
        self.show()
        self._fade_in()
        auto_hide = int(self.config.get("delivery.panel_auto_hide_s", 0))
        if auto_hide > 0:
            self._timer.start(auto_hide * 1000)
        else:
            self._timer.stop()
        return Rect(self.x(), self.y(), self.width(), self.height())

    def hide_answer(self) -> None:
        """Hide the panel and stop every pending timer."""
        self._timer.stop()
        if self._animation is not None:
            self._animation.stop()
        self.hide()

    # -- internals --------------------------------------------------------

    def _stylesheet(self) -> str:
        opacity = float(self.config.get("delivery.panel_opacity", 0.85))
        border = (
            f"1px solid {self.theme.color('border')}"
            if self.config.get("delivery.panel_border")
            else "1px solid transparent"
        )
        return (
            "QWidget#panel {"
            f" background-color: {rgba(self.theme.color('surface'), opacity)};"
            f" border: {border};"
            f" border-radius: {RADIUS}px;"
            " }"
            "QLabel#answer {"
            f" color: {self.theme.color('text_strong')};"
            " background: transparent;"
            " }"
        )

    def _layout_for_text(self) -> None:
        monitor = _screen_rect(self.config)
        margin = int(self.config.get("delivery.panel_safe_margin", 24))
        width = max(1, min(int(self.config.get("delivery.panel_width", 440)), monitor.width))
        label_width = max(1, width - 2 * PADDING)

        metrics = QFontMetrics(self.label.font())
        bounds = metrics.boundingRect(
            QRect(0, 0, label_width, 100_000), TEXT_FLAGS, self.label.text()
        )
        height = max(bounds.height(), metrics.height()) + 2 * PADDING

        anchor = str(self.config.get("delivery.panel_anchor", "top-right"))
        offset = (
            int(self.config.get("delivery.panel_offset_x", -1)),
            int(self.config.get("delivery.panel_offset_y", -1)),
        )
        rect = place((width, height), monitor, anchor, margin, offset=offset)

        self.setGeometry(rect.x, rect.y, rect.width, rect.height)
        self.label.setGeometry(
            PADDING, PADDING, rect.width - 2 * PADDING, rect.height - 2 * PADDING
        )

    def _fade_in(self) -> None:
        duration = (
            0 if self.reduced_motion else int(self.config.get("delivery.panel_fade_in_ms", 180))
        )
        if duration <= 0:
            self.setWindowOpacity(1.0)
            return
        self.setWindowOpacity(0.0)
        animation = QPropertyAnimation(self, b"windowOpacity", self)
        animation.setDuration(duration)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.start()
        self._animation = animation

    # -- Qt events --------------------------------------------------------

    def paintEvent(self, event: Any) -> None:
        del event
        paint_styled_background(self)

    def showEvent(self, event: Any) -> None:
        # The panel must never steal the foreground, not even on the first show.
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        super().showEvent(event)

    def closeEvent(self, event: Any) -> None:
        self._timer.stop()
        super().closeEvent(event)


__all__ = ["PADDING", "RADIUS", "AnswerPanel"]
