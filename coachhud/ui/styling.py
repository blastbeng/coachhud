"""The application stylesheet, generated from theme tokens and nothing else.

Every rule below reads a token, converts it through :func:`coachhud.delivery.qtutil.rgba`
so the ``#RRGGBBAA`` order of the theme files becomes a Qt ``rgba()``, and paints a
surface. That is what makes the theme picker and the token editor real: changing a
token changes the window, because no widget carries its own colour.

The overlay channels have their own stylesheets (:mod:`coachhud.delivery.panel`) and
keep them: an in-game panel needs more opacity than a desktop window.
"""

from __future__ import annotations

from coachhud.delivery.qtutil import rgba
from coachhud.theme import Theme


def stylesheet(theme: Theme) -> str:
    """Return the Qt stylesheet for a theme."""
    token = theme.tokens
    background = rgba(token["background"])
    surface = rgba(token["surface"])
    activity_bar = rgba(token["activity_bar"])
    elevated = rgba(token["elevated"])
    border = rgba(token["border"])
    focus = rgba(token["focus"])
    accent = rgba(token["accent"])
    accent_hover = rgba(token["accent_hover"])
    selection = rgba(token["selection"])
    text = rgba(token["text"])
    text_strong = rgba(token["text_strong"])
    text_muted = rgba(token["text_muted"])
    link = rgba(token["link"])
    return f"""
QWidget {{
    background-color: {background};
    color: {text};
    selection-background-color: {selection};
    selection-color: {text_strong};
}}
QDialog, QMainWindow, QTabWidget::pane {{
    background-color: {surface};
}}
QTabWidget::pane {{
    border: 1px solid {border};
    top: -1px;
}}
QTabBar::tab {{
    background-color: {background};
    color: {text_muted};
    border: 1px solid {border};
    padding: 6px 14px;
}}
QTabBar::tab:selected {{
    background-color: {surface};
    color: {text_strong};
    border-bottom: 2px solid {accent};
}}
QTabBar::tab:hover {{
    color: {text_strong};
}}
QGroupBox {{
    border: 1px solid {border};
    margin-top: 12px;
    padding-top: 8px;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 8px;
    color: {text_muted};
}}
QPushButton {{
    background-color: {elevated};
    color: {text};
    border: 1px solid {border};
    padding: 5px 12px;
}}
QPushButton:hover {{
    border-color: {accent_hover};
    color: {text_strong};
}}
QPushButton:default {{
    background-color: {accent};
    color: {text_strong};
    border-color: {accent};
}}
QPushButton:disabled {{
    color: {text_muted};
    border-color: {border};
}}
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: {elevated};
    color: {text};
    border: 1px solid {border};
    padding: 3px 6px;
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus,
QSpinBox:focus, QDoubleSpinBox:focus {{
    border-color: {focus};
}}
QComboBox QAbstractItemView {{
    background-color: {elevated};
    color: {text};
    selection-background-color: {selection};
}}
QListWidget, QTreeWidget, QTableWidget {{
    background-color: {surface};
    alternate-background-color: {elevated};
    border: 1px solid {border};
}}
QHeaderView::section {{
    background-color: {elevated};
    color: {text_muted};
    border: 1px solid {border};
    padding: 3px;
}}
QLabel {{
    background: transparent;
}}
QLabel[role="muted"] {{
    color: {text_muted};
}}
QLabel[role="title"] {{
    color: {text_strong};
    font-size: 14pt;
}}
QLabel[role="error"] {{
    color: {rgba(token["error"])};
}}
QLabel[role="warning"] {{
    color: {rgba(token["warning"])};
}}
QLabel[role="success"] {{
    color: {rgba(token["success"])};
}}
QStatusBar, QToolBar {{
    background-color: {activity_bar};
    color: {text_muted};
    border-top: 1px solid {border};
}}
QToolTip {{
    background-color: {elevated};
    color: {text};
    border: 1px solid {border};
}}
QScrollBar:vertical, QScrollBar:horizontal {{
    background-color: {background};
}}
QScrollBar::handle {{
    background-color: {border};
}}
QCheckBox, QRadioButton {{
    background: transparent;
}}
QCheckBox::indicator, QRadioButton::indicator {{
    border: 1px solid {border};
    background-color: {elevated};
}}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background-color: {accent};
    border-color: {accent};
}}
QMenu {{
    background-color: {elevated};
    border: 1px solid {border};
}}
QMenu::item:selected {{
    background-color: {selection};
    color: {text_strong};
}}
a, QLabel[link="true"] {{
    color: {link};
}}
"""


__all__ = ["stylesheet"]
