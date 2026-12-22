# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""Colors, palette and the common style sheet of the demo launcher, the plotter windows and the
camera windows. It only needs Qt, so the launcher and the camera windows use it without pyqtgraph."""

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication, QLabel

IMAGES_DIR = Path(__file__).resolve().parents[4] / "Demos" / "Resources" / "Images"
# the window icon, also the icon of the shortcuts that the setup script makes on Windows
ICON_FILE = IMAGES_DIR / "x7_demos_icon.ico"
LOGO_FILE = IMAGES_DIR / "Novelda_logo_hvit_150dpi.png"

BG = "#272B31"
SURFACE = "#2F343B"
SURFACE_2 = "#393F47"
BORDER = "#474F59"
TEXT = "#E6E8EB"
MUTED = "#B8C1CB"
# text of disabled controls, dimmer than MUTED
DISABLED = "#8C96A1"
ACCENT = "#3BA7E0"
ACCENT_DARK = "#256F99"

# states, always shown with a text next to the color
GOOD = "#3FB950"
WARN = "#D9A23B"
BAD = "#F0605A"

# the rules the launcher and the plotter windows share, their own style sheets come after it
BASE_STYLE_SHEET = f"""
QMainWindow, QDialog {{ background: {BG}; }}
QWidget {{ color: {TEXT}; }}
QToolTip {{ background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}
#Header {{ background: {SURFACE}; border-bottom: 1px solid {BORDER}; }}
#HeaderTitle {{ font-size: 14pt; font-weight: 600; }}
#Muted {{ color: {MUTED}; }}
QComboBox QAbstractItemView {{ background: {SURFACE_2}; border: 1px solid {BORDER}; }}

QPushButton:hover, QToolButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {BORDER}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {DISABLED}; background: {SURFACE}; border-color: {SURFACE_2}; }}

QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 5px; min-height: 30px; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 5px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0px; height: 0px; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QStatusBar {{ background: {SURFACE}; color: {MUTED}; border-top: 1px solid {BORDER}; }}
QMenu {{ background: {SURFACE_2}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 5px 18px; border-radius: 4px; }}
QMenu::item:selected {{ background: {ACCENT_DARK}; }}
"""


# monospaced fonts that are easy to read, the first one installed is used. The system
# monospaced font is Courier New on Windows, which is thin and hard to read.
MONO_FAMILIES = ("Cascadia Mono", "Consolas", "Menlo", "SF Mono", "DejaVu Sans Mono",
                 "Noto Sans Mono", "Liberation Mono")


def mono_font() -> QFont:
    """The font of JSON, code and logs, at the size of the UI text."""
    installed = set(QFontDatabase.families())
    family = next((f for f in MONO_FAMILIES if f in installed), None)
    font = QFont(family) if family else QFontDatabase.systemFont(QFontDatabase.FixedFont)
    font.setStyleHint(QFont.Monospace)
    font.setPointSizeF(QApplication.font().pointSizeF())
    return font


# a label with this dynamic property set to True keeps text that can't be selected, for labels
# that do something on a click themselves
NOT_SELECTABLE = "notSelectable"


def not_selectable(label: QLabel) -> QLabel:
    """Keep the text of this label from being selectable, see select_label_text."""
    label.setProperty(NOT_SELECTABLE, True)
    return label


class _SelectableLabels(QObject):
    """Makes the text of a label selectable with the mouse before it is shown the first time."""

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.Type.Polish and isinstance(obj, QLabel) and not obj.property(NOT_SELECTABLE)
                and obj.metaObject().className() != "QTipLabel"):
            obj.setTextInteractionFlags(obj.textInteractionFlags() | Qt.TextInteractionFlag.TextSelectableByMouse)
        return False


_selectable_labels = _SelectableLabels()


def select_label_text(app: QApplication):
    """Make the text of all labels of the application selectable, so it can be copied. Tooltips
    and labels marked with not_selectable stay as they are."""
    app.installEventFilter(_selectable_labels)


def apply_theme(app: QApplication, style_sheet: str, base: str, alternate_base: str):
    """The Fusion style with the dark palette, BASE_STYLE_SHEET and then style_sheet. base is the
    background of text fields and lists, alternate_base the one of alternating rows. The text of
    all labels becomes selectable, see select_label_text."""
    select_label_text(app)
    app.setStyle("Fusion")
    pal = QPalette()
    for role, color in ((QPalette.Window, BG), (QPalette.Base, base), (QPalette.AlternateBase, alternate_base),
                        (QPalette.Button, SURFACE_2), (QPalette.ToolTipBase, SURFACE_2),
                        (QPalette.WindowText, TEXT), (QPalette.Text, TEXT), (QPalette.ButtonText, TEXT),
                        (QPalette.ToolTipText, TEXT), (QPalette.Highlight, ACCENT_DARK),
                        (QPalette.HighlightedText, "#FFFFFF"), (QPalette.Link, ACCENT),
                        (QPalette.PlaceholderText, MUTED)):
        pal.setColor(role, QColor(color))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor(DISABLED))
    app.setPalette(pal)
    app.setStyleSheet(BASE_STYLE_SHEET + style_sheet)
