"""Small Qt helpers shared by the overlay channels.

Colours come from the theme tokens and are converted here, in one place, so no
widget ever hardcodes one. Qt accepts ``#AARRGGBB`` while the theme files use the
CSS ``#RRGGBBAA`` order, which is why the conversion is explicit.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QStyle, QStyleOption

_HEX_DIGITS = 2


def qcolor(value: str, opacity: float = 1.0) -> QColor:
    """Return a QColor from a theme token, applying an extra opacity if asked."""
    text = value.strip().lstrip("#")
    if len(text) not in {6, 8}:
        raise ValueError(f"expected #RRGGBB or #RRGGBBAA, got {value!r}")
    red = int(text[0:2], 16)
    green = int(text[2:4], 16)
    blue = int(text[4:6], 16)
    alpha = int(text[6:8], 16) if len(text) == 8 else 255
    alpha = max(0, min(255, round(alpha * max(0.0, min(1.0, opacity)))))
    return QColor(red, green, blue, alpha)


def rgba(value: str, opacity: float = 1.0) -> str:
    """Return a Qt stylesheet ``rgba()`` value for a theme token."""
    color = qcolor(value, opacity)
    percent = round(color.alpha() / 255 * 100, 1)
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {percent}%)"


def paint_styled_background(widget: Any) -> None:
    """Paint the background a stylesheet gives a translucent widget.

    ``WA_TranslucentBackground`` implies ``WA_NoSystemBackground``, so Qt skips the
    styled background on its own and the overlay would be text on fully transparent
    pixels. Drawing ``PE_Widget`` explicitly restores the surface and its border.
    """
    option = QStyleOption()
    option.initFrom(widget)
    painter = QPainter(widget)
    widget.style().drawPrimitive(QStyle.PrimitiveElement.PE_Widget, option, painter, widget)


__all__ = ["paint_styled_background", "qcolor", "rgba"]
