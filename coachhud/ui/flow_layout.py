"""A small row layout that wraps its controls instead of widening the page.

Translated captions are longer than the English ones. A single horizontal row of buttons
in French or Russian therefore reports a minimum width larger than the settings dialog can
give it, and the only way to keep the page readable is to let the buttons wrap onto a
second line. ``QHBoxLayout`` cannot do that; this layout is the minimal flow algorithm the
rest of the UI uses for button strips.
"""

from __future__ import annotations

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import QPoint, QRect, QSize, Qt
    from PySide6.QtWidgets import QLayout, QWidget
except ImportError as exc:  # pragma: no cover
    raise ImportError("the flow layout needs PySide6; install the runtime dependencies") from exc


class FlowLayout(QLayout):
    """Lay widgets left to right and wrap to a new line when the width runs out."""

    def __init__(self, parent: QWidget | None = None, spacing: int = 0) -> None:
        super().__init__(parent)
        self._items: list = []
        self.setSpacing(spacing)

    def addItem(self, item: object) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> object:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> object:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize(0, 0)
        for item in self._items:
            widget = item.widget() if hasattr(item, "widget") else None
            if widget is not None and widget.isHidden():
                continue
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x = area.x()
        y = area.y()
        line_height = 0
        spacing = self.spacing()
        for item in self._items:
            widget = item.widget() if hasattr(item, "widget") else None
            if widget is not None and widget.isHidden():
                continue
            hint = item.sizeHint()
            next_x = x + hint.width() + spacing
            if next_x - spacing > area.right() + 1 and line_height > 0:
                x = area.x()
                y = y + line_height + spacing
                line_height = 0
                next_x = x + hint.width() + spacing
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + margins.bottom()


def button_row(*buttons: QWidget, spacing: int = 6) -> QWidget:
    """Return a left-aligned strip of buttons that wraps when the page is narrow."""
    container = QWidget()
    flow = FlowLayout(container, spacing=spacing)
    for button in buttons:
        flow.addWidget(button)
    return container
