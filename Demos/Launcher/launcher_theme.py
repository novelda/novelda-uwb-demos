# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""Colors and style sheet of the demo launcher, on the theme it shares with the plotter windows."""

from PySide6.QtWidgets import QApplication

from NoveldaUtils import ui_theme
from NoveldaUtils.ui_theme import (ACCENT, ACCENT_DARK, BAD, BG, BORDER, DISABLED, GOOD, MUTED, SURFACE, SURFACE_2,
                            TEXT, WARN)

# colors of the states of checks and preset rows
STATE_COLORS = {
    "ok": GOOD,
    "warn": WARN,
    "error": BAD,
    "info": "#9AA4AF",
    "pending": "#9AA4AF",
}

STYLE_SHEET = f"""
#Sidebar {{ background: {SURFACE}; border-right: 1px solid {BORDER}; }}
#Card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; }}
#DemoTitle {{ font-size: 17pt; font-weight: 600; }}
#PresetTitle {{ font-size: 13pt; font-weight: 600; }}
#SectionTitle {{ color: {MUTED}; font-weight: 600; }}
#Badge {{ background: {SURFACE_2}; color: {MUTED}; border-radius: 9px; padding: 2px 9px; }}
#Banner {{ background: #3A2F1C; border: 1px solid {WARN}; border-radius: 6px; }}

QLineEdit, QPlainTextEdit, QComboBox, QTreeWidget {{
    background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 6px;
    selection-background-color: {ACCENT_DARK}; selection-color: white;
}}
QLineEdit, QComboBox {{ padding: 4px 6px; }}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {ACCENT}; }}

QPushButton, QToolButton {{
    background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 6px; padding: 5px 12px;
}}
QToolButton::menu-indicator {{ image: none; }}

QPushButton#RunButton {{
    background: #238636; border: 1px solid #2EA043; color: white; font-weight: 600; padding: 7px 24px;
}}
QPushButton#RunButton:hover {{ background: #2EA043; }}
QPushButton#RunButton:disabled {{ background: #22392B; border-color: #2A4733; color: #8A9A8E; }}
QPushButton#StopButton {{
    background: #8E2C2A; border: 1px solid #DA3633; color: white; font-weight: 600; padding: 7px 18px;
}}
QPushButton#StopButton:hover {{ background: #B62F2C; }}
QPushButton#StopButton:disabled {{ background: {SURFACE}; border-color: {SURFACE_2}; color: {DISABLED}; }}
QPushButton#Chip {{ border-radius: 13px; padding: 4px 12px; background: {SURFACE_2}; }}

/* the indentation (branch) is colored like the item, so a row is one solid bar */
QTreeWidget {{ padding: 2px; outline: none; show-decoration-selected: 1; }}
QTreeWidget::item {{ padding: 4px 2px; }}
QTreeWidget::item:hover:!selected, QTreeWidget::branch:hover:!selected {{ background: {BORDER}; }}
QTreeWidget::item:selected, QTreeWidget::branch:selected {{ background: {ACCENT_DARK}; color: white; }}
QTreeWidget#DemoList {{ background: transparent; border: none; }}
QTreeWidget#DemoList::item {{ padding: 7px 6px; }}
QHeaderView::section {{ background: {SURFACE}; color: {MUTED}; border: none; padding: 4px 6px; }}

QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 8px; background: {SURFACE}; top: -1px; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 7px 16px; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover:!selected {{ color: {TEXT}; }}

QSplitter::handle {{ background: {BG}; }}
QSplitter::handle:hover {{ background: {BORDER}; }}
"""


def apply_theme(app: QApplication):
    ui_theme.apply_theme(app, STYLE_SHEET, base=SURFACE_2, alternate_base=SURFACE)


def dot(state: str, text: str = "") -> str:
    """Rich text: a colored dot for a state in STATE_COLORS, and text after it."""
    html = f"<span style='color:{STATE_COLORS.get(state, MUTED)}; font-size:9pt'>&#9679;</span>"
    return f"{html}&nbsp; {text}" if text else html
