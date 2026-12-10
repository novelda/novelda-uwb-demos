# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from __future__ import annotations

import bisect

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout,
                               QWidget)

from NoveldaUtils.plotui import theme as th
from NoveldaUtils.plotui.base import PlotterBase
from NoveldaUtils.plotui.plots import PlotTile, TileGrid
from NoveldaUtils.plotui.widgets import Card, InfoTable, Pill, RangeEdit, Segmented, switch_row

from ULPPPlotter.power_plot import TRIGGER_COLOR, PowerPerBinPlot
from ULPPPlotter.detection_stats import DetectionStatistics, fmt_duration, fmt_pct
from ULPPPlotter.detection_stats_window import DetectionStatsWindow
from ULPPPlotter.time_series_plot import TimeSeriesPlot, mode_color
from ULPPPlotter.top_view_plot import TopViewPlot
from ULPPPlotter.top_view_range_plot import TopViewRangePlot
from ULPPPlotter.ulpp_data import (RadarSourceParams, ULPPNodeParams, ULPPPlotterStorage, UlppDetInx,
                                     ULPPDataFrame)

# the middle time plot shows one of these
MIDDLE_PLOTS = ("Range", "Angle", "SNR", "Mode")

# power axis of the power plot in dB when PowerLimVec of the mode is {}. The 2D top leaves room for the
# first threshold bins, which are 23 dB above the rest and reach 26 dB in modes with 48 pulses per frame
DEFAULT_POWER_LIMS_2D = (-80.0, 40.0)
DEFAULT_POWER_LIMS_1D = (-60.0, 40.0)


class ConfidenceBar(QWidget):
    """The confidence as a bar from 0 to 100 %, with marks at the enter and leave limits."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(30)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.value = 0.0
        self.enter: float = None
        self.leave: float = None
        self.color = th.ACCENT

    def set_values(self, value: float, enter: float | None, leave: float | None, color: str):
        new = (float(value), enter, leave, color)
        if new != (self.value, self.enter, self.leave, self.color):
            self.value, self.enter, self.leave, self.color = new
            self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        track = QRectF(0, 4, w, 10)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(th.BORDER))
        p.drawRoundedRect(track, 5, 5)
        frac = min(max(self.value / 100.0, 0.0), 1.0)
        if frac > 0:
            p.setBrush(QColor(self.color))
            p.drawRoundedRect(QRectF(0, 4, max(10.0, w * frac), 10), 5, 5)
        font = QFont()
        font.setPointSize(7)
        p.setFont(font)
        for limit, text in ((self.enter, "enter"), (self.leave, "leave")):
            if limit is None:
                continue
            x = w * min(max(limit / 100.0, 0.0), 1.0)
            p.setPen(QPen(QColor(th.TEXT), 2))
            p.drawLine(int(x), 1, int(x), 17)
            p.setPen(QColor(th.MUTED))
            p.drawText(QRectF(x - 30, 17, 60, 12), Qt.AlignCenter, text)
        p.end()


class PresenceCard(QFrame):
    """The presence of the shown frame in large text, its confidence and its mode."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Tile")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(6)
        top = QHBoxLayout()
        self.dot = QLabel("●")
        self.state = QLabel("WAITING")
        self.mode = Pill("", th.MUTED)
        top.addWidget(self.dot)
        top.addWidget(self.state)
        top.addStretch(1)
        top.addWidget(self.mode)
        lay.addLayout(top)
        conf_row = QHBoxLayout()
        caption = QLabel("Confidence")
        caption.setObjectName("Muted")
        self.conf_value = QLabel("-")
        self.conf_value.setStyleSheet("font-size: 15pt; font-weight: 600;")
        conf_row.addWidget(caption)
        conf_row.addStretch(1)
        conf_row.addWidget(self.conf_value)
        lay.addLayout(conf_row)
        self.bar = ConfidenceBar()
        lay.addWidget(self.bar)
        self.detail = QLabel("")
        self.detail.setObjectName("Muted")
        self.detail.setTextFormat(Qt.RichText)
        lay.addWidget(self.detail)
        self._shown = None
        self.set_state(None, 0.0, None, None, None, None, "")

    def set_state(self, present, confidence, enter, leave, mode, is_1d, detail: str):
        key = (present, round(float(confidence), 1), enter, leave, mode, is_1d, detail)
        if key == self._shown:
            return
        self._shown = key
        if present is None:
            color, text = th.MUTED, "WAITING"
        elif present:
            color, text = th.GOOD, "PRESENCE"
        else:
            color, text = th.MUTED, "NO PRESENCE"
        self.dot.setStyleSheet(f"color: {color}; font-size: 22pt;")
        self.state.setStyleSheet(f"color: {color if present else th.TEXT}; font-size: 22pt; font-weight: 700;")
        self.state.setText(text)
        self.conf_value.setText("-" if present is None else f"{confidence:.0f} %")
        self.bar.set_values(confidence, enter, leave, th.GOOD if present else th.ACCENT)
        if mode is None:
            self.mode.hide()
        else:
            # only a 1D mode, which needs hand-edited parameters, gets a type
            dims = " · 1D" if is_1d else ""
            self.mode.set_state(f"MODE {mode}{dims}", mode_color(mode))
            self.mode.show()
        self.detail.setText(detail)


class ULPPPlotter(PlotterBase):
    """ULPP: the detections seen from above (2D) or as range arcs (1D), the presence and
    its confidence, the power per range bin with the detection threshold, and time plots of
    the presence, the confidence and of range, angle, SNR or mode."""

    title = "ULPP"
    settings_name = "ULPP"
    params_class = ULPPNodeParams

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.pixel_width = 2

        self.storage = ULPPPlotterStorage()
        self.storage.init_per_zone_data(1)
        # the timeline of the Transport is the timestamp list of the storage
        self.timestamps = self.storage.timestamps

        self.range_view_plot: TopViewRangePlot = None
        self.top_view_plot: TopViewPlot = None
        self.ppb_plot: PowerPerBinPlot = None
        self.bm_time_plots: list[TimeSeriesPlot] = []
        self.bm_middle_plot: TimeSeriesPlot = None
        self.did_init_first_frame = False

        # data frames the storage could not take, see store_frame
        self.skipped_frames = 0

        # None until the first data frame tells us which ULPP output we are getting,
        # True is the production (simple) output, False the debug (full) one; it never
        # changes while running, see init_output_mode
        self.simple_output: bool = None
        self.add_frame_func = None

        self.radar_configs: dict[int, RadarSourceParams] = {}
        # mode whose zones / trigger range are currently drawn, see show_mode_geometry
        self.plotted_geometry_mode: int = None
        self.current_config: RadarSourceParams = None
        self.plotted_config: RadarSourceParams = None
        # True once the user types power limits, they then stay over mode switches until Reset view
        self.power_lims_typed = False

        # with DetectionStatistics in the parameters, see on_params
        self.det_stats: DetectionStatistics = None
        self.stats_window: DetectionStatsWindow = None
        self._stats_failed = False

    # ---------------------------------------------------------------------- ui

    def build_ui(self):
        top = QHBoxLayout()
        top.setSpacing(8)
        self.view_tile = PlotTile("Top view")
        self.view_stack = QStackedWidget()
        self.view_tile.body.addWidget(self.view_stack)
        top.addWidget(self.view_tile, 5)
        self.right_col = QVBoxLayout()
        self.right_col.setSpacing(8)
        self.presence_card = PresenceCard()
        self.right_col.addWidget(self.presence_card)
        self.ppb_plot = PowerPerBinPlot(self.pixel_width)
        self.right_col.addWidget(self.ppb_plot, 1)
        top.addLayout(self.right_col, 4)
        self.win.plot_lay.addLayout(top, 3)
        self.top_row = top

        self.presence_tile = PlotTile("Presence")
        self.middle_tile = PlotTile("")
        self.middle_seg = Segmented([(name, name) for name in MIDDLE_PLOTS], "Range")
        self.middle_seg.setFixedWidth(240)
        self.middle_seg.changed.connect(self.change_bm_plot)
        self.middle_tile.tools.addWidget(self.middle_seg)
        self.middle_stack = QStackedWidget()
        self.middle_tile.body.addWidget(self.middle_stack)
        self.confidence_tile = PlotTile("Confidence")
        self.time_grid = TileGrid()
        self.time_grid.set_tiles([self.presence_tile, self.middle_tile, self.confidence_tile], 3)
        self.win.plot_lay.addWidget(self.time_grid, 2)

        self.mode_pill = self.win.add_pill(Pill("", th.MUTED))
        self.mode_pill.hide()

        # shown by on_params when the preset turns DetectionStatistics on
        self.stats_btn = self.win.add_header_button("stats", "Detection statistics (S)")
        self.stats_btn.clicked.connect(self.show_detection_stats)
        self.stats_btn.hide()
        self.stats_card = self.win.add_card(Card("Detection statistics"))
        self.stats_table = InfoTable()
        self.stats_card.add_widget(self.stats_table)
        self.stats_card.add_buttons(("Open statistics", self.show_detection_stats),
                                    tooltip="Where the detections are, over the whole run (S)")
        self.stats_card.hide()

        view = self.win.add_card(Card("Top view"))
        self.topview_hist = QSpinBox()
        self.topview_hist.setRange(0, 600)
        self.topview_hist.setSuffix(" s")
        self.topview_hist.setKeyboardTracking(False)
        view.add_row("Trail", self.topview_hist, "How long the detections stay on the top view")
        row, self.flip_sw = switch_row("Seen from the radar", False, "Turns the top view upside down")
        self.flip_sw.toggled.connect(lambda _on: self.invert_top_view())
        view.add_widget(row)

        self.ppb_card = self.win.add_card(Card("Power per bin"))
        self.range_edit = RangeEdit("m", 2, 0.5)
        self.range_edit.changed.connect(self.change_range_lims)
        self.ppb_card.add_row("Range", self.range_edit)
        self.power_edit = RangeEdit("dB", 1, 5.0)
        self.power_edit.changed.connect(self.change_power_lims)
        self.ppb_card.add_row("Power", self.power_edit)

        times = self.win.add_card(Card("Time plots"))
        self.timeseries_hist = QSpinBox()
        self.timeseries_hist.setRange(5, 3600)
        self.timeseries_hist.setSuffix(" s")
        self.timeseries_hist.setKeyboardTracking(False)
        times.add_row("History", self.timeseries_hist, "The time the time plots show")
        times.add_buttons(("Reset view", self.reset_view))

        self.mode_cards = {}
        self.mode_tables = {}
        for mode in (0, 1):
            card = self.win.add_card(Card(f"Mode {mode}"))
            card.title.setStyleSheet(f"color: {mode_color(mode)};")
            self.mode_tables[mode] = InfoTable()
            card.add_widget(self.mode_tables[mode])
            self.mode_cards[mode] = card
        algo = self.win.add_card(Card("Algorithm"))
        self.algo_table = InfoTable()
        algo.add_widget(self.algo_table)

    def help_plot_section(self):
        keys = [("Wheel", "Zoom the plot under the mouse"), ("Drag", "Move the plot"),
                ("Click", "Mark a point"), ("Right click", "Remove the marker of the power plot"),
                ("A  D", "Move the marker"),
                ("1 2 3 4", "Middle time plot: range, angle, SNR, mode")]
        if self.det_stats is not None:
            keys.append(("S", "Detection statistics"))
        return keys

    # ------------------------------------------------------------------ params

    def on_params(self, params: ULPPNodeParams):
        self.storage.mode_is_1d = {
            0: params.mode0_radar_config.is_1d,
            1: params.mode1_radar_config.is_1d,
        }
        self.init_generate_missing_params()
        self.init_top_view_plot()
        self.init_ppb_plot()
        self.init_time_series()
        self.set_info_tables()

        self.topview_hist.setValue(int(params.TopView_History_s))
        self.topview_hist.valueChanged.connect(self.change_topview_history)
        self.timeseries_hist.setValue(int(params.TimePlotsHistory))
        self.timeseries_hist.valueChanged.connect(self.change_timeseries_history)
        if params.InvertedTopView:
            self.flip_sw.blockSignals(True)
            self.flip_sw.setChecked(True)
            self.flip_sw.blockSignals(False)
        for widget in (self.top_view_plot.graphics_lay_w, self.range_view_plot.graphics_lay_w,
                       *(plot.graphics_lay for plot in self.bm_time_plots)):
            widget.setFocusPolicy(Qt.ClickFocus)

        if params.DetectionStatistics:
            self.det_stats = DetectionStatistics(params, self.frame_time)
            self.stats_btn.show()
            self.stats_card.show()
            self.update_stats_card()
            self._stats_timer = QTimer(self.win, interval=1000)
            self._stats_timer.timeout.connect(self.update_stats_card)
            self._stats_timer.start()
            self.win.help.set_sections(self._help_sections())

    def waiting_hint(self) -> str:
        if self.params.SendOutputOnPresenceChangeOnly:
            return "SendOutputOnPresenceChangeOnly is on, so data only comes when the presence changes"
        return "ULPP sends its output with every radar frame"

    def init_generate_missing_params(self):
        p = self.params
        # the production output has no power per bin, so a graph running it doesn't have
        # to hand us any threshold range vector
        if p.ThrRangeVecBin is None:
            p.ThrRangeVecBin = np.zeros(0, dtype=float)

        self._range_vec = p.ThrRangeVecBin.ravel().astype(float)
        self._range_vec = self._range_vec[:int(p.mode0_radar_config.MframesPerPulse * 16)]

        max_frames = self.max_buffered_frames()
        self.storage.ppb_storage.acc_value = p.AccumulationWeight
        self.storage.drop_thresh_to_cut = int(1.5 * max_frames)
        self.storage.drop_to_keep = max_frames

    def init_top_view_plot(self):
        p = self.params
        self.top_view_plot = TopViewPlot(history_ms=p.TopView_History_s * 1000)
        self.top_view_plot.draw_fov_lines_with_tags(
            rmax=p.TopViewMaxRange_m,
            d_range=p.TopView_dRange_m,
            d_angle=p.TopView_dFOVdeg,
            angle_min=p.TopView_FOVdeg / 2 * (-1),
            angle_max=p.TopView_FOVdeg / 2
        )

        # every mode has its own zones, ULPP_Total only uses them in a 2D mode so a 1D mode
        # gets none; a mode we don't know the type of (no RxMaskSequence) gets them if it has any
        for mode, config in ((0, p.mode0_radar_config), (1, p.mode1_radar_config)):
            if config.is_1d or config.DetectionZoneXYPoints is None or not len(config.DetectionZoneXYPoints):
                continue
            # ULPP_Total needs the index buffer, if we didn't get it assume the usual single zone
            xy_index_buff = config.DetectionZoneXYIndexBuffer
            if xy_index_buff is None or not len(xy_index_buff):
                xy_index_buff = np.zeros(1, dtype=int)
            self.top_view_plot.gen_detection_zones_from_buffs(
                mode, xy_points=config.DetectionZoneXYPoints, xy_index_buff=xy_index_buff)

        # the params tell us how many zones there are, storage needs room for the mode with the most
        self.storage.init_per_zone_data(self.top_view_plot.max_num_zones())
        self.top_view_plot.set_max_range(p.TopViewMaxRange_m)

        self.range_view_plot = TopViewRangePlot()
        self.range_view_plot.init_plot(zone_rmin=0.0, zone_rmax=p.TopViewMaxRange_m)
        # the range view (1D) and the top view (2D) swap places with the mode, so they must show
        # the same area at the same scale or a mode switch looks like a jump to other coordinates.
        # Aspect is locked, so neither view has a title: it would take height off the view box
        self.copy_top_view_range(self.top_view_plot.plot_item, self.range_view_plot.plot)

        # after the fov lines, inverting also flips the anchors of their range tags
        if p.InvertedTopView:
            self.invert_top_view()

        self.view_stack.addWidget(self.top_view_plot.graphics_lay_w)
        self.view_stack.addWidget(self.range_view_plot.graphics_lay_w)
        self.view_stack.setCurrentWidget(self.top_view_plot.graphics_lay_w)

    def init_ppb_plot(self):
        p = self.params
        if p.AccumulationStartRange is not None:
            self.storage.ppb_storage.acc_start_bin = np.searchsorted(self._range_vec, p.AccumulationStartRange)

        self.ppb_plot.set_accumulation(self.storage.ppb_storage.acc_start_bin, p.AccumulationWeight)
        # threshold / noise floor lines are drawn once the first frame brings us a
        # noise floor for its radar config, see check_radar_config
        self.range_edit.set_defaults(0.0, 12.0)
        self.power_edit.set_defaults(*DEFAULT_POWER_LIMS_2D)

    def init_time_series(self):
        p = self.params
        max_history_ms = p.TimePlotsHistory * 1000.0
        color = th.SERIES[0]
        pen = pg.mkPen(color, width=self.pixel_width + 1)
        brush = pg.mkBrush(color)

        # scatter for sparse data, lines for always appended
        self.series_presence = TimeSeriesPlot("Presence", yaxis_label="State", ylims=(-0.1, 1.1),
                                              max_history_ms=max_history_ms, pixel_width=self.pixel_width)
        self.series_presence.make_new_zone_data(0, pg.mkPen(th.GOOD, width=self.pixel_width + 1),
                                                pg.mkBrush(th.GOOD), do_scatter=False)
        self.series_presence.set_y_ticks([0, 1])
        self.series_presence.set_mode_legend_title({mode: self.storage.mode_is_1d[mode] for mode in self.used_modes()})
        self.presence_tile.set_title("Presence", self.series_presence.title_html)
        self.presence_tile.sub_label.setTextFormat(Qt.RichText)

        self.series_angle = TimeSeriesPlot("Angle", yaxis_label="Angle (°)", ylims=(-100.0, 100.0),
                                           max_history_ms=max_history_ms, pixel_width=self.pixel_width)
        self.series_angle.make_new_zone_data(0, pen, brush, do_scatter=True, do_lines=False)
        self.series_range = TimeSeriesPlot("Range", yaxis_label="Range (m)", ylims=(0, 12),
                                           max_history_ms=max_history_ms, pixel_width=self.pixel_width)
        self.series_range.make_new_zone_data(0, pen, brush, do_scatter=True, do_lines=False)
        self.series_snr = TimeSeriesPlot("SNR", yaxis_label="SNR (dB)", ylims=(0.0, 100.0),
                                         max_history_ms=max_history_ms, pixel_width=self.pixel_width)
        self.series_snr.make_new_zone_data(0, pen, brush, do_scatter=True, do_lines=False)
        self.series_mode = TimeSeriesPlot("Mode", yaxis_label="Mode", ylims=(-0.1, 1.1),
                                          max_history_ms=max_history_ms, pixel_width=self.pixel_width)
        self.series_mode.make_new_zone_data(0, pen, brush, do_scatter=False, do_lines=True)
        self.series_mode.set_y_ticks([0, 1])
        self.series_confidence = TimeSeriesPlot("Confidence", yaxis_label="Confidence (%)", ylims=(-1.0, 101.0),
                                                max_history_ms=max_history_ms, pixel_width=self.pixel_width)

        # the two confidence limits are per radar config, they get their values in
        # check_radar_config once we know the mode of the plotted frame
        self.conf_out_of_pres_line = self.series_confidence.plot_static_line(y=0.0, label="", color=th.GOOD)
        self.conf_in_pres_line = self.series_confidence.plot_static_line(y=0.0, label="", color=th.REFERENCE)
        for line in (self.conf_out_of_pres_line, self.conf_in_pres_line):
            line.setPen(pg.mkPen(line.pen.color(), width=1, style=Qt.DashLine))
            line.setVisible(False)
        self.series_confidence.make_new_zone_data(0, pen, brush, do_scatter=False, do_lines=True)

        self.bm_time_plots = [self.series_presence, self.series_angle, self.series_range, self.series_snr,
                              self.series_mode, self.series_confidence]
        self.bm_name_to_plot = {plot.title: plot for plot in (self.series_range, self.series_angle,
                                                              self.series_snr, self.series_mode)}

        self.presence_tile.body.addWidget(self.series_presence.graphics_lay)
        self.confidence_tile.body.addWidget(self.series_confidence.graphics_lay)
        for name in MIDDLE_PLOTS:
            self.middle_stack.addWidget(self.bm_name_to_plot[name].graphics_lay)
        # the marked point of a time plot is shown in the title row of its tile
        self.series_presence.show_readout = self.presence_tile.set_readout
        self.series_confidence.show_readout = self.confidence_tile.set_readout
        for plot in self.bm_name_to_plot.values():
            plot.show_readout = self.middle_tile.set_readout

        self.bm_middle_plot = self.bm_name_to_plot.get(p.DefaultMiddlePlot, self.series_range)
        self.middle_seg.set_current(self.bm_middle_plot.title)
        self.middle_stack.setCurrentWidget(self.bm_middle_plot.graphics_lay)

    def used_modes(self) -> tuple[int, ...]:
        """Dual mode uses both modes, single mode only the one ModeStartingSet selects."""
        p = self.params
        if p.PowerModeScheme == 1:
            return 0, 1
        return (1,) if p.ModeStartingSet == 1 else (0,)

    def set_info_tables(self):
        p = self.params
        dual = p.PowerModeScheme == 1
        self.algo_table.set_rows([
            ("Power mode", "Dual" if dual else "Single"),
            ("Wait to leave Mode 1", f"{p.SecondsToWaitLeaveMode1} s" if dual else None),
            ("Output on presence change only", "Yes" if p.SendOutputOnPresenceChangeOnly else "No"),
            ("Accumulation weight", f"{p.AccumulationWeight:g}" if p.AccumulationWeight else None),
        ])
        # single mode only shows the parameters of the mode it runs
        for mode, card in self.mode_cards.items():
            card.setVisible(mode in self.used_modes())
        self.set_mode_info_tables()

    def mode_info_rows(self, config: RadarSourceParams):
        """The rows of one mode's parameter box. The noise floor only arrives with the first
        frame of its mode."""
        # weights first, then the two limits, see the ConfidenceValues layout
        conf = np.ravel(config.ConfidenceValues) if config.ConfidenceValues is not None else []
        conf_vals = [f"{val:g}" for val in conf] + [None] * max(0, 4 - len(conf))
        thresh_adjust = config.ThresholdLevelAdjustment_Linear
        return (
            # only a 1D mode, which needs hand-edited parameters, shows its type and trigger range
            ("Type", "1D" if config.is_1d else None),
            ("Trigger range", f"{config.TriggerRange1D:g} m" if config.is_1d else None),
            ("FPS", None if config.FPS is None else f"{config.FPS:g}"),
            ("Confidence to enter", conf_vals[2]),
            ("    weight", conf_vals[0]),
            ("Confidence to leave", conf_vals[3]),
            ("    weight", conf_vals[1]),
            ("Threshold adjust", None if thresh_adjust is None else f"{thresh_adjust:g}"),
            ("Noise floor", "-" if config.max_abs_noise is None else f"{config.max_abs_noise:.4g}"),
            ("PulsePeriod", config.PulsePeriod),
            ("MframesPerPulse", config.MframesPerPulse),
            ("PulsesPerIteration", config.PulsesPerIteration),
            ("IterationsPerFrame", config.IterationsPerFrame),
        )

    def set_mode_info_tables(self):
        """Called again when a config gains a value it didn't have at param time."""
        for mode, config in ((0, self.params.mode0_radar_config), (1, self.params.mode1_radar_config)):
            self.mode_tables[mode].set_rows(self.mode_info_rows(config))

    # ----------------------------------------------------------------- buffer

    def store_frame(self, data: ULPPDataFrame) -> bool:
        # the first data frame decides which output we plot, then it stays that way
        if self.simple_output is None:
            self.init_output_mode(data.ulpp_simple_data is not None)
        mark = self.det_stats.mark(self.storage) if self.det_stats is not None else None
        try:
            self.add_frame_func(data)
        except ValueError as e:
            # the storage did not change, the frame is left out
            self.skipped_frames += 1
            if self.skipped_frames == 1:
                print(f"Warning: {e}, frames like this are not plotted")
            return False
        if mark is not None:
            self.add_to_detection_stats(mark)
        if not self.did_init_first_frame:
            self.did_init_first_frame = True
            for timeseries in self.bm_time_plots:
                timeseries.first_timestamp = self.storage.first_timestamp
        return True

    def trim_buffer(self) -> int:
        return self.storage.drop_old_frames()

    def frame_seq(self, inx: int):
        return self.storage.sequence_numbers[inx]

    def init_output_mode(self, simple_output: bool):
        self.simple_output = simple_output
        if simple_output:
            self.add_frame_func = self.storage.add_from_ulpp_simple_output
            # no noise floor and no power per bin here, so check_radar_config can't build
            # the configs and never runs; is_1d is all the production output needs of them
            self.radar_configs = {0: self.params.mode0_radar_config, 1: self.params.mode1_radar_config}
            # no power per bin and no SNR in the production output
            self.ppb_plot.hide()
            self.right_col.addStretch(1)
            self.top_row.setStretch(1, 3)
            self.ppb_card.hide()
            self.middle_seg.buttons["SNR"].hide()
            if self.bm_middle_plot is self.series_snr:
                self.middle_seg.set_current("Range", emit=True)
            self.set_subtitle("Production output")
        else:
            self.add_frame_func = self.storage.add_from_ulpp_output
            self.set_subtitle("Full output")

    # ----------------------------------------------------------------- drawing

    def draw(self, inx: int, ts: int):
        if not self.simple_output:
            self.check_radar_config(inx)

        mode = int(self.storage.modes[inx])
        self.current_config = self.radar_configs[mode]

        # before update_zones, it updates the zones of the mode shown here
        self.show_mode_geometry(mode)
        is_1d = bool(self.current_config.is_1d)

        # only the view show_top_view shows for this mode is drawn, the hidden one is
        # drawn again on the first frame that shows it, before it comes up
        det_now = []
        for det in self.storage.ulpp_per_num_dets:
            frame = det.get_frame_from_sf_ts(ts)
            if frame is not None:
                det_now.append(frame)
        if not is_1d:
            self.top_view_plot.update_detections(self.storage.ulpp_per_num_dets, ts, self.topview_hist_floor_ts(ts))
            self.top_view_plot.update_zones(self.storage.ulpp_per_num_zones, ts)
        else:
            self.range_view_plot.update_plot([f[UlppDetInx.RANGE_IDX] for f in det_now],
                                             bool(self.storage.algo_states[inx]))
        self.show_top_view(is_1d)

        if not self.simple_output:
            self.update_ppb_plots(inx)
            self.ppb_plot.set_detections([f[UlppDetInx.RANGE_IDX] for f in det_now],
                                         [f[UlppDetInx.SIGNALPWR_IDX] for f in det_now])
            self.ppb_plot.refresh_readout()

        self.update_time_series(inx, ts)
        self.update_presence_card(inx, mode, is_1d, det_now)

    def update_presence_card(self, inx: int, mode: int, is_1d: bool, det_now: list):
        config = self.current_config
        conf = np.ravel(config.ConfidenceValues) if config.ConfidenceValues is not None else []
        enter = float(conf[2]) if len(conf) > 3 else None
        leave = float(conf[3]) if len(conf) > 3 else None
        present = bool(self.storage.algo_states[inx])
        since = self.state_duration_s(inx)
        detail = f"{'Presence' if present else 'No presence'} for <b style='color:{th.TEXT}'>{since:.1f} s</b>"
        if det_now:
            f = det_now[0]
            where = f"{f[UlppDetInx.RANGE_IDX]:.2f} m" if is_1d else \
                f"{f[UlppDetInx.RANGE_IDX]:.2f} m, {f[UlppDetInx.ANGLERAD_IDX]:.0f}°"
            more = f" and {len(det_now) - 1} more" if len(det_now) > 1 else ""
            detail += f" &nbsp;·&nbsp; detection at <b style='color:{th.TEXT}'>{where}</b>{more}"
        self.presence_card.set_state(present, float(self.storage.confidences[inx]),
                                     enter, leave, mode, is_1d, detail)
        dims = " · 1D" if is_1d else ""
        self.mode_pill.set_state(f"MODE {mode}{dims}", mode_color(mode))
        self.mode_pill.show()

    def state_duration_s(self, inx: int) -> float:
        """How long the presence state of frame inx has lasted, at most over the last 5000 frames."""
        lo = max(0, inx - 5000)
        states = np.asarray(self.storage.algo_states[lo:inx + 1], dtype=bool)
        changed = np.flatnonzero(states != states[-1])
        start = lo + (int(changed[-1]) + 1 if changed.size else 0)
        return (self.storage.timestamps[inx] - self.storage.timestamps[start]) / 1000

    def topview_hist_floor_ts(self, ts: int):
        floor_ts = ts - self.top_view_plot.history_ms
        # the top view and the range view swap on a 1D / 2D change, a switch between
        # two 2D modes keeps the history
        changes = self.storage.is_1d_change_timestamps
        inx = bisect.bisect_right(changes, ts)
        return max(floor_ts, changes[inx - 1]) if inx else floor_ts

    def check_radar_config(self, sf_inx: int):
        """The plot config of the mode of frame sf_inx, made with the first frame of the mode.
        Frames before the node knows the noise floor of the mode get a config without the noise
        floor and threshold lines, and the first frame with the noise floor makes it again."""
        mode = int(self.storage.modes[sf_inx])
        raw_noise = self.storage.max_abs_noise[sf_inx]
        noise_floor = None if raw_noise is None else float(raw_noise)
        known = self.radar_configs.get(mode)
        if known is not None and (known.max_abs_noise is not None or noise_floor is None):
            return

        config = self.params.mode0_radar_config if mode == 0 else self.params.mode1_radar_config
        config.is_1d = self.storage.is_1d[sf_inx]
        config.max_abs_noise = noise_floor
        config.mult = 10 if config.is_1d else 5
        num_bins = len(self.storage.ppb_storage.db_ppb[sf_inx])
        config.range_vec = self.params.ThrRangeVecBin[:num_bins]
        config.range_is_bins = config.range_vec.size < num_bins
        if config.range_is_bins:
            # no range of every bin in the parameters, the axis shows the bin numbers
            config.range_vec = np.arange(num_bins, dtype=float)
        if config.RangeLimVec is None or len(config.RangeLimVec) != 2:
            config.RangeLimVec = [config.range_vec[0], config.range_vec[-1]]
        if config.PowerLimVec is None or len(config.PowerLimVec) != 2:
            config.PowerLimVec = list(DEFAULT_POWER_LIMS_1D if config.is_1d else DEFAULT_POWER_LIMS_2D)

        thr_snr_power = self.params.ThrSNR_Power_1D if config.is_1d else self.params.ThrSNR_Power_2D
        if noise_floor is None:
            config.max_abs_noise_plotting = np.full_like(config.range_vec, np.nan)
        else:
            config.max_abs_noise_plotting = np.full_like(config.range_vec, config.mult * np.log10(noise_floor))
        if noise_floor is None or thr_snr_power is None:
            config.thresh_snr_plotting = np.full_like(config.range_vec, np.nan)
        else:
            config.thresh_snr_plotting = (
                config.mult * np.log10(thr_snr_power * noise_floor * config.ThresholdLevelAdjustment_Linear + 1e-16)
            )[:len(config.range_vec)]

        self.radar_configs[mode] = config
        # the config object is the same when it is made again, so its lines are drawn again
        self.plotted_config = None
        self.set_mode_info_tables()
        self.fix_timeseries_range_lims(config.RangeLimVec)

    def fix_timeseries_range_lims(self, newlims: list[float]):
        newmin = min(newlims[0], self.series_range.default_ylims[0])
        newmax = max(newlims[1], self.series_range.default_ylims[1])
        self.series_range.set_y_range(newmin, newmax)

    def update_confidence_lines(self, config: RadarSourceParams):
        """The in / out of presence confidence limits follow the mode of the plotted frame."""
        if config.ConfidenceValues is None:
            self.conf_out_of_pres_line.setVisible(False)
            self.conf_in_pres_line.setVisible(False)
            return
        self.conf_out_of_pres_line.setValue(config.ConfidenceValues[2])
        self.conf_in_pres_line.setValue(config.ConfidenceValues[3])
        self.conf_out_of_pres_line.setVisible(True)
        self.conf_in_pres_line.setVisible(True)

    def show_mode_geometry(self, mode: int):
        """The top view / range view draw what the mode of the plotted frame uses: its own
        zones if it's 2D, its own trigger range if it's 1D."""
        if mode == self.plotted_geometry_mode:
            return
        config = self.radar_configs[mode]
        self.top_view_plot.show_zone_set(mode)
        # add_const_line replaces the line of the previous 1D mode, same label
        if config.is_1d:
            self.range_view_plot.add_const_line(config.TriggerRange1D, pg.mkColor(TRIGGER_COLOR), "Trigger Range")
        if self.simple_output:
            self.update_confidence_lines(config)
        self.plotted_geometry_mode = mode

    @staticmethod
    def copy_top_view_range(src: pg.PlotItem, dst: pg.PlotItem):
        """dst gets the range src asked for (default limits or the user's zoom / pan). Both
        views sit in the same stack, same size, so with the same range asked they show the
        same area."""
        x_range, y_range = src.getViewBox().targetRange()
        dst.setRange(xRange=x_range, yRange=y_range, padding=0)

    def show_top_view(self, is_1d: bool):
        """The range view for a 1D mode, the top view otherwise. The view that comes up takes
        over the range of the one it replaces."""
        top_view = (self.top_view_plot.graphics_lay_w, self.top_view_plot.plot_item)
        range_view = (self.range_view_plot.graphics_lay_w, self.range_view_plot.plot)
        (show_w, show_plot), (_, hide_plot) = (range_view, top_view) if is_1d else (top_view, range_view)
        self.view_tile.set_title("Range view" if is_1d else "Top view",
                                 "1D mode, the detections are ranges" if is_1d else "")
        if self.view_stack.currentWidget() is show_w:
            return
        self.copy_top_view_range(hide_plot, show_plot)
        self.view_stack.setCurrentWidget(show_w)

    def invert_top_view(self):
        # both flip, otherwise a mode switch flips the picture
        self.top_view_plot.invert_top_view()
        self.range_view_plot.invert_top_view()
        if self.stats_window is not None:
            self.stats_window.set_flipped(not self.top_view_plot.top_view)

    def update_ppb_plots(self, inx: int):
        ppb_storage = self.storage.ppb_storage
        config = self.radar_configs[self.storage.modes[inx]]
        self._range_vec = config.range_vec
        self.ppb_plot.set_data("power", self._range_vec, ppb_storage.db_ppb[inx])

        # the plot shows the current frame, so its lines follow that frame's config.
        # Compared by identity: != compares all dataclass fields and raises ValueError
        # when it gets to two numpy arrays
        if self.plotted_config is not self.current_config:
            cfg = self.current_config
            self.update_confidence_lines(cfg)
            self.ppb_plot.set_data("noise", cfg.range_vec, cfg.max_abs_noise_plotting)
            # the threshold vector of the parameters can have fewer bins than the mode
            num = min(len(cfg.range_vec), len(cfg.thresh_snr_plotting))
            self.ppb_plot.set_data("threshold", cfg.range_vec[:num], cfg.thresh_snr_plotting[:num])
            # ULPP_Total only uses the trigger range in a 1D mode, and it needs a range axis in m
            self.ppb_plot.set_trigger_range(cfg.TriggerRange1D if cfg.is_1d and not cfg.range_is_bins else None)
            self.range_edit.set_defaults(float(cfg.RangeLimVec[0]), float(cfg.RangeLimVec[1]))
            self.power_edit.set_defaults(float(cfg.PowerLimVec[0]), float(cfg.PowerLimVec[1]),
                                         apply=not self.power_lims_typed)
            self.ppb_plot.set_x_range(*self.range_edit.values())
            self.ppb_plot.set_y_range(*self.power_edit.values())
            self.plotted_config = cfg

        if not len(ppb_storage.acc_db_ppb):
            self.ppb_plot.set_accumulated()
            return
        db_average = ppb_storage.acc_db_mean[inx]
        self.ppb_plot.set_accumulated(self._range_vec, ppb_storage.acc_db_ppb[inx],
                                      db_average, 10 ** (db_average / config.mult))

    def update_mode_bands(self, ts: int):
        """The runs of constant mode inside the presence plot's visible window, clipped to
        the drawn frame so the bands never run ahead of the trace."""
        changes = self.storage.mode_change_timestamps
        if not changes or self.series_presence.first_timestamp is None:
            self.series_presence.set_mode_bands([])
            return
        left, right = self.series_presence.visible_x_range(ts)
        right = min(right, ts)
        # the run holding left starts before it, so step one back
        first = max(bisect.bisect_right(changes, left) - 1, 0)
        last = bisect.bisect_right(changes, right)
        runs = []
        for i in range(first, last):
            from_ts = max(changes[i], left)
            to_ts = min(changes[i + 1] if i + 1 < len(changes) else right, right)
            if to_ts <= from_ts:
                continue
            mode_inx = bisect.bisect_left(self.storage.timestamps, changes[i])
            if mode_inx < len(self.storage.modes):
                runs.append((from_ts, to_ts, self.storage.modes[mode_inx]))
        self.series_presence.set_mode_bands(runs)

    def update_time_series(self, inx: int, ts: int):
        # state / confidence are per frame, not per zone
        if len(self.storage.algo_states):
            self.series_presence.update_data(self.storage.timestamps, self.storage.algo_states, inx, ts, 0)
            self.series_confidence.update_data(self.storage.timestamps, self.storage.confidences, inx, ts, 0)

        if self.bm_middle_plot is self.series_mode:
            if len(self.storage.modes):
                self.series_mode.update_data(self.storage.timestamps, self.storage.modes, inx, ts, 0)
        elif len(self.storage.ulpp_per_num_dets):
            first_det = self.storage.ulpp_per_num_dets[0]
            values = {self.series_range: first_det.ranges, self.series_snr: first_det.sig_noise_ratios,
                      self.series_angle: first_det.angles}[self.bm_middle_plot]
            self.bm_middle_plot.update_data(first_det.valid_timestamps, values, inx, ts, 0)

        self.update_mode_bands(ts)
        self.series_presence.update_limits_tics(ts)
        self.series_confidence.update_limits_tics(ts)
        self.bm_middle_plot.update_limits_tics(ts)

    # ---------------------------------------------------- detection statistics

    def add_to_detection_stats(self, mark):
        # an error in the statistics must not stop the plots
        try:
            self.det_stats.add_from_storage(self.storage, mark, self.simple_output)
        except Exception:
            if not self._stats_failed:
                self._stats_failed = True
                import traceback
                print("Warning: the detection statistics failed on a frame, they may be incomplete:\n"
                      + traceback.format_exc())

    def update_stats_card(self):
        s = self.det_stats
        span = s.last_ts - s.first_ts if s.first_ts is not None else 0
        self.stats_table.set_rows([
            ("Detections", f"{s.detections:,}"),
            ("Time covered", fmt_duration(span)),
            ("Presence", fmt_pct(s.presence_ms, s.covered_ms)),
        ])

    def show_detection_stats(self):
        if self.det_stats is None:
            return
        if self.stats_window is None:
            self.stats_window = DetectionStatsWindow(self, self.det_stats)
        self.stats_window.show_window()

    # --------------------------------------------------------------- settings

    def change_bm_plot(self, name: str):
        # the middle tile shows the marked point of the shown plot only
        self.bm_middle_plot.clear_selection()
        self.bm_middle_plot = self.bm_name_to_plot[name]
        self.middle_stack.setCurrentWidget(self.bm_middle_plot.graphics_lay)
        if self.transport is not None:
            self.redraw()

    def change_power_lims(self, newmin: float, newmax: float):
        self.power_lims_typed = True
        self.ppb_plot.set_y_range(newmin, newmax)

    def change_range_lims(self, newmin: float, newmax: float):
        self.ppb_plot.set_x_range(newmin, newmax)

    def change_topview_history(self, newval: int):
        self.top_view_plot.change_max_history_ms(newval * 1000.0)
        self.redraw()

    def change_timeseries_history(self, newval: int):
        for timeplot in self.bm_time_plots:
            timeplot.history_ms = newval * 1000.0
        self.redraw()

    def reset_view(self):
        if self.top_view_plot is None:
            return
        self.power_edit.reset()
        # after reset, which sends changed: the power limits follow the mode again
        self.power_lims_typed = False
        self.range_edit.reset()
        self.top_view_plot.reset_limits()
        self.copy_top_view_range(self.top_view_plot.plot_item, self.range_view_plot.plot)
        self.topview_hist.setValue(int(self.params.TopView_History_s))
        for bm_plot in self.bm_time_plots:
            bm_plot.reset_ylims()
        self.timeseries_hist.setValue(int(self.params.TimePlotsHistory))
        # draw sets the time range of the time plots. Without it a zoomed out time range stays
        # until the next frame, which never comes while paused
        self.redraw()

    def on_key(self, event) -> bool:
        key = event.key()
        names = {Qt.Key_1: "Range", Qt.Key_2: "Angle", Qt.Key_3: "SNR", Qt.Key_4: "Mode"}
        if key in names and self.middle_seg.buttons[names[key]].isVisible():
            self.middle_seg.set_current(names[key], emit=True)
            return True
        if key == Qt.Key_S and self.det_stats is not None:
            self.show_detection_stats()
            return True
        if key in (Qt.Key_A, Qt.Key_D):
            # the power plot is a LinePlot, PlotterBase moves its marker
            direction = -1 if key == Qt.Key_A else 1
            for plot in self.bm_time_plots:
                if plot.graphics_lay.hasFocus() and plot.all_zones_data.get(0) is not None \
                        and plot.all_zones_data[0].timestamps is not None:
                    plot.move_marker(direction)
                    return True
        return False

    def on_escape(self):
        for plot in self.bm_time_plots:
            plot.clear_selection()
