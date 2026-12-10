# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt

from NoveldaUtils.plotui import theme as th
from NoveldaUtils.plotui.plots import LinePlot

# a click this close to a detection, in pixels, shows that detection in the info box
PICK_RADIUS_PX = 20.0

# the trigger range of a 1D mode, in the power plot and in the range view
TRIGGER_COLOR = th.SERIES[4]


def _dot(color: str) -> str:
    return f"<span style='color:{color}'>&#9679;</span>"


class PowerPerBinPlot(LinePlot):
    """The power per range bin of the shown frame, with the accumulated power, the detection
    threshold, the noise floor, the detections and, in a 1D mode, the trigger range as a vertical
    line. The title row shows the values under the mouse
    or at the pinned range. The info box in the plot shows the closest detection, or the one that
    was clicked, and the mean of the accumulated power."""

    def __init__(self, line_width: float):
        super().__init__("Power per bin", "Range", "m", "Power", "dB", x_fmt="{:.3f}", index_name="bin")
        self.add_series("power", "Power", th.SERIES[0], width=line_width)
        self.add_series("acc", "Accumulated", th.SERIES[2], width=line_width)
        self.add_series("threshold", "Threshold", th.REFERENCE, width=1.5, style=Qt.DashLine)
        self.add_series("noise", "Noise floor", th.MUTED, width=1, style=Qt.DotLine)

        dot_size = line_width * 5
        self.detection_dots = pg.ScatterPlotItem(size=dot_size, pen=pg.mkPen(th.PLOT_BG, width=2),
                                                 brush=pg.mkBrush(th.GOOD))
        # ring around the detection of the info box, only drawn when there are several
        self.detection_ring = pg.ScatterPlotItem(size=dot_size + 8, pen=pg.mkPen(th.TEXT, width=line_width),
                                                 brush=pg.mkBrush(None))
        for z, item in enumerate((self.detection_dots, self.detection_ring)):
            item.setZValue(30 + z)
            self.plot.addItem(item, ignoreBounds=True)
        self.detection_x = np.empty(0)
        self.detection_y = np.empty(0)
        # index of the detection that was clicked, None follows the closest one
        self.selected_detection: int = None

        trigger_pen = pg.mkPen(TRIGGER_COLOR, width=line_width)
        self.trigger_line = pg.InfiniteLine(angle=90, movable=False, pen=trigger_pen)
        self.trigger_line.setZValue(20)
        self.trigger_line.hide()
        self.plot.addItem(self.trigger_line, ignoreBounds=True)
        # the legend draws its sample from this empty line, which is not in the plot. A click on
        # the sample hides or shows it, and the trigger line follows
        self.trigger_sample = pg.PlotDataItem(pen=trigger_pen)
        self.trigger_sample.visibleChanged.connect(self._show_trigger_line)
        self.trigger_range: float = None

        self.acc_start_bin = 0
        self.acc_weight = 0.0
        self.acc_text = ""
        self._info_html = ""

        vb = self.plot.getViewBox()
        self.info = pg.TextItem("", anchor=(0, 1), color=th.TEXT, border=pg.mkPen(th.BORDER),
                                fill=pg.mkBrush(th.color_alpha(th.SURFACE, 230)))
        # in the pixels of the view box, at its bottom left corner
        self.info.setParentItem(vb)
        self.info.setZValue(50)
        self.info.hide()
        vb.sigResized.connect(lambda _vb: self.info.setPos(8, vb.height() - 8))

    def set_accumulation(self, start_bin: int, weight: float):
        """The accumulation parameters, a weight of 0 has no accumulated power."""
        self.acc_start_bin, self.acc_weight = int(start_bin), float(weight)
        if self.acc_weight == 0.0:
            self.remove_series("acc")

    def set_accumulated(self, range_values=None, power=None, db_mean: float = None, linear_mean: float = None):
        """The accumulated power and its mean from acc_start_bin on, nothing before the first accumulation."""
        if not self.has_series("acc"):
            return
        if power is None or not len(power):
            self.set_data("acc", [], [])
            self.acc_text = ""
            return
        self.set_data("acc", range_values, power)
        self.acc_text = (f"{_dot(th.SERIES[2])} Mean of the accumulated power from bin {self.acc_start_bin}: "
                         f"{db_mean:.3f} dB, {linear_mean:.3e} linear<br>Accumulation weight a = {self.acc_weight:.4f}")

    def set_trigger_range(self, range_m: float | None):
        """The trigger range of a 1D mode in m, None hides the line and its legend entry."""
        self.trigger_range = None if range_m is None else float(range_m)
        self.legend.removeItem(self.trigger_sample)
        if self.trigger_range is not None:
            self.trigger_line.setPos(self.trigger_range)
            self.legend.addItem(self.trigger_sample, f"Trigger range {self.trigger_range:g} m")
        self._show_trigger_line()

    def _show_trigger_line(self):
        self.trigger_line.setVisible(self.trigger_range is not None and self.trigger_sample.isVisible())

    def set_detections(self, ranges, powers):
        self.detection_x = np.asarray(ranges, dtype=float)
        self.detection_y = np.asarray(powers, dtype=float)
        self.detection_dots.setData(self.detection_x, self.detection_y)

    def refresh_readout(self):
        super().refresh_readout()
        self._show_info()

    def on_click(self, x: float, y: float, button):
        if button == Qt.LeftButton:
            self.selected_detection = self._detection_near(x, y)
        super().on_click(x, y, button)
        self._show_info()

    def clear_pin(self):
        self.selected_detection = None
        super().clear_pin()

    def _detection_near(self, x: float, y: float):
        if not len(self.detection_x):
            return None
        vb = self.plot.getViewBox()
        (x0, x1), (y0, y1) = vb.viewRange()
        dist = np.hypot((self.detection_x - x) * vb.width() / (x1 - x0),
                        (self.detection_y - y) * vb.height() / (y1 - y0))
        inx = int(np.argmin(dist))
        return inx if dist[inx] <= PICK_RADIUS_PX else None

    def _show_info(self):
        num = len(self.detection_x)
        inx = None
        if num:
            selected = self.selected_detection
            inx = selected if selected is not None and selected < num else int(np.argmin(self.detection_x))
        lines = []
        if inx is not None:
            head = "Detection" if num == 1 else f"Detection {inx + 1} of {num}"
            if self.selected_detection is not None:
                head += " (pinned)"
            lines.append(f"{_dot(th.GOOD)} {head}: {self.detection_x[inx]:.3f} m, {self.detection_y[inx]:.3f} dB")
        if self.acc_text:
            lines.append(self.acc_text)
        html = "<br>".join(lines)
        if html != self._info_html:
            self._info_html = html
            self.info.setHtml(html)
        self.info.setVisible(bool(lines))
        if inx is not None and num > 1:
            self.detection_ring.setData([self.detection_x[inx]], [self.detection_y[inx]])
            self.detection_ring.show()
        else:
            self.detection_ring.hide()
