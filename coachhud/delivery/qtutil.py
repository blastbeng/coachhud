"""Small Qt helpers shared by the overlay channels.

Colours come from the theme tokens and are converted here, in one place, so no
widget ever hardcodes one. Qt accepts ``#AARRGGBB`` while the theme files use the
CSS ``#RRGGBBAA`` order, which is why the conversion is explicit.

The other thing that lives here is the thread boundary. An ask runs on a worker thread
and a channel owns widgets, and a widget belongs to the thread that built it: delivering
from the worker would build the overlay in that worker and then hand it to the next one,
which Qt reports as ``QObject::setParent`` and which is undefined behaviour besides.
``run_in_gui_thread`` is the one place that marshals a channel call onto the thread the
application lives in.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # imported for the annotation only; the real import is lazy, in qcolor
    from PySide6.QtGui import QColor

# QtGui/QtWidgets are imported inside the helpers that paint, never at module load:
# ``run_in_gui_thread`` lives here too, and the pipeline reaches it on a headless
# machine with no EGL library, where importing QtGui would fail. Keeping the heavy
# imports lazy is what lets the thread boundary be used without a display.
_HEX_DIGITS = 2

#: How long a worker waits for the interface thread to run one delivery. A closed window
#: has no event loop left, and a request must end instead of hanging for ever.
GUI_TIMEOUT_S = 10.0


def qcolor(value: str, opacity: float = 1.0) -> QColor:
    """Return a QColor from a theme token, applying an extra opacity if asked."""
    from PySide6.QtGui import QColor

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
    from PySide6.QtGui import QPainter
    from PySide6.QtWidgets import QStyle, QStyleOption

    option = QStyleOption()
    option.initFrom(widget)
    painter = QPainter(widget)
    widget.style().drawPrimitive(QStyle.PrimitiveElement.PE_Widget, option, painter, widget)


def paint_surface(
    widget: Any, background: str, border: str, radius: float, *, opacity: float = 0.95
) -> None:
    """Paint a rounded surface from theme tokens, without asking the style engine.

    ``WA_TranslucentBackground`` makes Qt skip the styled background, and drawing
    ``PE_Widget`` back in works only once the stylesheet has been resolved: a widget
    rendered in that window comes out fully transparent, which on a real desktop reads
    as unreadable text over a bright scene. The surface is a rounded rectangle and its
    colours are tokens, so it is painted here, deterministically, on every platform.
    """
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QPainter, QPen

    painter = QPainter(widget)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(widget.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setBrush(qcolor(background, opacity))
        painter.setPen(QPen(qcolor(border), 1.0))
        painter.drawRoundedRect(rect, radius, radius)
    finally:
        painter.end()


def run_in_gui_thread[T](function: Callable[[], T], *, timeout: float = GUI_TIMEOUT_S) -> T:
    """Run ``function`` on the thread that owns the Qt application; return its result.

    On the interface thread, or with no Qt application at all, the call is direct. From a
    worker it is posted to the application's thread and waited for, so the caller still
    gets the report and the widgets are touched by the thread that owns them.
    """
    from PySide6.QtCore import QCoreApplication, QThread, QTimer

    application = QCoreApplication.instance()
    if application is None or QThread.currentThread() is application.thread():
        return function()

    outcome: list[T] = []
    failure: list[BaseException] = []
    finished = threading.Event()

    def run() -> None:
        try:
            outcome.append(function())
        except BaseException as exc:  # handed back to the thread that is waiting
            failure.append(exc)
        finally:
            finished.set()

    QTimer.singleShot(0, application, run)
    if not finished.wait(timeout):
        raise TimeoutError(f"the interface thread did not run the delivery within {timeout:g} s")
    if failure:
        raise failure[0]
    return outcome[0]


__all__ = [
    "GUI_TIMEOUT_S",
    "paint_styled_background",
    "paint_surface",
    "qcolor",
    "rgba",
    "run_in_gui_thread",
]
