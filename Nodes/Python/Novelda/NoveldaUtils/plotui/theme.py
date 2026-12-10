# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""Style sheet, icons and the pyqtgraph look of the plotter windows, on the colors they share with
the demo launcher (NoveldaUtils/ui_theme.py)."""

import os

os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")

import pyqtgraph as pg
from PySide6.QtCore import QLocale, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QApplication, QGraphicsItem

from NoveldaUtils import ui_theme
from NoveldaUtils.ui_theme import ACCENT, ACCENT_DARK, BAD, BG, BORDER, GOOD, MUTED, SURFACE, SURFACE_2, TEXT, WARN

QLocale.setDefault(QLocale(QLocale.English, QLocale.UnitedStates))

# plot backgrounds, axes and grid
PLOT_BG = "#23272C"
AXIS = "#5A636E"
GRID_ALPHA = 0.12

# categorical series colors in this fixed order, the dark mode steps of the validated
# palette of the dataviz guidelines (blue, orange, aqua, yellow, magenta, green, violet, red)
SERIES = ["#3987E5", "#D95926", "#199E70", "#C98500", "#D55181", "#008300", "#9085E9", "#E66767"]

# the states of the run in the header
LIVE = GOOD
PLAYBACK = ACCENT
PAUSED = MUTED
REC = BAD

# threshold and reference lines in plots
THRESHOLD = BAD
REFERENCE = WARN

# colormaps offered for the heatmaps, the first one is the default
COLORMAPS = ["viridis", "inferno", "magma", "cividis", "CET-L8"]
COLORMAP_NAMES = {"viridis": "Viridis", "inferno": "Inferno", "magma": "Magma",
                  "cividis": "Cividis", "CET-L8": "Blue to yellow"}


def css_rgba(color: str, alpha: int) -> str:
    """A color of this file with transparency, for the style sheets."""
    c = QColor(color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


STYLE_SHEET = f"""
#HeaderSub {{ color: {MUTED}; }}
#Pill {{ border-radius: 10px; padding: 2px 10px; font-weight: 600; color: #101214; }}
#RecBadge {{ border-radius: 10px; padding: 2px 10px; font-weight: 600; color: white; background: {REC}; }}
#StatCaption {{ color: {MUTED}; font-size: 8pt; }}
#StatValue {{ font-size: 11pt; font-weight: 600; }}

#SidePanel {{ background: {SURFACE}; border-left: 1px solid {BORDER}; }}
#Card {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 8px; }}
#CardTitle {{ color: {MUTED}; font-weight: 600; font-size: 8pt; letter-spacing: 1px; }}
#CardBody QLabel {{ background: transparent; }}
#InfoName {{ color: {MUTED}; }}
#Hint {{ color: {MUTED}; font-size: 8pt; }}

#PlotArea {{ background: {BG}; }}
#Tile {{ background: {PLOT_BG}; border: 1px solid {BORDER}; border-radius: 8px; }}
#TileTitle {{ color: {TEXT}; font-weight: 600; }}
#TileSub {{ color: {MUTED}; }}
#Overlay {{ background: {css_rgba(SURFACE, 225)}; border: 1px solid {BORDER}; border-radius: 10px; }}
#OverlayTitle {{ font-size: 15pt; font-weight: 600; }}
#Toast {{ background: {css_rgba(SURFACE_2, 235)}; border: 1px solid {ACCENT_DARK}; border-radius: 8px;
          padding: 8px 14px; }}
#HelpKey {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 4px; padding: 1px 6px;
            font-family: Consolas, monospace; }}

#Transport {{ background: {SURFACE}; border-top: 1px solid {BORDER}; }}
#TimeLabel {{ font-family: Consolas, monospace; color: {TEXT}; }}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTableWidget {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 6px;
    selection-background-color: {ACCENT_DARK}; selection-color: white;
}}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ padding: 3px 6px; min-height: 18px; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {ACCENT}; }}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{
    width: 14px; border: none; background: transparent;
}}
QTableWidget {{ gridline-color: {BORDER}; }}
QHeaderView::section {{ background: {SURFACE_2}; color: {MUTED}; border: none; padding: 3px 6px; }}

QPushButton, QToolButton {{
    background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 6px; padding: 4px 10px;
}}
QPushButton:checked, QToolButton:checked {{ background: {ACCENT_DARK}; border-color: {ACCENT}; color: white; }}
QToolButton#Flat {{ background: transparent; border: 1px solid transparent; padding: 4px; }}
QToolButton#Flat:hover {{ background: {SURFACE_2}; border-color: {BORDER}; }}
QToolButton#Flat:checked {{ background: {SURFACE_2}; border-color: {ACCENT_DARK}; }}
QToolButton#PlayButton {{ background: {ACCENT_DARK}; border: 1px solid {ACCENT}; border-radius: 17px; padding: 6px; }}
QToolButton#PlayButton:hover {{ background: {ACCENT}; }}
QPushButton#LiveButton {{ border-radius: 11px; padding: 3px 12px; font-weight: 600; }}
QPushButton#LiveButton:checked {{ background: #22392B; border-color: {LIVE}; color: {LIVE}; }}
QPushButton#Segment {{ border-radius: 0px; padding: 4px 6px; margin: 0px; }}
QPushButton#Segment[first="true"] {{ border-top-left-radius: 6px; border-bottom-left-radius: 6px; }}
QPushButton#Segment[last="true"] {{ border-top-right-radius: 6px; border-bottom-right-radius: 6px; }}
QPushButton#ChipButton {{ border-radius: 11px; padding: 2px 10px; }}

QSlider::groove:horizontal {{ height: 4px; background: {BORDER}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {TEXT}; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QSlider::handle:horizontal:hover {{ background: white; }}

QSplitter::handle {{ background: {BORDER}; }}
QStatusBar QLabel {{ color: {MUTED}; }}
"""


def apply_theme(app: QApplication):
    ui_theme.apply_theme(app, STYLE_SHEET, base=SURFACE, alternate_base=SURFACE_2)
    pg.setConfigOptions(background=PLOT_BG, foreground=MUTED, antialias=False)


def tick_font(size: int = 9) -> QFont:
    font = QFont()
    font.setPointSize(size)
    return font


def style_plot(plot: pg.PlotItem, x_label: str = None, x_unit: str = None,
               y_label: str = None, y_unit: str = None, grid: bool = True):
    """The common look of a pyqtgraph plot: muted axes, a faint grid, no context menu and no
    auto range button. The units are written in the label, without SI prefixes."""
    plot.setMenuEnabled(False)
    plot.hideButtons()
    for name in ("bottom", "left"):
        axis = plot.getAxis(name)
        axis.setPen(pg.mkPen(AXIS))
        axis.setTextPen(pg.mkPen(MUTED))
        axis.setStyle(tickFont=tick_font(), tickTextOffset=6)
        axis.enableAutoSIPrefix(False)
    if x_label is not None:
        plot.setLabel("bottom", _axis_text(x_label, x_unit), color=MUTED)
    if y_label is not None:
        plot.setLabel("left", _axis_text(y_label, y_unit), color=MUTED)
    if grid:
        plot.showGrid(x=True, y=True, alpha=GRID_ALPHA)
        for name in ("bottom", "left"):
            cache_axis(plot.getAxis(name))


def cache_axis(axis: pg.AxisItem):
    """For an axis with grid lines. The axis draws them over the whole plot, again with every
    repaint of the data, which takes about 2 ms per axis. With the cache Qt keeps the picture of
    the axis and copies it, until the axis changes."""
    axis.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)


def _axis_text(label: str, unit: str | None) -> str:
    return f"{label} ({unit})" if unit else label


def color_alpha(color: str, alpha: int) -> QColor:
    c = QColor(color)
    c.setAlpha(alpha)
    return c


def colormap(name: str) -> pg.ColorMap:
    try:
        return pg.colormap.get(name)
    except Exception:
        return pg.colormap.get("viridis")


# ------------------------------------------------------------------------------- icons

def icon(name: str, color: str = TEXT, size: int = 18) -> QIcon:
    """Small line icons drawn with QPainter, so they do not depend on the fonts of the system."""
    pix = QPixmap(size * 2, size * 2)
    pix.setDevicePixelRatio(2.0)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), 1.6)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    s = float(size)

    def tri(x0, x1, y0, y1, right=True):
        if right:
            return QPolygonF([QPointF(x0, y0), QPointF(x1, (y0 + y1) / 2), QPointF(x0, y1)])
        return QPolygonF([QPointF(x1, y0), QPointF(x0, (y0 + y1) / 2), QPointF(x1, y1)])

    if name == "play":
        p.setBrush(QColor(color))
        p.drawPolygon(tri(s * 0.32, s * 0.78, s * 0.2, s * 0.8))
    elif name == "pause":
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(s * 0.27, s * 0.2, s * 0.15, s * 0.6), 1, 1)
        p.drawRoundedRect(QRectF(s * 0.58, s * 0.2, s * 0.15, s * 0.6), 1, 1)
    elif name in ("step_back", "step_fwd"):
        p.setBrush(QColor(color))
        right = name == "step_fwd"
        if right:
            p.drawPolygon(tri(s * 0.25, s * 0.62, s * 0.25, s * 0.75))
            p.drawLine(QPointF(s * 0.72, s * 0.25), QPointF(s * 0.72, s * 0.75))
        else:
            p.drawPolygon(tri(s * 0.38, s * 0.75, s * 0.25, s * 0.75, right=False))
            p.drawLine(QPointF(s * 0.28, s * 0.25), QPointF(s * 0.28, s * 0.75))
    elif name == "camera":
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.3, s * 0.76, s * 0.52), 2.5, 2.5)
        p.drawRect(QRectF(s * 0.36, s * 0.2, s * 0.28, s * 0.1))
        p.drawEllipse(QPointF(s * 0.5, s * 0.56), s * 0.14, s * 0.14)
    elif name == "panel":
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.18, s * 0.76, s * 0.64), 2.5, 2.5)
        p.drawLine(QPointF(s * 0.6, s * 0.18), QPointF(s * 0.6, s * 0.82))
        for y in (0.34, 0.46, 0.58):
            p.drawLine(QPointF(s * 0.67, s * y), QPointF(s * 0.8, s * y))
    elif name == "help":
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.36, s * 0.36)
        font = QFont()
        font.setPixelSize(int(s * 0.5))
        font.setBold(True)
        p.setFont(font)
        p.drawText(QRectF(0, 0, s, s * 1.02), Qt.AlignCenter, "?")
    elif name == "fullscreen":
        p.setBrush(Qt.NoBrush)
        for x, y, dx, dy in ((0.18, 0.18, 1, 1), (0.82, 0.18, -1, 1), (0.18, 0.82, 1, -1), (0.82, 0.82, -1, -1)):
            p.drawLine(QPointF(s * x, s * y), QPointF(s * (x + 0.2 * dx), s * y))
            p.drawLine(QPointF(s * x, s * y), QPointF(s * x, s * (y + 0.2 * dy)))
    elif name == "stats":
        p.drawLine(QPointF(s * 0.14, s * 0.84), QPointF(s * 0.86, s * 0.84))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        for x, h in ((0.2, 0.32), (0.42, 0.58), (0.64, 0.44)):
            p.drawRoundedRect(QRectF(s * x, s * (0.78 - h), s * 0.16, s * h), 1, 1)
    elif name == "dot":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.22, s * 0.22)
    p.end()
    return QIcon(pix)
