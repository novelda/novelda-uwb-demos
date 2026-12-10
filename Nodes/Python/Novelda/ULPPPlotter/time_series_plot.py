# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

import numpy as np

import pyqtgraph as pg

import PySide6.QtGui as qg
import shiboken6

from NoveldaUtils.playback_time_helper import get_inx_from_to
from NoveldaUtils.plotui import theme as th

# mode -> rgb of the band drawn behind the trace, alpha is added when the brushes are
# built so the same rgb can color the title legend
MODE_BAND_RGB = {
    0: (201, 133, 0),
    1: (144, 133, 233),
}
MODE_BAND_FALLBACK_RGB = (150, 150, 150)
MODE_BAND_ALPHA = 40

# empty space right of the newest frame, as a part of the shown history
X_RIGHT_PAD = 0.04


def mode_color(mode: int) -> str:
    """The color of a mode as #RRGGBB, the color of its band."""
    r, g, b = MODE_BAND_RGB.get(mode, MODE_BAND_FALLBACK_RGB)
    return f"#{r:02X}{g:02X}{b:02X}"


class ZonePlotData:
        """Data container for a single zone's plot data."""
        def __init__(self, do_scatter: bool, do_lines: bool, pen: qg.QPen, brush: qg.QBrush,
                     scat_size: int) -> None:

            self.ydata: np.ndarray = None
            self.plot_item = pg.PlotDataItem(pen=pen)
            self.timestamps: np.ndarray = None
            self.scatter_item = pg.ScatterPlotItem(brush=brush, size=scat_size, pen=None)
            self.do_scatter = do_scatter
            self.do_lines = do_lines

            # the lists the arrays above were taken from, see set_window
            self.src_xdata: list = None
            self.src_ydata: list = None

        def set_data(self, xdata: list[float], ydata: list[float]):

            self.timestamps = np.array(xdata)
            self.ydata = np.array(ydata)
            self.src_xdata = None
            self.src_ydata = None

            self._show_data()

        def set_window(self, xdata: list[int], ydata: list[float], low: int, high: int):
            """
            Plots xdata[low:high+1], ydata[low:high+1]. The storage lists only get new
            entries at the end and lose old ones at the front, so the points of the last
            window that are still in this one are kept and only the new entries are
            converted. np.array of a whole window of 4800 points costs about 0.6 ms.
            """

            num = high - low + 1
            keep = 0

            if xdata is self.src_xdata and ydata is self.src_ydata and self.timestamps is not None:
                # matched by timestamp, list indices move when old frames are dropped
                start = int(np.searchsorted(self.timestamps, xdata[low]))
                keep = min(len(self.timestamps) - start, num)

                if keep > 0 and (self.timestamps[start] != xdata[low] or
                                 self.timestamps[start + keep - 1] != xdata[low + keep - 1]):
                    keep = 0

            if keep <= 0:
                self.set_data(xdata[low:high+1], ydata[low:high+1])
                self.src_xdata = xdata
                self.src_ydata = ydata
                return

            if keep == num:
                self.timestamps = self.timestamps[start:start+keep]
                self.ydata = self.ydata[start:start+keep]
            else:
                self.timestamps = np.concatenate((self.timestamps[start:start+keep],
                                                  np.array(xdata[low+keep:high+1])))
                self.ydata = np.concatenate((self.ydata[start:start+keep],
                                             np.array(ydata[low+keep:high+1])))

            self._show_data()

        def _show_data(self):

            if self.do_lines:
                self.plot_item.setData(x=self.timestamps, y=self.ydata)

            if self.do_scatter:
                self.scatter_item.setData(x=self.timestamps, y=self.ydata)
class TimeSeriesPlot:

    def __init__(
        self,
        title: str,
        yaxis_label:str,
        ylims: tuple[float, float],
        max_history_ms: float,
        pixel_width:int,
        xgrid=False,
        ygrid=True,
    ) -> None:

        self.title = title
        # the title is shown by the tile around the plot, title_html is the rich text for it
        self.title_html = title
        self.yaxis_label = yaxis_label
        # gets the html of the marked point for the title row of the tile, "" when there is none
        self.show_readout = lambda html: None
        self.graphics_lay = pg.GraphicsLayoutWidget(title=title)
        self.graphics_lay.setBackground(th.PLOT_BG)
        self.px_width = pixel_width
        self.default_ylims = ylims

        # return PlotItem
        self.plot: pg.PlotItem = self.graphics_lay.addPlot()

        th.style_plot(self.plot, "Time", "s", yaxis_label, None, grid=False)
        self.plot.showGrid(x=xgrid, y=ygrid, alpha=th.GRID_ALPHA)
        # not the time axis, it changes with every frame
        if ygrid:
            th.cache_axis(self.plot.getAxis("left"))
        self.plot.setRange(xRange=[-1, 1], yRange=ylims)

        self.plot.enableAutoRange('x', False)
        self.plot.enableAutoRange('y', False)

        # State tracking
        self.all_zones_data: dict[int, ZonePlotData] = {}

        self.plot.getAxis("bottom").setStyle(stopAxisAtTick=(False, False))

        self.history_ms = max_history_ms
        self.first_timestamp = None

        self.plot.scene().sigMouseClicked.connect(self.on_plot_clicked)

        self.highlight_point = pg.ScatterPlotItem(
            [], [], size=10,
            pen=pg.mkPen(th.PLOT_BG, width=2),
            brush=pg.mkBrush(th.TEXT)
        )
        self.highlight_point.setVisible(False)

        self.plot.addItem(self.highlight_point)

        self.current_marker_inx = 0

        self.last_plotted: dict[int, tuple[int, int, int, int]] = {}

        # pooled mode bands, mode_band_values[i] is the mode band i is colored for
        self.mode_bands: list[pg.LinearRegionItem] = []
        self.mode_band_values: list[int] = []
        self.mode_band_brushes: dict[int, qg.QBrush] = {
            mode: pg.mkBrush(*rgb, MODE_BAND_ALPHA) for mode, rgb in MODE_BAND_RGB.items()
        }
    
    def needs_update(self, timestamps: list[float], low: int, high: int, plot_id: int=0):
        if plot_id not in self.all_zones_data:
            return True
        
        if plot_id not in self.last_plotted:
            return True
        
        l_ts_low, l_ts_high, l_low, l_high = self.last_plotted[plot_id]
        if l_ts_low != timestamps[low] or l_ts_high != timestamps[high] or \
            l_low != low or l_high != high:
            return True

    def save_last_updated(self, timestamps: list[float], low: int, high: int, plot_id: int=0):
        self.last_plotted[plot_id] = (timestamps[low], timestamps[high], low, high)

    def on_plot_clicked(self, event):
        # Only handle clicks inside the plot's ViewBox
        vb = self.plot.vb
        if not vb.sceneBoundingRect().contains(event.scenePos()):
            self.clear_selection()
            return

        # Map click to data coordinates
        pos = vb.mapSceneToView(event.scenePos())
        x_click, y_click = pos.x(), pos.y()

        # Compute pixel-per-data scaling to measure distance in screen space
        (x0, x1), (y0, y1) = self.plot.viewRange()
        w = vb.width()
        h = vb.height()
        if w <= 0 or h <= 0 or x1 == x0 or y1 == y0:
            self.clear_selection()
            return

        sx = w / (x1 - x0)  # pixels per x-unit
        sy = h / (y1 - y0)  # pixels per y-unit

        # Selection radius in pixels
        max_px_radius = 20.0

        closest = None
        min_px_dist = float('inf')

        for identifier, zone in self.all_zones_data.items():
            x_data = zone.timestamps
            y_data = zone.ydata

            if x_data is None or y_data is None:
                continue
            # Compute distance in pixel space
            dx = (x_data - x_click) * sx
            dy = (y_data - y_click) * sy
            distances = np.hypot(dx, dy)
            idx = np.argmin(distances)
            d = float(distances[idx])
            if d < min_px_dist:
                min_px_dist = d
                closest = (idx, identifier)

        if closest is not None and min_px_dist <= max_px_radius:
            idx, ident = closest
            self.mark_point(idx, ident)
        else:
            self.clear_selection()

    def clear_selection(self):
        """Clear the current point selection."""
        self.highlight_point.setVisible(False)
        self.show_readout("")
    
    def mark_point(self, idx: int, zone_idx: int):
        """Highlight the selected point and show info."""
        z = self.all_zones_data[zone_idx]
        x = z.timestamps[idx]
        y = z.ydata[idx]

        self.current_marker_inx = idx

        # Calculate elapsed time
        elapsed = (x - self.first_timestamp) / 1000 if self.first_timestamp is not None else 0

        self.highlight_point.setData(x=[x], y=[y])
        self.highlight_point.setVisible(True)
        self.show_readout(f"&#128204; <b style='color:{th.TEXT}'>{elapsed:.2f} s</b> &nbsp; "
                          f"{self.yaxis_label} <b style='color:{th.TEXT}'>{y:.2f}</b>")
    
    def move_marker(self, direction: int):
        new_inx = self.current_marker_inx + direction
        new_inx = min(max(new_inx, 0), len(self.all_zones_data[0].timestamps)-1)
        self.current_marker_inx = new_inx
        self.mark_point(new_inx, 0)

    def visible_x_range(self, curr_ts: int):
        """the x limits update_limits_tics puts on the plot for curr_ts"""

        if curr_ts - self.first_timestamp < self.history_ms:
            return self.first_timestamp, self.first_timestamp + self.history_ms

        left = curr_ts - self.history_ms

        # Qt draws each dot at a whole screen pixel, so a window that moves by part of a
        # pixel moves some dots and not others. Moving it in whole pixels moves all of them.
        px = self.plot.vb.width() * self.graphics_lay.devicePixelRatioF()
        if px > 0:
            ms_per_px = self.history_ms * (1 + X_RIGHT_PAD) / px
            left = round(left / ms_per_px) * ms_per_px

        return left, left + self.history_ms

    def update_limits_tics(self, curr_ts: int):

        # the board time can start at 0
        if self.first_timestamp is None:
            return

        left, right = self.visible_x_range(curr_ts)

        # setXRange also turns the x auto range off
        self.plot.setXRange(left, right+(right-left)*X_RIGHT_PAD, padding=0)
        self.plot.getAxis("bottom").setTicks([[(curr_ts, f"{int((curr_ts-self.first_timestamp)//1000)}")]])
    
    def set_mode_legend_title(self, mode_is_1d: dict[int, bool] = None):
        """
        'Presence' becomes 'Presence | Mode 0 | Mode 1', each mode in the color of that mode's
        band. Only a 1D mode, which needs hand-edited parameters, gets the suffix (1D).
        """

        mode_is_1d = mode_is_1d or {}
        parts = []

        for mode in sorted(mode_is_1d) or sorted(MODE_BAND_RGB):

            r, g, b = MODE_BAND_RGB.get(mode, MODE_BAND_FALLBACK_RGB)

            is_1d = mode_is_1d.get(mode)
            dims = " (1D)" if is_1d else ""

            parts.append(f'<span style="color:rgb({r},{g},{b})">Mode {mode}{dims}</span>')

        self.title_html = " &nbsp; ".join(parts)

    def _mode_band_brush(self, mode: int):
        brush = self.mode_band_brushes.get(mode)

        if brush is None:
            brush = pg.mkBrush(*MODE_BAND_FALLBACK_RGB, MODE_BAND_ALPHA)
            self.mode_band_brushes[mode] = brush

        return brush

    def set_mode_bands(self, runs: list[tuple[float, float, int]]):
        """
        runs are (from_ts, to_ts, mode), drawn as colored bands behind everything else.
        The items sit in data coordinates so panning and zooming redraw nothing by
        themselves; only a run whose edges or mode actually moved costs anything.
        """

        while len(self.mode_bands) < len(runs):
            band = pg.LinearRegionItem(movable=False, pen=pg.mkPen(None))
            band.setZValue(-10)
            self.plot.addItem(band)
            self.mode_bands.append(band)
            self.mode_band_values.append(None)

        for inx, (from_ts, to_ts, mode) in enumerate(runs):
            band = self.mode_bands[inx]

            if self.mode_band_values[inx] != mode:
                self.mode_band_values[inx] = mode
                band.setBrush(self._mode_band_brush(mode))
                band.update()

            band.setRegion((from_ts, to_ts))
            band.setVisible(True)

        for band in self.mode_bands[len(runs):]:
            band.setVisible(False)

    def make_new_zone_data(self, plot_id: int, pen: qg.QPen =None, brush: qg.QBrush =None, do_scatter: bool =True,
                    do_lines: bool = True):
        
        self.all_zones_data[plot_id] = ZonePlotData(do_scatter, do_lines, pen, brush, scat_size=int(self.px_width*2))
        self.plot.addItem(self.all_zones_data[plot_id].plot_item)
        self.plot.addItem(self.all_zones_data[plot_id].scatter_item)
    
    def update_data(self, timestamps: list[float], values: list[float], inx: int, ts: int, plot_id: int=0):
        """
        plot_id: key in a plot dict, or leave it at 0 if only one type of data
        all construction arguments can be ignored when updating already existing data
        """

        if self.first_timestamp is None:
            self.first_timestamp = timestamps[0]

        zonedata = self.all_zones_data.get(plot_id)
        if not zonedata:
            return
        
        low, high = get_inx_from_to(timestamps, ts-self.history_ms, ts)
        if low is not None:
            if self.needs_update(timestamps, low, high, plot_id):
                self.save_last_updated(timestamps, low, high, plot_id)
                zonedata.set_window(timestamps, values, low, high)

    def plot_static_line(self, y: float, label: str, color: tuple) -> pg.InfiniteLine:
        """Add a horizontal static line (e.g., threshold)."""
        newline = pg.InfiniteLine(
            y, angle=0,
            pen=pg.mkPen(color, width=self.px_width),
            label=label
        )
        self.plot.addItem(newline)
        return newline

    def set_y_range(self, y_min: float, y_max: float, padding: float = 0.0) -> None:
        """Set the Y-axis range."""
        self.plot.enableAutoRange('y', False)
        self.plot.setYRange(y_min, y_max, padding=padding)
        self.default_ylims = [y_min, y_max]
    
    def set_y_ticks(self, values: list[int]):
        """Fixed y ticks, for a plot of states like presence 0 / 1."""
        self.plot.getAxis("left").setTicks([[(v, str(v)) for v in values]])

    def reset_ylims(self):
        if not shiboken6.isValid(self.plot):
            return
        self.set_y_range(self.default_ylims[0], self.default_ylims[1])
