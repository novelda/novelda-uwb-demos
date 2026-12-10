# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""Plot tiles of the plotter windows. A tile is a rounded box with a title row and a pyqtgraph
plot. LinePlot and HeatmapTile show the values under the mouse in the title row, and a click
pins a marker that stays on the same position while new frames come in."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from NoveldaUtils.plotui import theme as th

# the hover readout is updated at most this often
HOVER_RATE_HZ = 30


def _dot(color: str) -> str:
    return f"<span style='color:{color}'>&#9679;</span>"


def fmt_value(value, fmt: str) -> str:
    if value is None or not np.isfinite(value):
        return "-"
    return fmt.format(value)


class PlotTile(QFrame):
    """A rounded box with a title, a subtitle and a readout on the right, over its content."""

    def __init__(self, title: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("Tile")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(2)
        head = QHBoxLayout()
        head.setContentsMargins(4, 0, 4, 0)
        head.setSpacing(8)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("TileTitle")
        self.sub_label = QLabel()
        self.sub_label.setObjectName("TileSub")
        self.readout_label = QLabel()
        self.readout_label.setObjectName("TileSub")
        self.readout_label.setTextFormat(Qt.RichText)
        self.readout_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.readout_label.setMinimumWidth(10)
        self.readout_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        head.addWidget(self.title_label)
        head.addWidget(self.sub_label)
        head.addWidget(self.readout_label, 1)
        self.tools = QHBoxLayout()
        self.tools.setSpacing(4)
        head.addLayout(self.tools)
        lay.addLayout(head)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(self.body, 1)
        self._readout = ""
        # the (x, y) of the plot under the mouse, None when the mouse is not over it
        self.hover: tuple[float, float] = None

    def set_title(self, title: str, sub: str = None):
        self.title_label.setText(title)
        if sub is not None:
            self.sub_label.setText(sub)

    def set_readout(self, html: str):
        if html != self._readout:
            self._readout = html
            self.readout_label.setText(html)

    def add_plot(self) -> pg.PlotItem:
        """A pyqtgraph plot without auto range as the content of the tile. A mouse move over it or
        out of it sets self.hover and calls on_hover, a single click calls on_click."""
        self.pw = pg.PlotWidget()
        self.pw.setBackground(th.PLOT_BG)
        self.pw.setFocusPolicy(Qt.ClickFocus)
        self.plot = self.pw.getPlotItem()
        self.plot.getViewBox().setDefaultPadding(0.0)
        self.plot.enableAutoRange(enable=False)
        self.body.addWidget(self.pw)
        self._proxy = pg.SignalProxy(self.pw.scene().sigMouseMoved, rateLimit=HOVER_RATE_HZ, slot=self._mouse_moved)
        self.pw.scene().sigMouseClicked.connect(self._mouse_clicked)
        self.pw.leaveEvent = self._mouse_left
        return self.plot

    def on_hover(self):
        """The mouse moved over the plot or left it."""

    def on_click(self, x: float, y: float, button):
        """A single click at x, y of the plot."""

    def _mouse_moved(self, args):
        vb = self.plot.getViewBox()
        if vb.sceneBoundingRect().contains(args[0]):
            p = vb.mapSceneToView(args[0])
            self.hover = (p.x(), p.y())
        else:
            self.hover = None
        self.on_hover()

    def _mouse_left(self, event):
        type(self.pw).leaveEvent(self.pw, event)
        self.hover = None
        self.on_hover()

    def _mouse_clicked(self, event):
        vb = self.plot.getViewBox()
        if not event.double() and vb.sceneBoundingRect().contains(event.scenePos()):
            p = vb.mapSceneToView(event.scenePos())
            self.on_click(p.x(), p.y(), event.button())


class LinePlot(PlotTile):
    """Lines over a common x axis, for example power over range. The vertical line under the
    mouse shows the value of every line in the title row, a click pins it, a right click or
    Escape removes the pin, A / D move it."""

    def __init__(self, title: str, x_label: str, x_unit: str, y_label: str, y_unit: str,
                 x_fmt: str = "{:.2f}", y_fmt: str = "{:.1f}", index_name: str = None, parent=None):
        super().__init__(title, parent)
        self.x_label, self.x_unit, self.y_unit = x_label, x_unit, y_unit
        self.x_fmt, self.y_fmt = x_fmt, y_fmt
        self.index_name = index_name
        self.add_plot()
        th.style_plot(self.plot, x_label, x_unit, y_label, y_unit)

        self.legend = pg.LegendItem(offset=(-6, 6), labelTextColor=th.TEXT, labelTextSize="8pt",
                                    brush=pg.mkBrush(th.color_alpha(th.SURFACE, 215)), pen=pg.mkPen(th.BORDER))
        self.legend.setParentItem(self.plot.getViewBox())
        self.legend.setZValue(50)

        # key -> (item, name, color, readout)
        self.series: dict = {}
        self.order: list = []

        self.hover_line = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen(th.MUTED, width=1, style=Qt.DashLine))
        self.hover_line.setZValue(40)
        self.hover_line.hide()
        self.plot.addItem(self.hover_line, ignoreBounds=True)
        self.pin_line = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen(th.TEXT, width=1))
        self.pin_line.setZValue(41)
        self.pin_line.hide()
        self.plot.addItem(self.pin_line, ignoreBounds=True)
        self.pin_dots = pg.ScatterPlotItem(size=9, pen=pg.mkPen(th.PLOT_BG, width=2))
        self.pin_dots.setZValue(42)
        self.plot.addItem(self.pin_dots, ignoreBounds=True)

        self.pin_x: float = None

    # ------------------------------------------------------------------ series

    def add_series(self, key, name: str, color: str, width: float = 2.0, style=None, z: int = 0,
                   readout: bool = True, legend: bool = True) -> pg.PlotDataItem:
        pen = pg.mkPen(color, width=width)
        if style is not None:
            pen.setStyle(style)
        item = pg.PlotDataItem(pen=pen, antialias=True)
        if pen.style() == Qt.PenStyle.SolidLine:
            # Qt paints a smooth line that is wider than 1 pixel as one outline, which takes
            # several ms for a noisy line. Painted segment by segment it looks the same and is
            # about 5 times faster. A dashed line needs the outline, its dashes go over the segments.
            item.curve.setSegmentedLineMode("on")
        item.setZValue(z)
        self.plot.addItem(item)
        if legend:
            self.legend.addItem(item, name)
        self.series[key] = (item, name, color, readout)
        self.order.append(key)
        return item

    def has_series(self, key) -> bool:
        return key in self.series

    def remove_series(self, key):
        entry = self.series.pop(key, None)
        if entry is None:
            return
        self.order.remove(key)
        self.legend.removeItem(entry[0])
        self.plot.removeItem(entry[0])

    def set_data(self, key, x, y):
        self.series[key][0].setData(x, y)

    def set_x_range(self, lo: float, hi: float):
        self.plot.setXRange(float(lo), float(hi), padding=0)

    def set_y_range(self, lo: float, hi: float):
        self.plot.setYRange(float(lo), float(hi), padding=0)

    def y_extent(self) -> tuple[float, float]:
        """The lowest and the highest value of the shown lines in the visible x range, (inf, -inf)
        without any."""
        x0, x1 = self.plot.viewRange()[0]
        lo, hi = np.inf, -np.inf
        for item, *_ in self.series.values():
            if not item.isVisible():
                continue
            x, y = item.getData()
            if x is None or not len(x):
                continue
            mask = (x >= x0) & (x <= x1)
            if mask.any():
                yy = y[mask]
                yy = yy[np.isfinite(yy)]
                if yy.size:
                    lo, hi = min(lo, float(yy.min())), max(hi, float(yy.max()))
        return lo, hi

    def auto_y(self, extent: tuple[float, float] = None, margin: float = 0.08):
        """Fit the y axis to the lines in the visible x range, or to extent."""
        lo, hi = extent if extent is not None else self.y_extent()
        if np.isfinite(lo) and np.isfinite(hi):
            span = hi - lo
            pad = span * margin if span > 0 else (abs(hi) * 0.1 or 1.0)
            self.set_y_range(lo - pad, hi + pad)

    # ----------------------------------------------------------------- readout

    def _values_at(self, x: float):
        """(name, color, x of the point, y, index, key) of every shown line at the point nearest x."""
        out = []
        for key in self.order:
            item, name, color, readout = self.series[key]
            if not readout or not item.isVisible():
                continue
            xd, yd = item.getData()
            if xd is None or not len(xd):
                continue
            i = int(np.searchsorted(xd, x))
            if i >= len(xd) or (i > 0 and abs(xd[i - 1] - x) <= abs(xd[i] - x)):
                i -= 1
            i = max(i, 0)
            out.append((name, color, float(xd[i]), float(yd[i]), i, key))
        return out

    def _readout_html(self, x: float, pinned: bool) -> str:
        values = self._values_at(x)
        if not values:
            return ""
        xp, inx = values[0][2], values[0][4]
        head = f"<b style='color:{th.TEXT}'>{self.x_fmt.format(xp)} {self.x_unit}</b>"
        if self.index_name:
            head += f" ({self.index_name} {inx})"
        if pinned:
            head = "&#128204; " + head
        parts = [f"{_dot(color)} {name} <b style='color:{th.TEXT}'>{fmt_value(y, self.y_fmt)}</b>"
                 for name, color, _, y, _, _ in values]
        return head + " &nbsp; " + " &nbsp; ".join(parts) + f" {self.y_unit}"

    def refresh_readout(self):
        """After new data: the pin dots follow the lines, the readout shows the new values."""
        if self.pin_x is not None:
            values = self._values_at(self.pin_x)
            self.pin_dots.setData([v[2] for v in values], [v[3] for v in values],
                                  brush=[pg.mkBrush(v[1]) for v in values])
        x = self.pin_x if self.hover is None else self.hover[0]
        self.set_readout("" if x is None else self._readout_html(x, self.hover is None))

    def on_hover(self):
        if self.hover is not None:
            self.hover_line.setPos(self.hover[0])
        self.hover_line.setVisible(self.hover is not None)
        self.refresh_readout()

    def on_click(self, x: float, y: float, button):
        if button == Qt.RightButton:
            self.clear_pin()
        elif button == Qt.LeftButton:
            values = self._values_at(x)
            if values:
                self.set_pin(values[0][2])

    def set_pin(self, x: float):
        self.pin_x = x
        self.pin_line.setPos(x)
        self.pin_line.show()
        self.pin_dots.show()
        self.refresh_readout()

    def clear_pin(self):
        self.pin_x = None
        self.pin_line.hide()
        self.pin_dots.hide()
        self.refresh_readout()

    def move_pin(self, direction: int):
        if self.pin_x is None:
            return
        values = self._values_at(self.pin_x)
        if not values:
            return
        # the line the readout starts with, it has data
        xd, _ = self.series[values[0][5]][0].getData()
        i = max(0, min(values[0][4] + direction, len(xd) - 1))
        self.set_pin(float(xd[i]))


def even_axis(values: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
    """Evenly spaced positions for an image axis, an image can only have even steps. For
    unevenly spaced ascending values, for example beam angles, a finer even grid and the index
    of the nearest value for every grid point, else the values and None."""
    if values.size < 3:
        return values, None
    steps = np.diff(values)
    if np.allclose(steps, steps[0], rtol=1e-3) or steps.min() <= 0:
        return values, None
    span = values[-1] - values[0]
    step = max(float(steps.min()), span / 720)
    grid = values[0] + np.arange(int(round(span / step)) + 1) * step
    return grid, np.abs(grid[:, None] - values[None, :]).argmin(axis=1)


class HeatmapTile(PlotTile):
    """An image over two axes, for example power over range and Doppler. The value under the
    mouse is shown in the title row, a click sends cell_clicked with the axis values of the
    cell. Rows of the image are the y axis, columns the x axis."""

    cell_clicked = Signal(float, float)

    def __init__(self, title: str, x_label: str, x_unit: str, y_label: str, y_unit: str,
                 z_unit: str = "dB", x_fmt: str = "{:.2f}", y_fmt: str = "{:.2f}", parent=None):
        super().__init__(title, parent)
        self.x_label, self.x_unit, self.y_label, self.y_unit, self.z_unit = x_label, x_unit, y_label, y_unit, z_unit
        self.x_fmt, self.y_fmt = x_fmt, y_fmt
        self.add_plot()
        th.style_plot(self.plot, x_label, x_unit, y_label, y_unit, grid=False)
        self.image = pg.ImageItem(axisOrder="row-major")
        self.image.setLevels((0.0, 1.0))
        self.plot.addItem(self.image)
        self.x_values = np.zeros(0)
        self.y_values = np.zeros(0)
        # the axis values shown in the readout, the values of set_axes at the even positions
        self._x_shown = np.zeros(0)
        self._y_shown = np.zeros(0)
        self._x_map: np.ndarray = None
        self._y_map: np.ndarray = None
        self.data: np.ndarray = None
        self._rect: QRectF = None
        self._bounds = (0.0, 0.0, 0.0, 0.0)

        pin_pen = pg.mkPen("white", width=1, style=Qt.DashLine)
        self.pin_v = pg.InfiniteLine(angle=90, movable=False, pen=pin_pen)
        self.pin_h = pg.InfiniteLine(angle=0, movable=False, pen=pin_pen)
        for line in (self.pin_v, self.pin_h):
            line.setZValue(20)
            line.hide()
            self.plot.addItem(line, ignoreBounds=True)

    def set_axes(self, x_values: np.ndarray, y_values: np.ndarray):
        """Axis values of the columns and rows, ascending. Unevenly spaced values are drawn on a
        finer even grid, each cell as wide as the space up to the middle to its neighbors."""
        x_values = np.asarray(x_values, dtype=float)
        y_values = np.asarray(y_values, dtype=float)
        self.x_values, self._x_map = even_axis(x_values)
        self.y_values, self._y_map = even_axis(y_values)
        self._x_shown = x_values if self._x_map is None else x_values[self._x_map]
        self._y_shown = y_values if self._y_map is None else y_values[self._y_map]
        dx = self.x_values[1] - self.x_values[0] if self.x_values.size > 1 else 1.0
        dy = self.y_values[1] - self.y_values[0] if self.y_values.size > 1 else 1.0
        self._bounds = (self.x_values[0] - dx / 2, self.x_values[-1] + dx / 2,
                        self.y_values[0] - dy / 2, self.y_values[-1] + dy / 2)
        self._rect = QRectF(self.x_values[0] - dx / 2, self.y_values[0] - dy / 2,
                            dx * self.x_values.size, dy * self.y_values.size)
        if self.data is not None:
            self.image.setRect(self._rect)

    def set_image(self, data: np.ndarray):
        """data has a row per y value and a column per x value."""
        if self._x_map is not None:
            data = data[:, self._x_map]
        if self._y_map is not None:
            data = data[self._y_map, :]
        new_shape = self.data is None or self.data.shape != data.shape
        self.data = data
        self.image.setImage(data, autoLevels=False)
        if new_shape and self._rect is not None:
            self.image.setRect(self._rect)
        self.on_hover()

    def set_view(self, x_range=None, y_range=None):
        if x_range is not None:
            self.plot.setXRange(float(x_range[0]), float(x_range[1]), padding=0)
        if y_range is not None:
            self.plot.setYRange(float(y_range[0]), float(y_range[1]), padding=0)

    def _cell(self, x: float, y: float):
        if self.data is None or not self.x_values.size or not self.y_values.size:
            return None
        x0, x1, y0, y1 = self._bounds
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            return None
        xi = int(np.abs(self.x_values - x).argmin())
        yi = int(np.abs(self.y_values - y).argmin())
        if yi >= self.data.shape[0] or xi >= self.data.shape[1]:
            return None
        return xi, yi

    def on_hover(self):
        cell = None if self.hover is None else self._cell(*self.hover)
        if cell is None:
            self.set_readout("")
            return
        xi, yi = cell
        z = float(self.data[yi, xi])
        self.set_readout(f"{self.y_label} <b style='color:{th.TEXT}'>{self.y_fmt.format(self._y_shown[yi])} {self.y_unit}</b>"
                         f" &nbsp; {self.x_label} <b style='color:{th.TEXT}'>{self.x_fmt.format(self._x_shown[xi])} {self.x_unit}</b>"
                         f" &nbsp; <b style='color:{th.TEXT}'>{fmt_value(z, '{:.1f}')} {self.z_unit}</b>")

    def on_click(self, x: float, y: float, button):
        cell = self._cell(x, y) if button == Qt.LeftButton else None
        if cell is not None:
            self.cell_clicked.emit(float(self._x_shown[cell[0]]), float(self._y_shown[cell[1]]))

    def set_pin(self, x: float | None, y: float | None):
        for line, val in ((self.pin_v, x), (self.pin_h, y)):
            if val is None:
                line.hide()
            else:
                line.setPos(val)
                line.show()


class ColorBar(pg.GraphicsLayoutWidget):
    """A color bar for one or more ImageItems. Dragging its ends changes the levels of all of
    them and sends levels_changed."""

    levels_changed = Signal(float, float)

    def __init__(self, cmap: str, lo: float, hi: float, label: str = "Power (dB)", horizontal: bool = False,
                 background: str = th.BG, parent=None):
        super().__init__(parent)
        self.setBackground(background)
        if horizontal:
            self.setFixedHeight(64)
            self.ci.setContentsMargins(6, 0, 10, 0)
        else:
            self.setFixedWidth(78)
            self.ci.setContentsMargins(0, 8, 4, 8)
        self.bar = pg.ColorBarItem(values=(lo, hi), colorMap=th.colormap(cmap), width=14, interactive=True,
                                   rounding=0.5, pen=th.MUTED, hoverPen=th.ACCENT,
                                   hoverBrush=th.color_alpha(th.ACCENT, 60), colorMapMenu=False,
                                   orientation="horizontal" if horizontal else "vertical")
        self.bar.axis.setTextPen(pg.mkPen(th.MUTED))
        self.bar.axis.setStyle(tickFont=th.tick_font(8))
        self.bar.axis.setLabel(label, color=th.MUTED)
        self.addItem(self.bar)
        self.bar.sigLevelsChanged.connect(lambda bar: self.levels_changed.emit(*bar.levels()))

    def set_images(self, images: list):
        self.bar.setImageItem(images)
        self.bar.setLevels(self.bar.levels())

    def set_levels(self, lo: float, hi: float):
        self.bar.setLevels((float(lo), float(hi)))

    def levels(self) -> tuple[float, float]:
        return tuple(float(v) for v in self.bar.levels())

    def set_colormap(self, cmap: str):
        self.bar.setColorMap(th.colormap(cmap))


class TileGrid(QWidget):
    """Tiles in a grid with a given number of columns."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QGridLayout
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(8)
        self.tiles: list[QWidget] = []

    def set_tiles(self, tiles: list[QWidget], cols: int):
        for tile in self.tiles:
            self.grid.removeWidget(tile)
            if tile not in tiles:
                tile.hide()
        for r in range(self.grid.rowCount()):
            self.grid.setRowStretch(r, 0)
        for c in range(self.grid.columnCount()):
            self.grid.setColumnStretch(c, 0)
        cols = max(1, cols)
        for i, tile in enumerate(tiles):
            self.grid.addWidget(tile, i // cols, i % cols)
            self.grid.setRowStretch(i // cols, 1)
            self.grid.setColumnStretch(i % cols, 1)
            tile.show()
        self.tiles = list(tiles)
