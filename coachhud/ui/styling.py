"""The application stylesheet, generated from theme tokens and nothing else.

Every rule below reads a token, converts it through :func:`coachhud.delivery.qtutil.rgba`
so the ``#RRGGBBAA`` order of the theme files becomes a Qt ``rgba()``, and paints a
surface. That is what makes the theme picker and the token editor real: changing a
token changes the window, because no widget carries its own colour.

The shapes follow the same idea: spacing, radius and weights live here, so every
card, input and button of the window shares one visual language, and a screen can
be read at a glance instead of a wall of identical grey boxes.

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
    error = rgba(token["error"])
    warning = rgba(token["warning"])
    success = rgba(token["success"])
    return f"""
QWidget {{
    background-color: transparent;
    color: {text};
    font-size: 10pt;
    selection-background-color: {selection};
    selection-color: {text_strong};
}}
QWidget#appRoot, QDialog, QMainWindow {{
    background-color: {background};
}}
QScrollArea, QAbstractScrollArea {{
    background: transparent;
    border: none;
}}
QTabWidget::pane {{
    background-color: {surface};
}}
QTabWidget::pane {{
    border: 1px solid {border};
    border-radius: 8px;
    top: -1px;
}}
QTabBar {{
    background: transparent;
}}
QTabBar::tab {{
    background: transparent;
    color: {text_muted};
    border: none;
    border-bottom: 2px solid transparent;
    padding: 8px 16px;
    margin-right: 2px;
}}
QTabBar::tab:selected {{
    background-color: {surface};
    color: {text_strong};
    border-bottom: 2px solid {accent};
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}}
QTabBar::tab:hover:!selected {{
    color: {text_strong};
    background-color: {elevated};
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}}
QFrame#card {{
    background-color: {surface};
    border: 1px solid {border};
    border-radius: 8px;
}}
QGroupBox {{
    background-color: {surface};
    border: 1px solid {border};
    border-radius: 8px;
    margin-top: 16px;
    padding: 14px 12px 12px 12px;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    background-color: {surface};
    color: {text_strong};
}}
QLabel#cardTitle {{
    color: {text_strong};
    font-size: 11.5pt;
    font-weight: 600;
}}
QPushButton {{
    background-color: {elevated};
    color: {text};
    border: 1px solid {border};
    border-radius: 6px;
    padding: 7px 14px;
}}
QPushButton:hover {{
    border-color: {accent_hover};
    color: {text_strong};
}}
QPushButton:pressed {{
    background-color: {selection};
}}
QPushButton[variant="primary"] {{
    background-color: {accent};
    color: {text_strong};
    border: 1px solid {accent};
    font-weight: 600;
}}
QPushButton[variant="primary"]:hover {{
    background-color: {accent_hover};
    border-color: {accent_hover};
}}
QPushButton[variant="primary"]:disabled {{
    background-color: {elevated};
    color: {text_muted};
    border-color: {border};
}}
QPushButton:disabled {{
    color: {text_muted};
    border-color: {border};
}}
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: {elevated};
    color: {text};
    border: 1px solid {border};
    border-radius: 6px;
    padding: 6px 9px;
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus,
QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1px solid {focus};
}}
QLineEdit[invalid="true"] {{
    border: 1px solid {error};
}}
QComboBox QAbstractItemView {{
    background-color: {elevated};
    color: {text};
    border: 1px solid {border};
    selection-background-color: {selection};
    padding: 2px;
}}
QPlainTextEdit#answer {{
    background-color: {background};
    font-size: 11pt;
    padding: 10px 12px;
}}
QListWidget, QTreeWidget, QTableWidget {{
    background-color: {surface};
    alternate-background-color: {elevated};
    border: 1px solid {border};
    border-radius: 8px;
    padding: 4px;
}}
QTreeView::item, QListView::item {{
    padding: 4px 6px;
    border-radius: 4px;
}}
QTreeView::item:selected, QListView::item:selected {{
    background-color: {selection};
    color: {text_strong};
}}
QHeaderView::section {{
    background-color: {elevated};
    color: {text_muted};
    border: none;
    border-bottom: 1px solid {border};
    padding: 6px 6px;
    font-weight: 600;
}}
QLabel {{
    background: transparent;
}}
QLabel[role="muted"] {{
    color: {text_muted};
}}
QLabel[role="title"] {{
    color: {text_strong};
    font-size: 18pt;
    font-weight: 700;
}}
QLabel[role="subtitle"] {{
    color: {text_muted};
    font-size: 10.5pt;
}}
QLabel[role="pill"] {{
    background-color: {elevated};
    color: {text_muted};
    border: 1px solid {border};
    border-radius: 10px;
    padding: 3px 12px;
}}
QLabel[role="pill"][state="ok"] {{
    color: {success};
    border-color: {success};
}}
QLabel[role="pill"][state="idle"] {{
    color: {warning};
    border-color: {warning};
}}
QLabel[role="error"] {{
    color: {error};
}}
QLabel[role="warning"] {{
    color: {warning};
}}
QLabel[role="success"] {{
    color: {success};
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
    padding: 4px 6px;
    border-radius: 4px;
}}
QScrollBar:vertical {{
    background-color: transparent;
    width: 12px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background-color: {border};
    border-radius: 4px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background-color: {text_muted};
}}
QScrollBar:horizontal {{
    background-color: transparent;
    height: 12px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background-color: {border};
    border-radius: 4px;
    min-width: 28px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0;
    height: 0;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent;
}}
QCheckBox, QRadioButton {{
    background: transparent;
    spacing: 8px;
}}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 16px;
    height: 16px;
    border: 1px solid {border};
    border-radius: 4px;
    background-color: {elevated};
}}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{
    border-color: {accent_hover};
}}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background-color: {accent};
    border-color: {accent};
}}
QMenu {{
    background-color: {elevated};
    border: 1px solid {border};
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 18px;
    border-radius: 4px;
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
