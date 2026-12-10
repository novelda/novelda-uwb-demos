# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

import numpy as np
import pyqtgraph as pg
from pyqtgraph.Qt.QtWidgets import QLabel
from pyqtgraph.Qt import QtGui, QtCore

from ULPPPlotter.ulpp_data import ULPPDetectionData, ULPPZoneData
from NoveldaUtils.playback_time_helper import get_inx_from_to
from NoveldaUtils.plotui import theme as th

# one rgb per detection index, the categorical series colors, cycled if there are more
# detections than colors
DET_TRAIL_RGBS = [tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in th.SERIES]

# the style of the info labels drawn on the plots
LABEL_CSS = (f"QLabel {{ background-color: {th.css_rgba(th.SURFACE, 225)}; border: 1px solid {th.BORDER};"
             f" border-radius: 6px; padding: 5px 7px; color: {th.TEXT}; font-size: 12px; }}")


class DetectionTrailPlot:
    """
    All points of one detection index (detection 0, detection 1, ...) over the
    plottet history. Zone-agnostic: a detection is just x,y points in time.
    """

    def __init__(self,
                 det_inx: int,
                 rgb: tuple[int, int, int] = (0, 128, 255),
                 hist_max_alpha: int = 140,
                 time_decay_ms: int = 5000,
                 spot_size_in_m: float = 0.2
                 ) -> None:
        """time_decay_ms will be used to tune size and alpha of detections with age"""

        # the last (newest) detection is drawn fully opaque,
        # older points fade in alpha and shrink in size with age

        self.det_inx = det_inx
        self.rgb = tuple(rgb)
        self.hist_max_alpha = hist_max_alpha

        self.scat_data_x: np.ndarray = np.zeros(0, dtype=float)
        self.scat_data_y: np.ndarray = np.zeros(0, dtype=float)

        self.scat_item = pg.ScatterPlotItem(pxMode=False)
        self.scat_item.setVisible(False)

        # newest point gets its own brush
        self.scat_last_det_brush = pg.mkBrush([*self.rgb, 255])

        # alpha -> brush, made once per alpha value and reused, mkBrush per point and frame is slow
        self._alpha_brushes: dict[int, QtGui.QBrush] = {}

        # brushes for detection history
        self.scat_brushes: list[QtGui.QBrush] = []
        # size of the spots decreasing with age
        self.scat_sizes: np.ndarray = np.zeros(0, dtype=float)

        self._last_total_num_points_plottet = 0
        self._last_timestamp_slice = []
        self.time_decay_ms = time_decay_ms
        self.spot_size_in_m = spot_size_in_m

        # newest plottet point, handy for the label
        self.last_x: float = None
        self.last_y: float = None
        # timestamp of the newest plottet point
        self.last_det_ts: int = None

    def set_data(self, x_vals: list[float], y_vals: list[float], valid_timestamps: list[int],
                 inx_from: int, inx_to: int, curr_ts: int):
        """
        x, y [inx_to] is the last detection, so total points = 1 + inx_to - inx_from
        if inx_from == inx_to then only the one/last detection at inx_to is plottet,
        if no detections then don't call this at all, call clear_all_dets

        age is measured from curr_ts, not from the newest point of this detection, so a
        detection that stopped coming keeps fading out instead of freezing as it was
        """

        # inx_to += 1 to get the last detection from slices
        inx_to += 1
        num_hist = inx_to - inx_from

        self._last_total_num_points_plottet = num_hist
        self._last_timestamp_slice = valid_timestamps[inx_from:inx_to] # inx_to is already += 1, we get the last detection from slice

        # do the arrays need resizing
        if self.scat_data_x.size != num_hist:
            self.scat_data_x = np.array(x_vals[inx_from:inx_to], dtype=float)
            self.scat_data_y = np.array(y_vals[inx_from:inx_to], dtype=float)
        else:
            self.scat_data_x[:] = x_vals[inx_from:inx_to]
            self.scat_data_y[:] = y_vals[inx_from:inx_to]

        self.last_x = float(self.scat_data_x[-1])
        self.last_y = float(self.scat_data_y[-1])
        self.last_det_ts = self._last_timestamp_slice[-1]

        self._apply_look(curr_ts)

    def is_current(self, curr_ts: int):
        """was this detection there at curr_ts"""
        return self._last_total_num_points_plottet > 0 and self.last_det_ts == curr_ts

    def _brush_for_alpha(self, alpha: int) -> QtGui.QBrush:
        brush = self._alpha_brushes.get(alpha)
        if brush is None:
            brush = pg.mkBrush([self.rgb[0], self.rgb[1], self.rgb[2], alpha])
            self._alpha_brushes[alpha] = brush
        return brush

    def _apply_look(self, curr_ts: int):
        """sizes and colors/brushes for the points we hold; size and alpha decay with age"""

        ages = curr_ts - np.array(self._last_timestamp_slice, dtype=float)

        # points at or over time_decay_ms get alpha 0 and size 0.1, errstate for a decay time of 0
        fresh = ages < self.time_decay_ms
        with np.errstate(divide='ignore', invalid='ignore'):
            fade = 1.0 - (ages / self.time_decay_ms)
            alphas = np.where(fresh, np.minimum((self.hist_max_alpha * fade).astype(int), 255), 0)

        self.scat_brushes = [self._brush_for_alpha(alpha) for alpha in alphas.tolist()]
        self.scat_sizes = np.where(fresh, self.spot_size_in_m * fade, 0.1)

        # only a detection from the frame we are on gets the newest-detection look
        if self.last_det_ts == curr_ts:
            self.scat_brushes[-1] = self.scat_last_det_brush
            self.scat_sizes[-1] = self.spot_size_in_m

        self.scat_item.setData(x=self.scat_data_y, y=self.scat_data_x,  # x = y but inverted
                               brush=self.scat_brushes, size=self.scat_sizes, pen=None)
        self.scat_item.setVisible(True)

    def clear_all_dets(self):
        """Clears all plottet points of this detection index"""
        self.scat_item.setVisible(False)
        self._last_total_num_points_plottet = 0
        self._last_timestamp_slice = []
        self.last_x = None
        self.last_y = None
        self.last_det_ts = None


class DetectionZonePlot:
    """
    One drawn detection zone. Holds no detections, only the polygon and the
    latest (state, confidence) of the zone; color follows the state.
    """

    def __init__(self,
                 zone_inx: int,
                 x_points: np.ndarray,
                 y_points: np.ndarray,
                 zone_active_clr=(63, 185, 80, 70),
                 zone_inactive_clr=th.color_alpha(th.MUTED, 30)
                 ) -> None:

        self.zone_x_points: np.ndarray = x_points
        self.zone_y_points: np.ndarray = y_points
        self.zone_inx = zone_inx
        self.plot_item: pg.QtWidgets.QGraphicsPathItem = None

        self.zone_active_pen     = pg.mkPen(zone_active_clr, width=2)
        self.zone_active_brush   = pg.mkBrush(zone_active_clr)
        self.zone_inactive_pen   = pg.mkPen(zone_inactive_clr, width=2)
        self.zone_inactive_brush = pg.mkBrush(zone_inactive_clr)

        # latest values, confidence is only kept here, it's plottet elsewhere
        self.state: int = 0
        self.confidence: int = 0

        self.draw_graphics_zone()

    def draw_graphics_zone(self):

        qpath = pg.arrayToQPath(x=self.zone_x_points, y=self.zone_y_points, connect='all')

        self.plot_item = pg.QtWidgets.QGraphicsPathItem(qpath)
        self.set_zone_state(0)

    def set_zone_state(self, state: int, confidence: int = 0):
        """
        Changes color based on the zone state, confidence is just stored
        """
        self.state = state
        self.confidence = confidence

        if state:
            self.plot_item.setPen(self.zone_active_pen)
            self.plot_item.setBrush(self.zone_active_brush)
        else:
            self.plot_item.setPen(self.zone_inactive_pen)
            self.plot_item.setBrush(self.zone_inactive_brush)

    def is_active(self):
        return bool(self.state)


class TopViewPlot:

    def __init__(self, history_ms, px_width=2):

        self.graphics_lay_w = pg.GraphicsLayoutWidget()
        self.plot_item: pg.PlotItem = self.graphics_lay_w.addPlot()
        self.px_width = px_width

        # zones per radar mode, only 2D modes have any; detection_zones is the set of the
        # mode that is plotted right now, see show_zone_set
        self.zone_sets: dict[int, list[DetectionZonePlot]] = {}
        self.shown_zone_mode: int = None
        self.detection_zones: list[DetectionZonePlot] = []
        self.detection_trails: list[DetectionTrailPlot] = []

        self.history_ms = history_ms

        self.top_view = True

        # Configure plot
        self.plot_item.setMenuEnabled(False)
        self.plot_item.hideButtons()
        self.plot_item.invertX(True)

        self.plot_item.setAspectLocked(True)
        self.plot_item.disableAutoRange()

        self.graphics_lay_w.setBackground(th.PLOT_BG)

        self.rtext_anch_ninv = QtCore.QPointF(0.5, 0.0)
        self.rtext_anch_inv = QtCore.QPointF(0.5, 1.0)

        self.rtext_items: list[pg.TextItem] = []

        th.style_plot(self.plot_item, "y", "m", "x", "m", grid=False)

        self.det_label = QLabel("No Detections")
        # minimum, not fixed: the zone lines are wider than 100px and adjustSize must grow it
        self.det_label.setMinimumWidth(100)
        self.det_label.setStyleSheet(LABEL_CSS)
        self.det_label_proxyw = self.graphics_lay_w.scene().addWidget(self.det_label)
        self.plot_item.getViewBox().sigResized.connect(self._reposition_det_label)
        self._reposition_det_label()

        # label is written by update_detections and update_zones separately, see
        # _refresh_det_label for the order they end up in
        self._dets_label_text = ""
        self._zones_label_text = ""
        # text det_label shows, setText / adjustSize only when it changes
        self._shown_label_text: str = None

        self.default_ylims = []
        self.default_xlims = []

    def change_max_history_ms(self, newval: int):
        """Will take effect on next update"""
        self.history_ms = newval
        for trail in self.detection_trails:
            trail.time_decay_ms = self.history_ms

    def _reposition_det_label(self):
        # the corner of the data area, the plot item also has the axes
        topleft = self.plot_item.getViewBox().sceneBoundingRect().topLeft()
        self.det_label_proxyw.setPos(topleft.x() + 10, topleft.y() + 10)

    def set_max_range(self, radius_max: float):

        a_bit_more = radius_max * 0.1

        xmin = -(radius_max + a_bit_more)
        xmax = radius_max + a_bit_more
        ymin = -a_bit_more
        ymax = radius_max + a_bit_more

        self.default_xlims = (xmin, xmax)
        self.default_ylims = (ymin, ymax)

        self.reset_limits()

    def reset_limits(self):
        # both at once and no padding: the asked range is exactly the defaults, the 1D range
        # view of the ULPP plotter copies it
        self.plot_item.setRange(xRange=self.default_xlims, yRange=self.default_ylims, padding=0)


    def invert_top_view(self):
        if not self.top_view:
            self.plot_item.invertY(False)
            self.plot_item.invertX(True)
            self.top_view = True

            # set anchors on the range
            for rtext in self.rtext_items:
                rtext.setAnchor(self.rtext_anch_ninv)

        else:
            self.plot_item.invertY(True)
            self.plot_item.invertX(False)
            self.top_view = False

            for rtext in self.rtext_items:
                rtext.setAnchor(self.rtext_anch_inv)

    def gen_detection_zones_from_buffs(self, mode: int, xy_points: np.ndarray, xy_index_buff: np.ndarray):
        """
        xy_points holds all the points { (x0, y0), (x1, y1), .... } BUT as a flat array
        xy_index_buff tells us where the zones start and end, in point units (not flat-array units), example:
        xy_index_buff = {0, 5};
        first zone starts at point 0 (x0, y0) ends at point 4 (x4, y4),
        second zone starts at point 5 ends at the end (whatever is left)

        The zones belong to radar mode `mode` and stay hidden until show_zone_set(mode).
        """

        zones = self.zone_sets.setdefault(mode, [])

        flat_finished_indices = np.append(xy_index_buff*2, len(xy_points))

        for i in range(len(flat_finished_indices)-1):
            start_inx = flat_finished_indices[i]
            end_inx = flat_finished_indices[i+1]
            x_points = xy_points[start_inx+1:end_inx:2] # y = x, beacuse radar folk like that way
            y_points = xy_points[start_inx:end_inx:2] # x = y
            zones.append(DetectionZonePlot(len(zones), x_points, y_points))
            zones[-1].plot_item.setVisible(False)
            self.plot_item.addItem(zones[-1].plot_item)

    def max_num_zones(self):
        """zone count of the mode with the most zones"""
        return max((len(zones) for zones in self.zone_sets.values()), default=0)

    def show_zone_set(self, mode: int):
        """Shows the zones of mode and hides the rest, a mode without zones (1D) shows none"""

        if mode == self.shown_zone_mode:
            return

        for zone_mode, zones in self.zone_sets.items():
            for zone in zones:
                zone.plot_item.setVisible(zone_mode == mode)

        self.detection_zones = self.zone_sets.get(mode, [])
        self.shown_zone_mode = mode

    def _get_or_make_trail(self, det_inx: int) -> DetectionTrailPlot:
        """detection trails are made on demand, one per detection index"""
        while len(self.detection_trails) <= det_inx:
            new_inx = len(self.detection_trails)
            new_trail = DetectionTrailPlot(
                new_inx,
                rgb=DET_TRAIL_RGBS[new_inx % len(DET_TRAIL_RGBS)],
                time_decay_ms=self.history_ms
            )
            self.detection_trails.append(new_trail)
            self.plot_item.addItem(new_trail.scat_item)

        return self.detection_trails[det_inx]

    def update_detections(self, det_data_lst: list[ULPPDetectionData], curr_ts: int, from_ts: int = None):
        """
        Plots the x,y history of every detection in det_data_lst, one trail
        (color) per detection index. Detections are unrelated to zones.
        """

        if from_ts is None:
            from_ts = curr_ts - self.history_ms

        for det_inx, det_data in enumerate(det_data_lst):

            trail = self._get_or_make_trail(det_inx)

            if not det_data.valid_timestamps:
                trail.clear_all_dets()
                continue

            # check valid timestamps, get inx
            low, high = get_inx_from_to(det_data.valid_timestamps, from_ts, curr_ts)

            if low is None:
                trail.clear_all_dets()
                continue

            trail.set_data(det_data.xs, det_data.ys, det_data.valid_timestamps, low, high, curr_ts)

        # detections that are gone from the data shouldn't linger on the plot
        for det_inx in range(len(det_data_lst), len(self.detection_trails)):
            self.detection_trails[det_inx].clear_all_dets()

        self._dets_label_text = self._build_dets_label_text(curr_ts)
        self._refresh_det_label()

    def _build_dets_label_text(self, curr_ts: int):
        """only the detections that are there at curr_ts get a line"""

        detlabel_text = ""

        for trail in self.detection_trails:

            if not trail.is_current(curr_ts):
                continue

            detlabel_text += (
                f'<span style="color:rgb({trail.rgb[0]},{trail.rgb[1]},{trail.rgb[2]});font-weight:bold">Det {trail.det_inx}</span><br>'
                f'&nbsp;&nbsp;X: {trail.last_x:.2f}<br>'
                f'&nbsp;&nbsp;Y: {trail.last_y:.2f}<br>'
            )

        return detlabel_text

    def update_zones(self, zone_data_lst: list[ULPPZoneData], curr_ts: int):
        """
        Zones only carry (state, confidence); state picks the zone color, both go
        into the label.
        """

        zonelabel_text = ""

        # zones we get no data for are assumed to be in no presence
        zone_frames: dict[int, tuple[int, int]] = {}

        for zone_data in zone_data_lst:

            if zone_data.zone_inx >= len(self.detection_zones):
                continue

            frame = zone_data.get_frame_from_sf_ts(curr_ts)

            # no data at this timestamp means no presence
            zone_frames[zone_data.zone_inx] = frame if frame is not None else (0, 0)

        for zone_plot in self.detection_zones:

            state, confidence = zone_frames.get(zone_plot.zone_inx, (0, 0))
            zone_plot.set_zone_state(state, confidence)

            active = zone_plot.is_active()
            clr = th.GOOD if active else th.MUTED
            zonelabel_text += (
                f'<span style="font-weight:bold">Zone {zone_plot.zone_inx}:</span><br>'
                f'&nbsp;&nbsp;<span style="color:{clr};font-weight:bold">'
                f'{"Presence" if active else "No Presence"}</span><br>'
                f'&nbsp;&nbsp;Confidence: {float(zone_plot.confidence):.0f}%<br>'
            )

        self._zones_label_text = zonelabel_text
        self._refresh_det_label()

    def _refresh_det_label(self):
        # zones first: they come every frame, detections don't, so anchoring the zones at
        # the top keeps them from jumping around as detections appear and disappear
        text = self._zones_label_text + self._dets_label_text
        text = text if len(text) else "No Detections"

        # called twice per frame, by update_detections and update_zones
        if text == self._shown_label_text:
            return

        self._shown_label_text = text
        self.det_label.setText(text)
        self.det_label.adjustSize()

    def draw_fov_lines_with_tags(self, rmax, d_range, d_angle, angle_min, angle_max):

        angle_min = angle_min * np.pi / 180
        angle_max = angle_max * np.pi / 180
        d_angle = d_angle * np.pi / 180

        num_ranges = int(rmax / d_range) + 1
        ranges = np.linspace(0, rmax, num_ranges)

        num_angles = int((angle_max - angle_min) / d_angle) + 1
        angles = np.linspace(angle_min, angle_max, num_angles)

        grid_pen = pg.mkPen(th.color_alpha("#FFFFFF", 55), width=1)
        for r in ranges:
            highres_angles = np.linspace(angle_min, angle_max, max(int(30 * r), 2))
            x = r * np.cos(highres_angles)
            y = r * np.sin(highres_angles)
            self.plot_item.plot(y, x, pen=grid_pen, antialias=True)

        for a in angles:
            x = ranges * np.cos(a)
            y = ranges * np.sin(a)
            self.plot_item.plot(y, x, pen=grid_pen)

        for r in ranges:
            x = r * np.cos(angle_min)
            y = r * np.sin(angle_min)
            new_text_item = pg.TextItem(f'{r:.0f} m', color=th.MUTED, anchor=self.rtext_anch_ninv)
            self.plot_item.addItem(new_text_item)
            new_text_item.setPos(y, x)
            self.rtext_items.append(new_text_item)

        bit_more = 1.03

        for a in angles:
            x = rmax * np.cos(a)
            y = rmax * np.sin(a)
            new_text_item = pg.TextItem(f'{a * 180 / np.pi:.0f}°', color=th.MUTED, anchor=(0.5, 0.5))
            self.plot_item.addItem(new_text_item)
            new_text_item.setPos(y*bit_more, x*bit_more)
