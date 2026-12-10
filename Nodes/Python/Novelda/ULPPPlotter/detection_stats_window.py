# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
The detection statistics window of the ULPP plotter. Tiles with the main numbers, charts of
where the detections are (range bins, an x, y map), when they came, how long the presence lasted
and how far above the threshold the detections are, and the numbers of every mode in the side
panel. It reads a DetectionStatistics (detection_stats.py) and draws it again once a second while
it is open. Save writes everything to a folder in the recordings folder.
"""

from __future__ import annotations

import re
import threading
from datetime import datetime

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea,
                               QSizePolicy, QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from NoveldaUtils.frame_time import FrameTime
from NoveldaUtils.plotui import theme as th
from NoveldaUtils.plotui.plots import ColorBar, PlotTile, TileGrid
from NoveldaUtils.plotui.widgets import Card, InfoTable, Segmented, Toast

from ULPPPlotter.detection_stats import (CLOSE_TO_THRESHOLD_DB, DURATION_LABELS, MAX_PER_FRAME, MODES,
                                          DetectionStatistics, fmt_duration, fmt_pct, fmt_time,
                                          weighted_median, write_snapshot)
from ULPPPlotter.power_plot import TRIGGER_COLOR
from ULPPPlotter.time_series_plot import mode_color
from ULPPPlotter.top_view_plot import TopViewPlot

HOVER_RATE_HZ = 30
# the activity chart sums the timeline in the shortest of these buckets, in s, that gives at
# most MAX_BUCKETS bars
BUCKETS_S = (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400)
MAX_BUCKETS = 240
# the map shows cells of this many map cells on a side, the first one is the default
MAP_CELL_FACTORS = (2, 1, 4)
BAR_FILL = 0.82


def _dot(color: str) -> str:
    return f"<span style='color:{color}'>&#9679;</span>"


def _b(text) -> str:
    return f"<b style='color:{th.TEXT}'>{text}</b>"


def _bucket_text(bucket_s: int) -> str:
    if bucket_s < 60:
        return f"{bucket_s} s"
    if bucket_s < 3600:
        return f"{bucket_s // 60} min"
    if bucket_s < 86400:
        return f"{bucket_s // 3600} h"
    return "1 day"


def _show_segments(seg: Segmented, visible: dict[str, bool]):
    """Show or hide buttons of seg, the first and the last shown button keep the rounded ends."""
    changed = False
    for key, on in visible.items():
        if seg.buttons[key].isVisibleTo(seg) != on:
            seg.buttons[key].setVisible(on)
            changed = True
    if not changed:
        return
    shown = [btn for btn in seg.buttons.values() if btn.isVisibleTo(seg)]
    for btn in seg.buttons.values():
        btn.setProperty("first", bool(shown) and btn is shown[0])
        btn.setProperty("last", bool(shown) and btn is shown[-1])
        btn.style().unpolish(btn)
        btn.style().polish(btn)


def _hover_proxy(widget, slot):
    """Calls slot with the scene position of the mouse, or None when it leaves widget."""
    proxy = pg.SignalProxy(widget.scene().sigMouseMoved, rateLimit=HOVER_RATE_HZ, slot=lambda args: slot(args[0]))
    leave = widget.leaveEvent

    def left(event):
        leave(event)
        slot(None)

    widget.leaveEvent = left
    return proxy


class KpiTile(QFrame):
    """A caption, a number in large text and a line below it."""

    def __init__(self, caption: str, tooltip: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("Tile")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setToolTip(tooltip)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(2)
        self.caption = QLabel(caption.upper())
        self.caption.setObjectName("CardTitle")
        self.value = QLabel("-")
        self.value.setStyleSheet(f"color: {th.TEXT}; font-size: 17pt; font-weight: 600;")
        self.sub = QLabel("")
        self.sub.setObjectName("TileSub")
        lay.addWidget(self.caption)
        lay.addWidget(self.value)
        lay.addWidget(self.sub)
        self._shown = None

    def set_value(self, caption: str, value: str, sub: str = ""):
        if (caption, value, sub) == self._shown:
            return
        self._shown = (caption, value, sub)
        self.caption.setText(caption.upper())
        self.value.setText(value)
        self.sub.setText(sub)


class BarChart(pg.PlotWidget):
    """Bars over a common x axis, stacked when there are several series. The bar under the mouse
    is lit and its values are shown in the readout of the tile."""

    def __init__(self, tile: PlotTile, x_label: str, x_unit: str | None, y_label: str, zoom: bool = False):
        super().__init__()
        self.tile = tile
        self.setBackground(th.PLOT_BG)
        self.setFocusPolicy(Qt.ClickFocus)
        self.plot = self.getPlotItem()
        th.style_plot(self.plot, x_label, x_unit, y_label)
        self.plot.showGrid(x=False, y=True, alpha=th.GRID_ALPHA)
        self.vb = self.plot.getViewBox()
        self.vb.setDefaultPadding(0.0)
        self.plot.enableAutoRange(enable=False)
        # the wheel and dragging zoom and move the x axis only, the y axis fits the bars
        self.vb.setMouseEnabled(x=zoom, y=False)
        self.zoomed = False
        self.vb.sigRangeChangedManually.connect(self._zoomed)
        self.vb.sigXRangeChanged.connect(lambda *_: self._fit_y())
        self.legend = pg.LegendItem(offset=(-6, 6), labelTextColor=th.TEXT, labelTextSize="8pt",
                                    brush=pg.mkBrush(th.color_alpha(th.SURFACE, 215)), pen=pg.mkPen(th.BORDER))
        self.legend.setParentItem(self.vb)
        self.legend.setZValue(50)
        self.highlight = pg.BarGraphItem(x=[0], height=[0], width=1, brush=th.color_alpha(th.TEXT, 45), pen=None)
        self.highlight.setZValue(20)
        self.highlight.hide()
        self.plot.addItem(self.highlight, ignoreBounds=True)
        self.items: list[pg.BarGraphItem] = []
        self.names: list[str] = []
        self.x = np.zeros(0)
        self.width = 1.0
        self.series: list[tuple[str, str, np.ndarray]] = []
        self.totals = np.zeros(0)
        self.unit = "detections"
        self.describe = str
        self.x_range = (0.0, 1.0)
        self._hover = None
        self._proxy = _hover_proxy(self, self._moved)

    def set_bars(self, x, width: float, series: list[tuple[str, str, np.ndarray]], describe, unit: str = "detections",
                 x_range: tuple[float, float] = None):
        """series are (name, color, counts) stacked in this order, describe(i) is the text of bar i."""
        self.x = np.asarray(x, dtype=float)
        self.width = float(width)
        self.series = series
        self.describe = describe
        self.unit = unit
        names = [name for name, _, _ in series]
        if names != self.names:
            for item in self.items:
                self.legend.removeItem(item)
                self.plot.removeItem(item)
            self.items = [pg.BarGraphItem(x=[0], height=[0], width=1, pen=None) for _ in series]
            for item, name in zip(self.items, names):
                self.plot.addItem(item)
                if len(series) > 1:
                    self.legend.addItem(item, name)
            self.legend.setVisible(len(series) > 1)
            self.names = names
        bottom = np.zeros(self.x.size)
        for item, (_, color, counts) in zip(self.items, series):
            counts = np.asarray(counts, dtype=float)[:self.x.size]
            item.setOpts(x=self.x, height=counts, y0=bottom.copy(), width=self.width * BAR_FILL, brush=pg.mkBrush(color),
                         pen=None)
            bottom += counts
        self.totals = bottom
        if x_range is None:
            x_range = (self.x[0] - self.width / 2, self.x[-1] + self.width / 2) if self.x.size else (0.0, 1.0)
        self.x_range = x_range
        if not self.zoomed:
            self.plot.setXRange(*x_range, padding=0)
        self._fit_y()
        self._show_hover()

    def set_categories(self, labels):
        self.plot.getAxis("bottom").setTicks([[(i, label) for i, label in enumerate(labels)]])

    def reset_view(self):
        self.zoomed = False
        self.plot.setXRange(*self.x_range, padding=0)
        self._fit_y()

    def _zoomed(self, *_):
        self.zoomed = True

    def _fit_y(self):
        if not self.totals.size:
            self.plot.setYRange(0, 1, padding=0)
            return
        x0, x1 = self.vb.viewRange()[0]
        shown = self.totals[(self.x >= x0 - self.width / 2) & (self.x <= x1 + self.width / 2)]
        top = float(shown.max()) if shown.size else 0.0
        self.plot.setYRange(0, max(top, 1.0) * 1.1, padding=0)

    def _moved(self, pos):
        self._hover = None
        if pos is not None and self.vb.sceneBoundingRect().contains(pos) and self.x.size:
            x = self.vb.mapSceneToView(pos).x()
            i = int(np.abs(self.x - x).argmin())
            if abs(self.x[i] - x) <= self.width / 2:
                self._hover = i
        self._show_hover()

    def _show_hover(self):
        i = self._hover
        if i is None or i >= self.x.size:
            self.highlight.hide()
            self.tile.set_readout("")
            return
        top = max(float(self.totals[i]), 0.0)
        self.highlight.setOpts(x=[self.x[i]], height=[self.vb.viewRange()[1][1]], width=self.width, y0=[0])
        self.highlight.show()
        grand = float(self.totals.sum())
        text = _b(self.describe(i)) + " &nbsp; "
        if len(self.series) > 1:
            text += " &nbsp; ".join(f"{_dot(color)} {name} {_b(f'{int(counts[i]):,}')}"
                                    for (name, color, counts), item in zip(self.series, self.items) if item.isVisible())
            text += f" &nbsp; total {_b(f'{int(top):,}')}"
        else:
            text += f"{_b(f'{int(top):,}')} {self.unit}"
        self.tile.set_readout(text + f" ({fmt_pct(top, grand)})")


class RunTimeAxis(pg.DateAxisItem):
    """The time axis of the activity chart, in s. The PC time is shown as dates and times of day.
    The board time is shown as the time since 0, with the ticks on whole minutes and hours of it."""

    def __init__(self, frame_time: FrameTime):
        super().__init__(orientation="bottom")
        self.frame_time = frame_time
        self.local_offset = self.utcOffset

    def tickValues(self, minVal, maxVal, size):
        self.utcOffset = 0 if self.frame_time.is_wall_clock is False else self.local_offset
        return super().tickValues(minVal, maxVal, size)

    def tickStrings(self, values, scale, spacing):
        if self.frame_time.is_wall_clock is not False:
            return super().tickStrings(values, scale, spacing)
        if spacing >= 86400:
            return [f"{v / 86400:g} d" for v in values]
        fmt = "%H:%M:%S.%f" if spacing < 1 else "%H:%M:%S" if spacing < 60 else "%H:%M"
        return [self.frame_time.text(v * 1000, fmt) for v in values]


class ActivityChart(pg.GraphicsLayoutWidget):
    """The run over time in buckets: the part of every bucket in presence (and in Mode 1 in dual
    mode) above, the detections of every bucket below, on the same time axis."""

    def __init__(self, tile: PlotTile, frame_time: FrameTime):
        super().__init__()
        self.tile = tile
        self.frame_time = frame_time
        self.setBackground(th.PLOT_BG)
        self.ci.setSpacing(4)
        self.top = self.addPlot(row=0, col=0)
        self.bottom = self.addPlot(row=1, col=0, axisItems={"bottom": RunTimeAxis(frame_time)})
        self.ci.layout.setRowStretchFactor(0, 2)
        self.ci.layout.setRowStretchFactor(1, 3)
        th.style_plot(self.top, None, None, "Time (%)")
        th.style_plot(self.bottom, None, None, "Detections")
        self.top.getAxis("bottom").setStyle(showValues=False)
        self.top.setXLink(self.bottom)
        for plot in (self.top, self.bottom):
            plot.getViewBox().setDefaultPadding(0.0)
            plot.enableAutoRange(enable=False)
            plot.getViewBox().setMouseEnabled(x=True, y=False)
            plot.getViewBox().sigRangeChangedManually.connect(self._zoomed)
            plot.getAxis("left").setWidth(52)
        self.top.setYRange(0, 105, padding=0)
        self.top.getAxis("left").setTicks([[(0, "0"), (50, "50"), (100, "100")]])
        self.bottom.getViewBox().sigXRangeChanged.connect(lambda *_: self._fit_y())

        self.top_legend = pg.LegendItem(offset=(-6, 4), labelTextColor=th.TEXT, labelTextSize="8pt",
                                        brush=pg.mkBrush(th.color_alpha(th.SURFACE, 215)), pen=pg.mkPen(th.BORDER))
        self.top_legend.setParentItem(self.top.getViewBox())
        self.top_legend.setZValue(50)
        self.presence = pg.PlotDataItem(stepMode="center", fillLevel=0, pen=pg.mkPen(th.GOOD, width=1.5),
                                        brush=pg.mkBrush(th.color_alpha(th.GOOD, 70)))
        self.mode1 = pg.PlotDataItem(stepMode="center", pen=pg.mkPen(mode_color(1), width=2))
        self.top.addItem(self.presence)
        self.top.addItem(self.mode1)
        self.top_legend.addItem(self.presence, "Presence")
        self.bars = {mode: pg.BarGraphItem(x=[0], height=[0], width=1, pen=None, brush=pg.mkBrush(mode_color(mode)))
                     for mode in MODES}
        for item in self.bars.values():
            self.bottom.addItem(item)
        self.lines = [pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen(th.MUTED, width=1, style=Qt.DashLine))
                      for _ in range(2)]
        for plot, line in zip((self.top, self.bottom), self.lines):
            line.setZValue(40)
            line.hide()
            plot.addItem(line, ignoreBounds=True)

        self.data: dict = None
        self.bucket_s = 60
        self.modes: list[int] = []
        self.zoomed = False
        self.x_range = (0.0, 1.0)
        self._hover = None
        self._proxy = _hover_proxy(self, self._moved)

    def set_data(self, stats: DetectionStatistics, modes: list[int]):
        span_s = max(stats.tl_len, 1)
        self.bucket_s = next((b for b in BUCKETS_S if span_s / b <= MAX_BUCKETS), BUCKETS_S[-1])
        data = stats.timeline(self.bucket_s)
        self.data = data
        self.modes = modes
        start = data["start_s"]
        edges = np.append(start, start[-1] + self.bucket_s) if start.size else np.zeros(0)
        covered = data["covered_ms"].astype(float)
        with np.errstate(divide="ignore", invalid="ignore"):
            self.presence_pct = np.where(covered > 0, 100.0 * data["presence_ms"] / covered, 0.0)
            self.mode1_pct = np.where(covered > 0, 100.0 * data["mode1_ms"] / covered, 0.0)
        self.presence.setData(edges, self.presence_pct)
        dual = len(modes) > 1
        self.mode1.setData(edges, self.mode1_pct)
        self.mode1.setVisible(dual)
        self.top_legend.removeItem(self.mode1)
        if dual:
            self.top_legend.addItem(self.mode1, "Mode 1")
        bottom = np.zeros(start.size)
        centers = start + self.bucket_s / 2
        for mode, item in self.bars.items():
            counts = data[f"detections_mode{mode}"].astype(float)
            item.setOpts(x=centers, height=counts, y0=bottom.copy(), width=self.bucket_s * BAR_FILL)
            item.setVisible(mode in modes)
            bottom += counts
        self.totals = bottom
        self.x_range = (float(edges[0]), float(edges[-1])) if edges.size else (0.0, 1.0)
        if not self.zoomed:
            self.bottom.setXRange(*self.x_range, padding=0)
        self._fit_y()
        self._show_hover()

    def reset_view(self):
        self.zoomed = False
        self.bottom.setXRange(*self.x_range, padding=0)
        self._fit_y()

    def _zoomed(self, *_):
        self.zoomed = True

    def _fit_y(self):
        if self.data is None or not self.totals.size:
            return
        x0, x1 = self.bottom.getViewBox().viewRange()[0]
        start = self.data["start_s"]
        shown = self.totals[(start + self.bucket_s >= x0) & (start <= x1)]
        top = float(shown.max()) if shown.size else 0.0
        self.bottom.setYRange(0, max(top, 1.0) * 1.1, padding=0)

    def _moved(self, pos):
        self._hover = None
        if pos is not None and self.data is not None and self.data["start_s"].size:
            for plot in (self.top, self.bottom):
                vb = plot.getViewBox()
                if vb.sceneBoundingRect().contains(pos):
                    x = vb.mapSceneToView(pos).x()
                    i = int((x - self.data["start_s"][0]) // self.bucket_s)
                    if 0 <= i < self.data["start_s"].size:
                        self._hover = i
        self._show_hover()

    def _show_hover(self):
        i = self._hover
        if i is None or self.data is None or i >= self.data["start_s"].size:
            for line in self.lines:
                line.hide()
            self.tile.set_readout("")
            return
        start = self.data["start_s"][i]
        for line in self.lines:
            line.setPos(start + self.bucket_s / 2)
            line.show()
        fmt = "%H:%M" if self.bucket_s >= 60 else "%H:%M:%S"
        if self.data["start_s"][-1] - self.data["start_s"][0] > 86400:
            fmt = "%m-%d " + fmt
        ft = self.frame_time
        when = f"{ft.text(start * 1000, fmt)} to {ft.text((start + self.bucket_s) * 1000, fmt)}"
        if not self.data["covered_ms"][i]:
            self.tile.set_readout(f"{_b(when)} &nbsp; no frames")
            return
        text = f"{_b(when)} &nbsp; {_dot(th.GOOD)} presence {_b(f'{self.presence_pct[i]:.0f} %')}"
        if len(self.modes) > 1:
            text += f" &nbsp; {_dot(mode_color(1))} Mode 1 {_b(f'{self.mode1_pct[i]:.0f} %')}"
        text += f" &nbsp; detections {_b(f'{int(self.totals[i]):,}')}"
        self.tile.set_readout(text)


class HeatImage:
    """A count image in a plot with a color bar. Cells without a count are transparent, so the
    grid and the zones below them stay visible. The colors reach their top at the 99th percentile
    of the cells, until the color bar is dragged."""

    def __init__(self, plot: pg.PlotItem, cmap: str, label: str):
        self.image = pg.ImageItem(axisOrder="row-major")
        self.image.setZValue(-5)
        plot.addItem(self.image)
        self.bar = ColorBar(cmap, 0.0, 1.0, label=label, background=th.PLOT_BG)
        self.bar.set_images([self.image])
        self.auto_levels = True
        self.bar.levels_changed.connect(self._dragged)
        self.counts = np.zeros((0, 0))

    def _dragged(self, *_):
        self.auto_levels = False

    def set_counts(self, counts: np.ndarray, rect: QRectF):
        self.counts = counts
        data = counts.astype(np.float32)
        data[counts == 0] = np.nan
        self.image.setImage(data, autoLevels=False)
        self.image.setRect(rect)
        if self.auto_levels:
            used = counts[counts > 0]
            top = float(np.percentile(used, 99)) if used.size else 1.0
            self.bar.set_levels(0.0, max(top, 1.0))

    def reset(self):
        self.auto_levels = True


class DensityMap(QWidget):
    """Where the 2D detections are, as counts of x, y cells over the grid and the zones of the top
    view, in the same orientation as the top view of the plotter."""

    def __init__(self, tile: PlotTile, stats: DetectionStatistics, cmap: str):
        super().__init__()
        self.tile = tile
        self.stats = stats
        p = stats.params
        self.view = TopViewPlot(history_ms=0)
        self.view.det_label_proxyw.hide()
        self.view.draw_fov_lines_with_tags(rmax=p.TopViewMaxRange_m, d_range=p.TopView_dRange_m,
                                           d_angle=p.TopView_dFOVdeg, angle_min=-p.TopView_FOVdeg / 2,
                                           angle_max=p.TopView_FOVdeg / 2)
        self.view.set_max_range(p.TopViewMaxRange_m)
        self.view.plot_item.getViewBox().setDefaultPadding(0.0)
        self.heat = HeatImage(self.view.plot_item, cmap, "Detections per cell")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.view.graphics_lay_w, 1)
        lay.addWidget(self.heat.bar)
        self.zone_modes: list[int] = []
        for mode in MODES:
            mode_stats = stats.modes[mode]
            config = mode_stats.config
            if mode_stats.is_1d or not mode_stats.zones:
                continue
            index = config.DetectionZoneXYIndexBuffer
            self.view.gen_detection_zones_from_buffs(
                mode, xy_points=np.ravel(config.DetectionZoneXYPoints),
                xy_index_buff=np.zeros(1, dtype=int) if index is None or not len(index) else np.ravel(index))
            for zone in self.view.zone_sets[mode]:
                zone.plot_item.setPen(pg.mkPen(mode_color(mode), width=2, style=Qt.DashLine))
                zone.plot_item.setBrush(QBrush(Qt.NoBrush))
            self.zone_modes.append(mode)
        self.factor = MAP_CELL_FACTORS[0]
        self.modes: list[int] = []
        self._proxy = _hover_proxy(self.view.graphics_lay_w, self._moved)
        self._hover = None

    def cell_m(self) -> float:
        return self.stats.map_cell_m * self.factor

    def set_flipped(self, flipped: bool):
        # top_view is True while the view is not flipped
        if flipped == self.view.top_view:
            self.view.invert_top_view()

    def refresh(self, modes: list[int]):
        s = self.stats
        self.modes = [mode for mode in modes if not s.modes[mode].is_1d]
        for mode in self.zone_modes:
            for zone in self.view.zone_sets[mode]:
                zone.plot_item.setVisible(mode in self.modes)
        counts = sum(s.modes[mode].map_counts for mode in self.modes) if self.modes else \
            np.zeros((s.map_x_m.size, s.map_y_m.size), np.int64)
        f = self.factor
        nx, ny = -(-counts.shape[0] // f), -(-counts.shape[1] // f)
        padded = np.zeros((nx * f, ny * f), np.int64)
        padded[:counts.shape[0], :counts.shape[1]] = counts
        counts = padded.reshape(nx, f, ny, f).sum(axis=(1, 3))
        cell = self.cell_m()
        # rows are x (away from the radar, up in the view), columns are y, as in the top view
        self.heat.set_counts(counts, QRectF(s.map_y0, s.map_x0, ny * cell, nx * cell))
        zones = " &nbsp; ".join(f"{_dot(mode_color(mode))} zones of Mode {mode}" for mode in self.zone_modes
                                if mode in self.modes)
        self.tile.set_title("Where the detections are", zones)
        self._show_hover()

    def reset_view(self):
        self.view.reset_limits()
        self.heat.reset()

    def _moved(self, pos):
        self._hover = None
        vb = self.view.plot_item.getViewBox()
        if pos is not None and vb.sceneBoundingRect().contains(pos):
            p = vb.mapSceneToView(pos)
            self._hover = (p.y(), p.x())
        self._show_hover()

    def _show_hover(self):
        if self._hover is None:
            self.tile.set_readout("")
            return
        x, y = self._hover
        s = self.stats
        cell = self.cell_m()
        counts = self.heat.counts
        xi, yi = int((x - s.map_x0) // cell), int((y - s.map_y0) // cell)
        if not (0 <= xi < counts.shape[0] and 0 <= yi < counts.shape[1]):
            self.tile.set_readout(f"x {_b(f'{x:.2f} m')} &nbsp; y {_b(f'{y:.2f} m')}")
            return
        num = int(counts[xi, yi])
        cx, cy = s.map_x0 + (xi + 0.5) * cell, s.map_y0 + (yi + 0.5) * cell
        rng, angle = float(np.hypot(cx, cy)), float(np.degrees(np.arctan2(cy, cx)))
        self.tile.set_readout(f"x {_b(f'{cx:.2f} m')} &nbsp; y {_b(f'{cy:.2f} m')} &nbsp; "
                              f"{rng:.2f} m, {angle:.0f}° &nbsp; {_b(f'{num:,}')} detections "
                              f"({fmt_pct(num, counts.sum())})")


class SnrMap(QWidget):
    """The SNR of the detections of one mode over their range, as counts of range bin and SNR
    cells, with the threshold of the mode."""

    def __init__(self, tile: PlotTile, stats: DetectionStatistics, cmap: str):
        super().__init__()
        self.tile = tile
        self.stats = stats
        self.pw = pg.PlotWidget()
        self.pw.setBackground(th.PLOT_BG)
        self.pw.setFocusPolicy(Qt.ClickFocus)
        self.plot = self.pw.getPlotItem()
        th.style_plot(self.plot, "Range", "m", "SNR", "dB", grid=False)
        self.plot.getViewBox().setDefaultPadding(0.0)
        self.plot.enableAutoRange(enable=False)
        self.heat = HeatImage(self.plot, cmap, "Detections per cell")
        self.threshold = pg.PlotDataItem(pen=pg.mkPen(th.REFERENCE, width=1.5, style=Qt.DashLine))
        self.threshold.setZValue(10)
        self.plot.addItem(self.threshold)
        self.legend = pg.LegendItem(offset=(-6, 6), labelTextColor=th.TEXT, labelTextSize="8pt",
                                    brush=pg.mkBrush(th.color_alpha(th.SURFACE, 215)), pen=pg.mkPen(th.BORDER))
        self.legend.setParentItem(self.plot.getViewBox())
        self.legend.addItem(self.threshold, "Threshold")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.pw, 1)
        lay.addWidget(self.heat.bar)
        self.mode = 0
        self._shown_mode = None
        self._proxy = _hover_proxy(self.pw, self._moved)
        self._hover = None

    def refresh(self, mode: int):
        s = self.stats
        stats = s.modes[mode]
        n = stats.num_bins
        r = s.range_m[:n]
        dr = float(r[1] - r[0]) if r.size > 1 else 1.0
        counts = stats.snr_counts[:n].T
        self.mode = mode
        self.heat.set_counts(counts, QRectF(r[0] - dr / 2, 0.0, n * dr, s.snr_db.size * (s.snr_db[1] - s.snr_db[0])))
        self.threshold.setData(r, stats.threshold_db[:n])
        if mode != self._shown_mode:
            self._shown_mode = mode
            self.reset_view()
        self._show_hover()

    def reset_view(self):
        s = self.stats
        stats = s.modes[self.mode]
        n = stats.num_bins
        r = s.range_m[:n]
        dr = float(r[1] - r[0]) if r.size > 1 else 1.0
        rows = np.flatnonzero(stats.snr_counts[:n].sum(axis=0))
        thr = stats.threshold_db[:n]
        top = max(float(s.snr_db[rows[-1]]) if rows.size else 0.0,
                  float(np.nanmax(thr)) if np.isfinite(thr).any() else 0.0) + 5.0
        self.plot.setXRange(r[0] - dr / 2, r[-1] + dr / 2, padding=0)
        self.plot.setYRange(0.0, min(max(top, 20.0), s.snr_db[-1] + 0.5), padding=0)
        self.heat.reset()

    def _moved(self, pos):
        self._hover = None
        vb = self.plot.getViewBox()
        if pos is not None and vb.sceneBoundingRect().contains(pos):
            p = vb.mapSceneToView(pos)
            self._hover = (p.x(), p.y())
        self._show_hover()

    def _show_hover(self):
        if self._hover is None:
            self.tile.set_readout("")
            return
        s = self.stats
        stats = s.modes[self.mode]
        x, y = self._hover
        rbin = int(np.abs(s.range_m[:stats.num_bins] - x).argmin())
        step = float(s.snr_db[1] - s.snr_db[0])
        si = int(y // step)
        if not 0 <= si < s.snr_db.size:
            self.tile.set_readout("")
            return
        num = int(stats.snr_counts[rbin, si])
        thr = stats.threshold_db[rbin]
        text = (f"{_b(f'{s.range_m[rbin]:.2f} m')} (bin {rbin}) &nbsp; SNR {_b(f'{si * step:.0f} to {(si + 1) * step:.0f} dB')}"
                f" &nbsp; {_b(f'{num:,}')} detections")
        if np.isfinite(thr):
            text += f" &nbsp; threshold {_b(f'{thr:.1f} dB')}"
        self.tile.set_readout(text)


class _SaveSignals(QObject):
    done = Signal(str, str)


class DetectionStatsWindow(QWidget):
    """The detection statistics of a ULPPPlotter in a window of its own."""

    def __init__(self, plotter, stats: DetectionStatistics):
        super().__init__(plotter.win, Qt.Window)
        self.plotter = plotter
        self.stats = stats
        # PlotterBase leaves the keys of this window to it
        self.setProperty("ownKeys", True)
        self.setWindowTitle("ULPP · Detection statistics")
        self.setObjectName("PlotArea")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._shown_version = None
        self._saving = False
        self._save_signals = _SaveSignals()
        self._save_signals.done.connect(self._saved)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())

        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(1)
        splitter.setChildrenCollapsible(False)
        self.plot_area = QWidget()
        self.plot_area.setObjectName("PlotArea")
        self.plot_area.setAttribute(Qt.WA_StyledBackground, True)
        area = QVBoxLayout(self.plot_area)
        area.setContentsMargins(10, 10, 10, 10)
        area.setSpacing(8)
        kpis = QHBoxLayout()
        kpis.setSpacing(8)
        self.kpi = {key: KpiTile(caption, tip) for key, caption, tip in (
            ("time", "Time covered", "From the first to the newest frame since the start or the last reset"),
            ("detections", "Detections", "All detections, and the part of the frames that had one"),
            ("presence", "Presence", "The part of the time ULPP was in presence, from frame to frame"),
            ("often", "Most detections at", "The range bin with the most detections"),
            ("median", "Median range", "Half of the detections are nearer, from the range bins"),
            ("margin", "Above the threshold", "The median of how far the SNR of the detections is above the "
                                              "threshold of their range bin"),
        )}
        for tile in self.kpi.values():
            kpis.addWidget(tile)
        area.addLayout(kpis)

        cmap = plotter.cmap or th.COLORMAPS[0]
        self.range_tile = PlotTile("Detections per range bin")
        self.range_chart = BarChart(self.range_tile, "Range", "m", "Detections", zoom=True)
        self.range_tile.body.addWidget(self.range_chart)
        self.trigger_lines: dict[int, pg.InfiniteLine] = {}

        self.map_tile = PlotTile("Where the detections are")
        self.map_stack = QStackedWidget()
        self.map = DensityMap(self.map_tile, stats, cmap)
        self.map.set_flipped(not plotter.top_view_plot.top_view)
        self.map_stack.addWidget(self.map)
        self.map_note = QLabel("The modes of this run are 1D. A 1D mode only gives the range of a detection, "
                               "the chart of the range bins shows them.")
        self.map_note.setObjectName("Muted")
        self.map_note.setWordWrap(True)
        self.map_note.setAlignment(Qt.AlignCenter)
        self.map_stack.addWidget(self.map_note)
        self.map_tile.body.addWidget(self.map_stack)
        self.cell_seg = Segmented([(str(f), f"{stats.map_cell_m * f * 100:g} cm") for f in MAP_CELL_FACTORS],
                                  str(MAP_CELL_FACTORS[0]))
        self.cell_seg.setToolTip("The size of the cells of the map")
        self.cell_seg.changed.connect(self._cell_changed)
        self.map_tile.tools.addWidget(self.cell_seg)

        self.activity_tile = PlotTile("Activity over time")
        self.activity = ActivityChart(self.activity_tile, stats.frame_time)
        self.activity_tile.body.addWidget(self.activity)

        self.detail_tile = PlotTile("")
        self.detail_seg = Segmented([("snr", "SNR"), ("angle", "Angle"), ("durations", "Durations"),
                                     ("per_frame", "Per frame")], "snr")
        self.detail_seg.setFixedWidth(300)
        self.detail_seg.changed.connect(lambda _key: self.refresh(force=True))
        self.snr_mode_seg = Segmented([("0", "Mode 0"), ("1", "Mode 1")], "1")
        self.snr_mode_seg.setFixedWidth(140)
        self.snr_mode_seg.changed.connect(lambda _key: self.refresh(force=True))
        self.detail_tile.tools.addWidget(self.snr_mode_seg)
        self.detail_tile.tools.addWidget(self.detail_seg)
        self.detail_stack = QStackedWidget()
        self.snr_map = SnrMap(self.detail_tile, stats, cmap)
        self.angle_chart = BarChart(self.detail_tile, "Angle", "°", "Detections", zoom=True)
        self.duration_chart = BarChart(self.detail_tile, "Duration of the presence", None, "Presence events")
        self.duration_chart.set_categories(DURATION_LABELS)
        self.per_frame_chart = BarChart(self.detail_tile, "Detections in a frame", None, "Frames")
        self.details = {"snr": self.snr_map, "angle": self.angle_chart, "durations": self.duration_chart,
                        "per_frame": self.per_frame_chart}
        for widget in self.details.values():
            self.detail_stack.addWidget(widget)
        self.detail_tile.body.addWidget(self.detail_stack)

        grid = TileGrid()
        grid.set_tiles([self.range_tile, self.map_tile, self.activity_tile, self.detail_tile], 2)
        # the subtitles change, a long one shrinks and doesn't change the width of the columns
        for tile in grid.tiles:
            tile.sub_label.setMinimumWidth(10)
        area.addWidget(grid, 1)
        self.toast = Toast(self.plot_area)

        side_scroll = QScrollArea()
        side_scroll.setWidgetResizable(True)
        side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        side = QWidget()
        side.setObjectName("SidePanel")
        side.setAttribute(Qt.WA_StyledBackground, True)
        self.side_lay = QVBoxLayout(side)
        self.side_lay.setContentsMargins(10, 10, 10, 10)
        self.side_lay.setSpacing(10)
        self.about_card = Card("About the statistics", folded=True)
        note = QLabel("The statistics count every frame the plotter got since the start or the last reset. "
                      "That includes the frames the plot buffer no longer holds and, in playback, the frames "
                      "that are not shown yet. Press Save to keep them, they are gone when the plotter closes.")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        self.about_card.add_widget(note)
        self.side_lay.addWidget(self.about_card)
        self.side_lay.addStretch(1)
        side_scroll.setWidget(side)
        side_scroll.setMinimumWidth(320)
        self.cards: dict[str, tuple[Card, InfoTable]] = {}

        splitter.addWidget(self.plot_area)
        splitter.addWidget(side_scroll)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setSizes([1180, 340])
        root.addWidget(splitter, 1)

        hint = QLabel("Hover a chart for its values    Wheel zooms the range, angle and time charts    "
                      "R reset the view    P screenshot    Esc close")
        hint.setObjectName("Hint")
        hint.setContentsMargins(12, 4, 12, 5)
        root.addWidget(hint)

        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self.refresh)
        self._geometry_restored = False

    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("Header")
        lay = QHBoxLayout(header)
        lay.setContentsMargins(14, 8, 10, 8)
        lay.setSpacing(8)
        names = QVBoxLayout()
        names.setSpacing(0)
        title = QLabel("Detection statistics")
        title.setObjectName("HeaderTitle")
        self.sub_label = QLabel("")
        self.sub_label.setObjectName("HeaderSub")
        names.addWidget(title)
        names.addWidget(self.sub_label)
        lay.addLayout(names)
        lay.addStretch(1)
        for text, tip, slot in (("Copy summary", "Copy the numbers of the side panel as text", self.copy_summary),
                                ("Save", "Save the statistics and every listed detection to a folder in the "
                                         "recordings folder", self.save),
                                ("Reset", "Start counting again from the next frame", self.reset_stats)):
            btn = QPushButton(text)
            btn.setToolTip(tip)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.clicked.connect(slot)
            lay.addWidget(btn)
        return header

    # ------------------------------------------------------------------ show

    def show_window(self):
        if not self._geometry_restored:
            self._geometry_restored = True
            geometry = self.plotter.settings.value(f"{self.plotter.settings_name}/stats_geometry")
            if geometry is None or not self.restoreGeometry(geometry):
                main = self.plotter.win.frameGeometry()
                w, h = min(1560, main.width()), min(940, main.height())
                self.resize(w, h)
                self.move(main.x() + (main.width() - w) // 2, main.y() + (main.height() - h) // 2)
        self.show()
        self.raise_()
        self.activateWindow()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh(force=True)
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        self.plotter.set_pref("stats_geometry", self.saveGeometry())
        super().hideEvent(event)

    def set_flipped(self, flipped: bool):
        self.map.set_flipped(flipped)

    # --------------------------------------------------------------- refresh

    def refresh(self, force: bool = False):
        s = self.stats
        if not force and s.version == self._shown_version:
            return
        self._shown_version = s.version
        modes = s.seen_modes(self.plotter.used_modes())
        if s.first_ts is None:
            self.sub_label.setText("Waiting for the first frame")
        else:
            self.sub_label.setText(f"{s.frames:,} frames since {fmt_time(s.first_ts, s.frame_time)}"
                                   f"   ·   {'Production' if s.simple_output else 'Full'} output")
        self._refresh_kpis(modes)
        self._refresh_cards(modes)
        self._refresh_range(modes)
        if any(not s.modes[mode].is_1d for mode in modes):
            self.map_stack.setCurrentWidget(self.map)
            self.map.refresh(modes)
            self.cell_seg.show()
        else:
            self.map_stack.setCurrentWidget(self.map_note)
            self.map_tile.set_title("Where the detections are", "")
            self.cell_seg.hide()
        self.activity.set_data(s, modes)
        self.activity_tile.set_title("Activity over time", f"per {_bucket_text(self.activity.bucket_s)}")
        self._refresh_detail(modes)

    def _refresh_kpis(self, modes: list[int]):
        s = self.stats
        k = self.kpi
        if s.first_ts is None:
            for tile in k.values():
                tile.set_value(tile.caption.text(), "-", "")
            return
        # the date only for a PC time of another day, the board time has no date
        ft = s.frame_time
        today = not ft.is_wall_clock or datetime.fromtimestamp(s.first_ts / 1000).date() == datetime.now().date()
        since = ft.text(s.first_ts, "%H:%M:%S" if today else "%Y-%m-%d %H:%M")
        k["time"].set_value("Time covered", fmt_duration(s.last_ts - s.first_ts), f"since {since}")
        k["detections"].set_value("Detections", f"{s.detections:,}",
                                  f"in {fmt_pct(s.frames_with_detections, s.frames)} of the frames")
        k["presence"].set_value("Presence", fmt_pct(s.presence_ms, s.covered_ms),
                                f"{fmt_duration(s.presence_ms)} in {len(s.events):,} events")
        counts = s.range_counts()
        if counts.sum():
            b = int(np.argmax(counts))
            k["often"].set_value("Most detections at", f"{s.range_m[b]:.2f} m",
                                 f"bin {b}, {fmt_pct(counts[b], counts.sum())} of the detections")
            near, far = s.range_span()
            k["median"].set_value("Median range", f"{weighted_median(s.range_m, counts):.2f} m",
                                  f"{near:.2f} m to {far:.2f} m")
        else:
            k["often"].set_value("Most detections at", "-", "no detections yet")
            k["median"].set_value("Median range", "-", "")
        margins = sum(s.modes[mode].margin_counts for mode in MODES)
        if s.simple_output or not margins.sum():
            fps = (s.frames - 1) / (s.last_ts - s.first_ts) * 1000 if s.last_ts > s.first_ts else 0.0
            k["margin"].set_value("Frames", f"{s.frames:,}",
                                  f"{fps:.1f} fps" + (f", {s.mode_switches:,} mode switches" if len(modes) > 1 else ""))
            k["margin"].setToolTip("The frames counted and their mean rate")
        else:
            close = margins[s.margin_db < CLOSE_TO_THRESHOLD_DB].sum()
            k["margin"].set_value("Above the threshold", f"{weighted_median(s.margin_db, margins):.1f} dB",
                                  f"median, {fmt_pct(close, margins.sum())} less than {CLOSE_TO_THRESHOLD_DB:g} dB")

    def _refresh_cards(self, modes: list[int]):
        sections = self.stats.summary_sections(self.plotter.used_modes())
        shown = set()
        for title, rows in sections:
            if title not in self.cards:
                card = Card(title)
                if title.startswith("Mode "):
                    card.title.setStyleSheet(f"color: {mode_color(int(title[5:]))};")
                table = InfoTable()
                card.add_widget(table)
                self.side_lay.insertWidget(self.side_lay.indexOf(self.about_card), card)
                self.cards[title] = (card, table)
            card, table = self.cards[title]
            table.set_rows(rows)
            card.show()
            shown.add(title)
        for title, (card, _) in self.cards.items():
            if title not in shown:
                card.hide()

    def _refresh_range(self, modes: list[int]):
        s = self.stats
        num = max(s.modes[mode].num_bins for mode in modes) if modes else s.range_m.size
        r = s.range_m[:num]
        width = float(r[1] - r[0]) if r.size > 1 else 1.0
        series = [(f"Mode {mode}", mode_color(mode), s.modes[mode].range_counts[:num]) for mode in modes]
        self.range_chart.set_bars(r, width, series, lambda i: f"{r[i]:.2f} m, bin {i}")
        self.range_tile.set_title("Detections per range bin", f"bins of {width * 100:.1f} cm")
        one_d = [mode for mode in modes if s.modes[mode].is_1d]
        for mode in MODES:
            line = self.trigger_lines.get(mode)
            if mode not in one_d:
                if line is not None:
                    line.hide()
                continue
            if line is None:
                line = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen(TRIGGER_COLOR, width=2),
                                       label=" Trigger range", labelOpts={"position": 0.93 - 0.08 * mode, "color": th.TEXT,
                                                  "fill": th.color_alpha(th.SURFACE, 215), "anchors": [(0, 0.5), (0, 0.5)]})
                line.setZValue(30)
                self.range_chart.plot.addItem(line, ignoreBounds=True)
                self.trigger_lines[mode] = line
            trigger = s.modes[mode].config.TriggerRange1D
            line.setPos(trigger)
            line.label.setFormat(f" Trigger range {trigger:g} m" + (f", Mode {mode}" if len(one_d) > 1 else ""))
            line.show()

    def _refresh_detail(self, modes: list[int]):
        s = self.stats
        two_d = [mode for mode in modes if not s.modes[mode].is_1d]
        has_snr = not s.simple_output
        _show_segments(self.detail_seg, {"snr": has_snr, "angle": bool(two_d)})
        key = self.detail_seg.current()
        if (key == "snr" and not has_snr) or (key == "angle" and not two_d):
            key = "angle" if two_d and key != "angle" else "durations"
            self.detail_seg.set_current(key)
        self.snr_mode_seg.setVisible(key == "snr" and len(modes) > 1)
        _show_segments(self.snr_mode_seg, {str(mode): mode in modes for mode in MODES})
        if self.snr_mode_seg.current() not in [str(mode) for mode in modes] and modes:
            self.snr_mode_seg.set_current(str(modes[-1]))
        self.detail_stack.setCurrentWidget(self.details[key])
        if key == "snr":
            mode = int(self.snr_mode_seg.current())
            self.detail_tile.set_title("SNR over range", f"Mode {mode}{', 1D' if s.modes[mode].is_1d else ''}")
            self.snr_map.refresh(mode)
        elif key == "angle":
            series = [(f"Mode {mode}", mode_color(mode), s.modes[mode].angle_counts) for mode in two_d]
            step = float(s.angle_deg[1] - s.angle_deg[0])
            self.angle_chart.set_bars(s.angle_deg, step, series, lambda i: f"{s.angle_deg[i] - step / 2:.0f}° to "
                                                                           f"{s.angle_deg[i] + step / 2:.0f}°",
                                      x_range=(-90.0, 90.0))
            self.detail_tile.set_title("Angle of the detections", f"bins of {step:g}°")
        elif key == "durations":
            counts = s.duration_counts()
            self.duration_chart.set_bars(np.arange(len(DURATION_LABELS)), 1.0, [("Presence", th.GOOD, counts)],
                                         lambda i: DURATION_LABELS[i], unit="presence events")
            ongoing = s.events and s.events[-1][1] is None
            self.detail_tile.set_title("How long the presence lasted",
                                       "events that have ended" + (", one more lasts now" if ongoing else ""))
        else:
            used = np.flatnonzero(s.per_frame)
            num = max(int(used[-1]) + 1 if used.size else 1, 4)
            labels = [str(i) for i in range(num)]
            if num == MAX_PER_FRAME + 1:
                labels[-1] = f"{MAX_PER_FRAME}+"
            self.per_frame_chart.set_bars(np.arange(num), 1.0, [("Frames", th.SERIES[0], s.per_frame[:num])],
                                          lambda i: f"{labels[i]} detections", unit="frames")
            self.per_frame_chart.set_categories(labels)
            self.detail_tile.set_title("Detections in a frame", "the number of frames with that many detections")

    def _cell_changed(self, key: str):
        self.map.factor = int(key)
        self.map.heat.reset()
        self.refresh(force=True)

    # --------------------------------------------------------------- actions

    def summary_text(self) -> str:
        lines = []
        for title, rows in self.stats.summary_sections(self.plotter.used_modes()):
            lines.append(title)
            lines += [f"    {name.strip()}: {value}" for name, value in rows if value is not None]
        return "\n".join(lines)

    def copy_summary(self):
        QApplication.clipboard().setText(self.summary_text())
        self.toast.show_text("The summary is copied to the clipboard")

    def reset_stats(self):
        answer = QMessageBox.question(self, "Reset the statistics",
                                      "Start counting again from the next frame? The statistics so far are "
                                      "lost, press Save first to keep them.")
        if answer != QMessageBox.Yes:
            return
        self.stats.reset()
        for chart in (self.range_chart, self.angle_chart, self.activity):
            chart.zoomed = False
        self.refresh(force=True)
        self.toast.show_text("The statistics start again from the next frame")

    def reset_view(self):
        for chart in (self.range_chart, self.angle_chart, self.duration_chart, self.per_frame_chart, self.activity,
                      self.map, self.snr_map):
            chart.reset_view()
        self.refresh(force=True)

    def save(self):
        if self._saving:
            self.toast.show_text("Saving, please wait")
            return
        from NoveldaUtils.local_settings import recordings_dir
        info = self.plotter.run_info
        name = re.sub(r"[^\w.-]+", "_", info.get("preset") or "ULPP")
        folder = recordings_dir() / "DetectionStatistics" / f"{name}_{datetime.now():%Y%m%dT%H%M%S}"
        snap = self.stats.snapshot(self.plotter.used_modes(), {
            "preset": info.get("preset", ""), "preset_path": info.get("preset_path", ""),
            "recording": info.get("recording", ""), "saved": datetime.now().isoformat(timespec="seconds"),
        })
        try:
            folder.mkdir(parents=True, exist_ok=True)
            self.grab().save(str(folder / "statistics.png"))
        except OSError as e:
            self.toast.show_text(f"Saving failed: {e}")
            return
        self._saving = True
        self.toast.show_text(f"Saving to {folder}")

        # a thread, so the plotter keeps reading the frames while a long list is written
        def write():
            try:
                write_snapshot(snap, folder)
                self._save_signals.done.emit(str(folder), "")
            except Exception as e:
                self._save_signals.done.emit(str(folder), str(e))

        threading.Thread(target=write, daemon=True).start()

    def _saved(self, folder: str, error: str):
        self._saving = False
        if error:
            self.toast.show_text(f"Saving to {folder} failed: {error}", 8000)
            print(f"Warning: saving the detection statistics to {folder} failed: {error}")
        else:
            self.toast.show_text(f"The statistics are saved in\n{folder}", 8000)
            print(f"Detection statistics saved in {folder}")

    def screenshot(self):
        pix = self.grab()
        QApplication.clipboard().setPixmap(pix)
        try:
            from NoveldaUtils.local_settings import recordings_dir
            folder = recordings_dir() / "Screenshots"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{self.plotter.settings_name}_statistics_{datetime.now():%Y%m%d_%H%M%S}.png"
            pix.save(str(path))
            self.toast.show_text(f"Screenshot copied to the clipboard and saved to\n{path}")
        except OSError as e:
            self.toast.show_text(f"Screenshot copied to the clipboard, saving it failed: {e}")

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key_Escape, Qt.Key_S):
            self.close()
        elif key == Qt.Key_R:
            self.reset_view()
        elif key == Qt.Key_P:
            self.screenshot()
        else:
            super().keyPressEvent(event)
