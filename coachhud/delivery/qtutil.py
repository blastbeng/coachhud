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

#: How long a worker waits when no loop is entered on the interface thread. A caller that
#: pumps with ``QApplication.processEvents`` drains the queue within milliseconds without
#: ever raising the loop level, so the grace has to exist; a thread that pumps nothing must
#: not cost a request the whole timeout, so it stays short.
GRACE_WITHOUT_LOOP_S = 0.5


def interface_loop_is_running(application: Any) -> bool:
    """Return True when the thread that owns ``application`` has an event loop running.

    ``QThread.loopLevel`` counts the loops *entered* on a thread: it is above zero inside
    ``QApplication.exec()``, and zero before that call, after it returns, and in a process
    that built an application but never ran it — a test, ``--self-test``, a headless ask.
    A delivery posted towards a thread at level zero would never run, so the caller must
    not wait for it: waiting burns the whole timeout and throws the advice away, which is
    exactly the failure that made a coaching tick look like a ten-second hang.
    """
    loop_level = getattr(application.thread(), "loopLevel", None)
    if loop_level is None:  # pragma: no cover - PySide6 older than the Qt that added it
        return True
    try:
        return bool(loop_level())
    except RuntimeError:  # pragma: no cover - the C++ object vanished mid-check
        return False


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

    A posted call runs only when that thread drains its queue, and a queue nobody drains
    would otherwise swallow the advice after the whole timeout. The wait therefore has two
    lengths: the full one when an event loop is running there, and a short grace when none
    is — long enough for a caller pumping with ``processEvents`` to pick the call up, short
    enough that a dead interface thread costs a request a fraction of a second. If even
    the grace expires the call runs here: a channel built from the wrong thread is a Qt
    warning, an advice that never arrives is the product failing at its only job.
    """
    from PySide6.QtCore import QCoreApplication, QThread, QTimer

    application = QCoreApplication.instance()
    if application is None or QThread.currentThread() is application.thread():
        return function()

    outcome: list[T] = []
    failure: list[BaseException] = []
    claimed = threading.Lock()
    started = threading.Event()
    finished = threading.Event()

    def run() -> None:
        with claimed:
            if started.is_set():
                return  # the other side delivered it: one call, never two
            started.set()
        try:
            outcome.append(function())
        except BaseException as exc:  # handed back to the thread that is waiting
            failure.append(exc)
        finally:
            finished.set()

    QTimer.singleShot(0, application, run)
    grace = timeout if interface_loop_is_running(application) else GRACE_WITHOUT_LOOP_S
    if not finished.wait(min(timeout, grace)):
        run()
        finished.wait(timeout)
    if not finished.is_set():
        raise TimeoutError(f"the interface thread did not run the delivery within {timeout:g} s")
    if failure:
        raise failure[0]
    return outcome[0]


__all__ = [
    "GRACE_WITHOUT_LOOP_S",
    "GUI_TIMEOUT_S",
    "interface_loop_is_running",
    "paint_styled_background",
    "paint_surface",
    "qcolor",
    "rgba",
    "run_in_gui_thread",
]
