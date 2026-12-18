"""The application stylesheet, generated from theme tokens and nothing else.

Every rule below reads a token, converts it through :func:`coachhud.delivery.qtutil.rgba`
so the ``#RRGGBBAA`` order of the theme files becomes a Qt ``rgba()``, and paints a
surface. That is what makes the theme picker and the token editor real: changing a
token changes the window, because no widget carries its own colour.

The visual language is one: the dark Visual Studio blue canvas, panels a shade above it,
a blue accent for the one action that matters on a screen, pills for state, cards with a
soft radius,
and a monospace surface for anything the model or a process printed. Sizes are expressed
in points and in padding, never in fixed pixel widths, so the pseudo-locale (+30%) and a
long translation wrap instead of clipping.

The overlay channels have their own stylesheets (:mod:`coachhud.delivery.panel`) and
keep them: an in-game panel needs more opacity than a desktop window.
"""

from __future__ import annotations

from coachhud.delivery.qtutil import rgba
from coachhud.theme import Theme

#: The one font stack the whole window uses. Qt falls back to the system sans-serif.
BASE_FONT_SIZE = "11pt"
MONO_FONT_SIZE = "9.5pt"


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
    # Derived shades: a tint of a token over the panel, never a new literal colour.
    accent_soft = rgba(token["accent"], 0.14)
    accent_line = rgba(token["accent"], 0.42)
    error_soft = rgba(token["error"], 0.16)
    warning_soft = rgba(token["warning"], 0.16)
    success_soft = rgba(token["success"], 0.16)
    raised = rgba(token["elevated"], 0.85)
    return f"""
QWidget {{
    background-color: transparent;
    color: {text};
    font-size: {BASE_FONT_SIZE};
    selection-background-color: {selection};
    selection-color: {text_strong};
}}
QWidget#appRoot, QMainWindow, QDialog {{
    background-color: {background};
}}
QScrollArea, QAbstractScrollArea {{
    background: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}

/* ---------- top bar ---------- */
QFrame#topbar {{
    background-color: {activity_bar};
    border: none;
    border-bottom: 1px solid {border};
}}
QLabel#brandTitle {{
    color: {text_strong};
    font-size: 17pt;
    font-weight: 700;
    letter-spacing: 0.5px;
}}
QLabel#brandMark {{
    color: {accent};
    font-size: 17pt;
    font-weight: 700;
    letter-spacing: 2px;
}}
QLabel#brandTagline {{
    color: {text_muted};
    font-size: 10pt;
}}

/* ---------- cards and sections ---------- */
QFrame#card, QFrame#hero {{
    background-color: {surface};
    border: 1px solid {border};
    border-radius: 12px;
}}
QFrame#hero:hover {{
    border-color: {accent_line};
}}
QFrame#hero[selected="true"] {{
    background-color: {selection};
    border: 1px solid {accent_line};
}}
QFrame#banner {{
    background-color: {warning_soft};
    border: 1px solid {rgba(token["warning"], 0.45)};
    border-radius: 10px;
}}
QFrame#composer {{
    background-color: {elevated};
    border: 1px solid {border};
    border-radius: 12px;
}}
/* The continuous-mode bar is the product's main control: it gets its own surface so the
   state line and the Stop/Start switch stay visible instead of blending into the page. */
QFrame#coachBar {{
    background-color: {accent_soft};
    border: 1px solid {accent_line};
    border-radius: 10px;
}}
QLabel#coachState {{
    color: {text_strong};
    font-weight: 600;
}}
QGroupBox {{
    background-color: {surface};
    border: 1px solid {border};
    border-radius: 10px;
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
    font-size: 12pt;
    font-weight: 600;
}}
QLabel#sectionTitle {{
    color: {text_muted};
    font-size: 9.5pt;
    font-weight: 700;
    letter-spacing: 1px;
}}

/* ---------- buttons ---------- */
QPushButton {{
    background-color: {elevated};
    color: {text};
    border: 1px solid {border};
    border-radius: 8px;
    padding: 8px 15px;
    font-size: {BASE_FONT_SIZE};
}}
QPushButton:hover {{
    background-color: {raised};
    border-color: {accent_line};
    color: {text_strong};
}}
QPushButton:pressed {{
    background-color: {selection};
}}
QPushButton:focus {{
    border-color: {focus};
}}
QPushButton[variant="primary"] {{
    background-color: {selection};
    color: {accent};
    border: 1px solid {accent_line};
    font-weight: 600;
    padding: 9px 18px;
}}
QPushButton[variant="primary"]:hover {{
    background-color: {accent_soft};
    border-color: {accent};
    color: {accent_hover};
}}
QPushButton[variant="ghost"] {{
    background-color: transparent;
    border: 1px solid transparent;
    color: {text_muted};
}}
QPushButton[variant="ghost"]:hover {{
    background-color: {elevated};
    border-color: {border};
    color: {text_strong};
}}
/* An attribute selector outranks ``QPushButton:disabled``, so without this rule a ghost
   button that cannot be pressed looked exactly like one that can. */
QPushButton[variant="ghost"]:disabled {{
    background-color: transparent;
    border-color: transparent;
    color: {rgba(token["text_muted"], 0.45)};
}}
QPushButton[variant="danger"] {{
    background-color: {error_soft};
    border: 1px solid {rgba(token["error"], 0.5)};
    color: {error};
}}
QPushButton[variant="option"] {{
    background-color: {elevated};
    border: 1px solid {border};
    border-radius: 10px;
    padding: 12px 14px;
    text-align: left;
    font-size: {BASE_FONT_SIZE};
}}
QPushButton[variant="option"]:checked, QPushButton[variant="option"][selected="true"] {{
    background-color: {selection};
    border: 1px solid {accent_line};
    color: {text_strong};
}}
QPushButton:disabled {{
    background-color: {surface};
    color: {text_muted};
    border-color: {border};
}}
QPushButton[variant="primary"]:disabled {{
    background-color: {surface};
    color: {text_muted};
    border-color: {border};
}}

/* ---------- inputs ---------- */
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: {elevated};
    color: {text};
    border: 1px solid {border};
    border-radius: 8px;
    padding: 7px 10px;
    font-size: {BASE_FONT_SIZE};
}}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{
    border-color: {rgba(token["text_muted"], 0.55)};
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus,
QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1px solid {focus};
}}
QLineEdit[invalid="true"] {{
    border: 1px solid {error};
}}
QLineEdit#composerInput {{
    background-color: transparent;
    border: none;
    padding: 6px 4px;
    font-size: 11.5pt;
}}
QComboBox::drop-down {{
    border: none;
    width: 20px;
}}
QComboBox QAbstractItemView {{
    background-color: {elevated};
    color: {text};
    border: 1px solid {border};
    border-radius: 8px;
    selection-background-color: {selection};
    selection-color: {text_strong};
    padding: 4px;
}}
QPlainTextEdit#answer {{
    background-color: {background};
    color: {text};
    border: 1px solid {border};
    border-radius: 10px;
    font-size: 11.5pt;
    padding: 12px 14px;
}}
QPlainTextEdit#logView {{
    background-color: {background};
    color: {text_muted};
    border: 1px solid {border};
    border-radius: 8px;
    font-family: "Consolas", "DejaVu Sans Mono", monospace;
    font-size: {MONO_FONT_SIZE};
    padding: 8px 10px;
}}
QPlainTextEdit#mono {{
    font-family: "Consolas", "DejaVu Sans Mono", monospace;
    font-size: {MONO_FONT_SIZE};
}}

/* ---------- lists, tables, navigation ---------- */
QListWidget, QTreeWidget, QTableWidget {{
    background-color: {surface};
    alternate-background-color: {elevated};
    border: 1px solid {border};
    border-radius: 10px;
    padding: 4px;
}}
QListWidget#navList {{
    background-color: transparent;
    border: none;
    padding: 2px;
}}
QListWidget#navList::item {{
    padding: 6px 10px;
    border-radius: 8px;
    color: {text_muted};
}}
QListWidget#navList::item:hover {{
    background-color: {elevated};
    color: {text_strong};
}}
QListWidget#navList::item:selected {{
    background-color: {selection};
    color: {accent};
    font-weight: 600;
}}
QListWidget#navList::item:disabled {{
    color: {text_muted};
    font-size: 9pt;
    font-weight: 700;
    letter-spacing: 1px;
    padding: 11px 10px 2px 10px;
}}
QTreeView::item, QListView::item {{
    padding: 5px 6px;
    border-radius: 6px;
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
    padding: 7px 6px;
    font-weight: 600;
}}

/* ---------- labels ---------- */
QLabel {{
    background: transparent;
}}
QLabel[role="muted"] {{
    color: {text_muted};
}}
QLabel[role="lead"] {{
    color: {text_muted};
    font-size: 11.5pt;
}}
QLabel[role="title"] {{
    color: {text_strong};
    font-size: 19pt;
    font-weight: 700;
}}
QLabel[role="subtitle"] {{
    color: {text_muted};
    font-size: 10.5pt;
}}
QLabel[role="strong"] {{
    color: {text_strong};
    font-weight: 600;
}}
QLabel[role="pill"] {{
    background-color: {elevated};
    color: {text_muted};
    border: 1px solid {border};
    border-radius: 11px;
    padding: 4px 12px;
}}
QLabel[role="pill"][state="ok"] {{
    background-color: {success_soft};
    color: {success};
    border-color: {rgba(token["success"], 0.45)};
}}
QLabel[role="pill"][state="idle"] {{
    background-color: {warning_soft};
    color: {warning};
    border-color: {rgba(token["warning"], 0.45)};
}}
QLabel[role="badge"] {{
    background-color: {elevated};
    color: {text_muted};
    border: 1px solid {border};
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 9.5pt;
}}
QLabel[role="badge"][state="ok"] {{
    color: {success};
    border-color: {rgba(token["success"], 0.45)};
}}
QLabel[role="badge"][state="warn"] {{
    color: {warning};
    border-color: {rgba(token["warning"], 0.45)};
}}
QLabel[role="badge"][state="off"] {{
    color: {text_muted};
    border-color: {border};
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
QLabel[role="link"] {{
    color: {link};
}}

/* ---------- progress, sliders, checkboxes ---------- */
QProgressBar {{
    background-color: {elevated};
    border: 1px solid {border};
    border-radius: 6px;
    height: 10px;
    text-align: center;
    color: {text_muted};
}}
QProgressBar::chunk {{
    background-color: {accent};
    border-radius: 5px;
}}
QCheckBox, QRadioButton {{
    background: transparent;
    spacing: 9px;
    padding: 3px 0;
}}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 17px;
    height: 17px;
    border: 1px solid {border};
    border-radius: 5px;
    background-color: {elevated};
}}
QRadioButton::indicator {{
    border-radius: 9px;
}}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{
    border-color: {accent_hover};
}}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background-color: {accent};
    border-color: {accent};
}}
QCheckBox:disabled, QRadioButton:disabled {{
    color: {text_muted};
}}

/* ---------- chrome ---------- */
QTabWidget::pane {{
    background-color: {surface};
    border: 1px solid {border};
    border-radius: 10px;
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
    padding: 9px 16px;
    margin-right: 2px;
}}
QTabBar::tab:selected {{
    background-color: {surface};
    color: {text_strong};
    border-bottom: 2px solid {accent};
}}
QTabBar::tab:hover:!selected {{
    color: {text_strong};
    background-color: {elevated};
}}
QSplitter::handle {{
    background-color: transparent;
}}
QSplitter::handle:horizontal {{
    width: 14px;
}}
QSplitter::handle:vertical {{
    height: 12px;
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
    border-radius: 6px;
    padding: 5px 8px;
}}
QMenu {{
    background-color: {elevated};
    border: 1px solid {border};
    border-radius: 8px;
    padding: 5px;
}}
QMenu::item {{
    padding: 7px 20px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background-color: {selection};
    color: {text_strong};
}}
QFrame#divider {{
    background-color: {border};
    max-height: 1px;
    border: none;
}}
QFrame#onboardingFooter {{
    background-color: {activity_bar};
    border-top: 1px solid {border};
    border-radius: 0px;
}}

/* ---------- scrollbars ---------- */
QScrollBar:vertical {{
    background-color: transparent;
    width: 11px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background-color: {rgba(token["border"], 1.0)};
    border-radius: 5px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background-color: {text_muted};
}}
QScrollBar:horizontal {{
    background-color: transparent;
    height: 11px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background-color: {border};
    border-radius: 5px;
    min-width: 28px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0;
    height: 0;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent;
}}
a, QLabel[link="true"] {{
    color: {link};
}}
"""


__all__ = ["BASE_FONT_SIZE", "MONO_FONT_SIZE", "stylesheet"]
