# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QHeaderView, QLabel, QTableWidget, QTableWidgetItem

from NoveldaUtils.plotui import theme as th
from NoveldaUtils.plotui.base import PlotterBase, format_vec, lim_vec, radar_source_rows
from NoveldaUtils.plotui.fan import INTERPOLATED, SECTORS
from NoveldaUtils.plotui.maps import FAN, Axis, MapGrid
from NoveldaUtils.plotui.plots import LinePlot, TileGrid
from NoveldaUtils.plotui.widgets import Card, InfoTable, RangeEdit, Segmented, SliceChips, switch_row

from RadarDirectBeamPlot.radardirectbeam_data import RadarDirectBeamData, RadarDirectBeamParams

THRESHOLD_KEY = "threshold"
# drawn power of the fan where it is below the threshold, the lowest color
BELOW_THRESHOLD_DB = -200.0


class RadarDirectBeamPlotter(PlotterBase):
    """The beams of the beamforming as a fan seen from above, a range profile per chosen beam
    with the detection threshold, and an angle profile per chosen range. A click on the fan
    chooses the beam and the range of the profiles."""

    title = "RadarDirect Beamforming"
    settings_name = "RadarDirectBeamforming"
    params_class = RadarDirectBeamParams

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.angles = np.zeros(0)
        self.range_vec: np.ndarray = None
        self.angle_slices: list[int] = []
        self.range_slices: list[int] = []
        self.threshold: np.ndarray = None
        self.shown: RadarDirectBeamData = None
        self._masked: np.ndarray = None

    # ---------------------------------------------------------------------- ui

    def build_ui(self):
        self.fan_mode = self.pref("fan_mode", INTERPOLATED)
        self.flipped = self.pref("flipped", False)
        self.show_beams = self.pref("beams", True)
        self.apply_threshold = self.pref("threshold_on_fan", True)

        self.fan_grid = MapGrid(self.cmap, (-60.0, 20.0))
        self.profiles = TileGrid()
        self.range_plot = LinePlot("Range profile", "Range", "m", "Power", "dB", x_fmt="{:.3f}", index_name="bin")
        self.angle_plot = LinePlot("Angle profile", "Angle", "°", "Power", "dB", x_fmt="{:.1f}")
        self.profiles.set_tiles([self.range_plot, self.angle_plot], 2)
        self.win.plot_lay.addWidget(self.fan_grid, 3)
        self.win.plot_lay.addWidget(self.profiles, 2)

        slices = self.win.add_card(Card("Profiles"))
        self.angle_chips = SliceChips("°", 1, max_slices=8, colored=True)
        self.angle_chips.changed.connect(self._angle_slices_changed)
        slices.add_row("Beams", self.angle_chips, "A line per beam in the range profile")
        self.range_chips = SliceChips("m", 2, max_slices=8, colored=True)
        self.range_chips.changed.connect(self._range_slices_changed)
        slices.add_row("Ranges", self.range_chips, "A line per range in the angle profile")
        hint = QLabel("Click the fan to choose the beam and the range, Shift+click adds them")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        slices.add_widget(hint)

        card = self.win.add_card(Card("Display"))
        self.fan_seg = Segmented([(INTERPOLATED, "Interpolated"), (SECTORS, "Beam sectors")], self.fan_mode)
        self.fan_seg.changed.connect(self._fan_mode_changed)
        card.add_row("Fan", self.fan_seg, "Interpolate between the beams, or one sector per beam")
        row, self.beams_sw = switch_row("Show the beam directions", self.show_beams)
        self.beams_sw.toggled.connect(self._beams_changed)
        card.add_widget(row)
        row, self.flip_sw = switch_row("Seen from the radar", self.flipped,
                                       "Turns the fan upside down, left and right swap")
        self.flip_sw.toggled.connect(self._flip_changed)
        card.add_widget(row)
        card.add_row("Colors", self.colormap_box(self.fan_grid.set_colormap))
        self.levels_edit = RangeEdit("dB", 1, 5.0)
        self.levels_edit.changed.connect(self.fan_grid.set_levels)
        self.fan_grid.colorbar.levels_changed.connect(lambda lo, hi: self.levels_edit.set_values(lo, hi))
        card.add_row("Fan colors", self.levels_edit, "The power range of the colors, also by dragging the color bar")
        self.range_edit = RangeEdit("m", 2, 0.5)
        self.range_edit.changed.connect(self.range_plot.set_x_range)
        card.add_row("Range", self.range_edit)
        self.angle_edit = RangeEdit("°", 1, 5.0)
        self.angle_edit.changed.connect(self.angle_plot.set_x_range)
        card.add_row("Angle", self.angle_edit)
        self.power_edit = RangeEdit("dB", 1, 5.0)
        self.power_edit.changed.connect(self._power_changed)
        card.add_row("Power", self.power_edit)
        card.add_buttons(("Reset view", self.reset_view))

        thr = self.win.add_card(Card("Threshold"))
        row, self.thr_sw = switch_row("Hide the fan below it", self.apply_threshold,
                                      "Draws the parts of the fan below the threshold in the lowest color")
        self.thr_sw.toggled.connect(self._threshold_switch)
        thr.add_widget(row)
        self.thr_table = QTableWidget(0, 2)
        self.thr_table.setHorizontalHeaderLabels(["Range (m)", "Power (dB)"])
        self.thr_table.verticalHeader().setVisible(False)
        self.thr_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.thr_table.setMinimumHeight(120)
        self.thr_table.itemChanged.connect(self._threshold_edited)
        thr.add_widget(self.thr_table)
        thr.add_buttons(("Add point", self._add_threshold_row), ("Remove point", self._remove_threshold_row))

        info = self.win.add_card(Card("Beamforming"))
        self.info_table = InfoTable()
        info.add_widget(self.info_table)
        radar = self.win.add_card(Card("Radar"))
        self.radar_table = InfoTable()
        radar.add_widget(self.radar_table)

    def help_plot_section(self):
        return [("Click fan", "Profiles of this beam and range"), ("Shift+click", "Add the beam and range"),
                ("Wheel", "Zoom"), ("Drag", "Move"), ("Click profile", "Pin a marker"),
                ("A  D", "Move the pinned marker")]

    # ------------------------------------------------------------------ params

    def on_params(self, params: RadarDirectBeamParams):
        self.angles = np.asarray(params.azBeamAngles, dtype=float).ravel()
        self.levels_edit.set_defaults(*lim_vec(params.ColorMapRange, (-60.0, 20.0)))
        self.fan_grid.set_levels(*self.levels_edit.values())
        self.power_edit.set_defaults(*lim_vec(params.PowerLimVec, (-80.0, 30.0)))
        self._set_threshold_rows(np.ravel(params.ThresholdAtRanges), np.ravel(params.ThresholdValues))
        coeff = params.DCEstimationSmoothCoeff
        self.info_table.set_rows([("azBeamAngles", format_vec(self.angles)),
                                  ("BeamSectorWidthDeg", f"{params.BeamSectorWidthDeg:g}"),
                                  ("DCEstimationSmoothCoeff", None if coeff is None else f"{coeff:g}")])
        self.radar_table.set_rows(radar_source_rows(params))
        single = self.angles.size <= 1
        self.angle_plot.setVisible(not single)
        self.angle_edit.setEnabled(not single)
        self.range_chips.setEnabled(not single)

    def waiting_hint(self) -> str:
        return "The beams come with every radar frame"

    def frame_bytes(self, frame: RadarDirectBeamData) -> int:
        return frame.power_beam_data.nbytes

    # ----------------------------------------------------------------- drawing

    def _init_axes(self, frame: RadarDirectBeamData):
        p = self.params
        num_angles, num_bins = frame.power_beam_data.shape
        if self.angles.size != num_angles:
            self.angles = np.arange(num_angles, dtype=float)
        offset = p.RangeOffset if p.RangeOffset is not None else 0.0
        length = p.BinLength if p.BinLength is not None else 1.0
        # range of bin i is RangeOffset + i*BinLength
        self.range_vec = np.arange(num_bins) * length + offset
        fan = dict(angles_deg=self.angles, num_range_bins=num_bins, range_offset=offset, bin_length=length,
                   sector_width_deg=p.BeamSectorWidthDeg)
        dummy = Axis("Angle", "°", self.angles)
        self.fan_grid.configure([(("fan",), "Beams seen from above")], dummy,
                                Axis("Range", "m", self.range_vec), 1, FAN, fan)
        self.fan_tile = self.fan_grid.tiles[("fan",)]
        self.fan_tile.set_mode(self.fan_mode)
        self.fan_tile.set_flipped(self.flipped)
        self.fan_tile.show_beams(self.show_beams)
        self.fan_tile.clicked.connect(self._fan_clicked)
        self.fan_grid.set_levels(*self.levels_edit.values())
        self.fan_grid.set_colormap(self.cmap)

        self.range_edit.set_defaults(*lim_vec(p.RangeLimVec, (max(0.0, float(self.range_vec[0])),
                                                              float(self.range_vec[-1]))))
        self.angle_edit.set_defaults(*lim_vec(p.AngleLimVec, (float(self.angles.min()) - 5,
                                                              float(self.angles.max()) + 5)))
        self.range_plot.set_x_range(*self.range_edit.values())
        self.angle_plot.set_x_range(*self.angle_edit.values())
        self._power_changed(*self.power_edit.values())

        self.angle_chips.set_axis(self.angles, [int(np.abs(self.angles - a).argmin()) for a in np.ravel(p.AngleSlicesToPlot)])
        self.range_chips.set_axis(self.range_vec, [int(np.abs(self.range_vec - r).argmin())
                                                   for r in np.ravel(p.RangeSlicesToPlot)])
        self.angle_slices = list(self.angle_chips.indices)
        self.range_slices = list(self.range_chips.indices)
        self.range_plot.add_series(THRESHOLD_KEY, "Threshold", th.THRESHOLD, width=1.5, style=Qt.DashLine, z=5)
        self._update_slice_series()
        self._threshold_edited()

    def draw(self, inx: int, ts: int):
        frame: RadarDirectBeamData = self.frames[inx]
        if self.range_vec is None:
            self._init_axes(frame)
        if self.shown is frame and not self._dirty:
            return
        self._dirty = False
        self.shown = frame
        data = frame.power_beam_data

        # below the threshold the fan has the lowest color
        if self.apply_threshold and self.threshold is not None:
            if self._masked is None or self._masked.shape != data.shape:
                self._masked = np.empty_like(data)
            np.copyto(self._masked, data)
            self._masked[data < self.threshold[:data.shape[1]]] = BELOW_THRESHOLD_DB
            self.fan_tile.set_data(self._masked)
        else:
            self.fan_tile.set_data(data)

        for k, ai in enumerate(self.angle_slices):
            self.range_plot.set_data(("angle", ai), self.range_vec[:data.shape[1]], data[ai])
        if self.angles.size > 1:
            for k, ri in enumerate(self.range_slices):
                self.angle_plot.set_data(("range", ri), self.angles, data[:, ri])
        self.range_plot.refresh_readout()
        self.angle_plot.refresh_readout()

    def _update_slice_series(self):
        """Lines and fan markers of the chosen beams and ranges, in the colors of their chips."""
        for plot, prefix, wanted in ((self.range_plot, "angle", self.angle_slices),
                                     (self.angle_plot, "range", self.range_slices)):
            for key in [k for k in plot.order if isinstance(k, tuple) and k[0] == prefix]:
                plot.remove_series(key)
            for k, inx in enumerate(wanted):
                name = f"Beam {self.angles[inx]:g}°" if prefix == "angle" else f"Range {self.range_vec[inx]:.2f} m"
                plot.add_series((prefix, inx), name, th.SERIES[k % len(th.SERIES)], width=2)
        self.fan_tile.set_markers([(self.angles[i], th.SERIES[k % len(th.SERIES)]) for k, i in enumerate(self.angle_slices)],
                                  [(self.range_vec[i], th.SERIES[k % len(th.SERIES)]) for k, i in enumerate(self.range_slices)]
                                  if self.angles.size > 1 else [])
        self.redraw()

    # --------------------------------------------------------------- settings

    def _fan_clicked(self, rng: float, angle: float):
        ai = self.angle_chips.nearest_index(angle)
        ri = self.range_chips.nearest_index(rng)
        if QApplication.keyboardModifiers() & Qt.ShiftModifier:
            self.angle_chips.set_indices(self.angle_slices + [ai], emit=False)
            self.range_chips.set_indices(self.range_slices + [ri], emit=False)
        else:
            self.angle_chips.set_indices([ai], emit=False)
            self.range_chips.set_indices([ri], emit=False)
        self.angle_slices = list(self.angle_chips.indices)
        self.range_slices = list(self.range_chips.indices)
        self._update_slice_series()

    def _angle_slices_changed(self, indices: list[int]):
        self.angle_slices = indices
        self._update_slice_series()

    def _range_slices_changed(self, indices: list[int]):
        self.range_slices = indices
        self._update_slice_series()

    def _fan_mode_changed(self, mode: str):
        self.fan_mode = mode
        self.set_pref("fan_mode", mode)
        if self.range_vec is not None:
            self.fan_tile.set_mode(mode)

    def _beams_changed(self, on: bool):
        self.show_beams = on
        self.set_pref("beams", on)
        if self.range_vec is not None:
            self.fan_tile.show_beams(on)

    def _flip_changed(self, on: bool):
        self.flipped = on
        self.set_pref("flipped", on)
        if self.range_vec is not None:
            self.fan_tile.set_flipped(on)

    def _power_changed(self, lo: float, hi: float):
        self.range_plot.set_y_range(lo, hi)
        self.angle_plot.set_y_range(lo, hi)

    def _threshold_switch(self, on: bool):
        self.apply_threshold = on
        self.set_pref("threshold_on_fan", on)
        self.redraw()

    # -------------------------------------------------------------- threshold

    def _set_threshold_rows(self, ranges, values):
        self.thr_table.blockSignals(True)
        self.thr_table.setRowCount(0)
        for r, v in zip(ranges, values):
            row = self.thr_table.rowCount()
            self.thr_table.insertRow(row)
            self.thr_table.setItem(row, 0, QTableWidgetItem(f"{float(r):g}"))
            self.thr_table.setItem(row, 1, QTableWidgetItem(f"{float(v):g}"))
        self.thr_table.blockSignals(False)

    def _threshold_points(self):
        points = []
        for row in range(self.thr_table.rowCount()):
            try:
                points.append((float(self.thr_table.item(row, 0).text()), float(self.thr_table.item(row, 1).text())))
            except (AttributeError, ValueError):
                return None
        return sorted(points)

    def _threshold_edited(self, _item=None):
        if self.range_vec is None:
            return
        points = self._threshold_points()
        if points is None:
            self.win.toast.show_text("The threshold needs a number in every cell")
            return
        if points:
            ranges, values = zip(*points)
            self.threshold = np.interp(self.range_vec, ranges, values).astype(np.float32)
            self.range_plot.set_data(THRESHOLD_KEY, self.range_vec, self.threshold)
        else:
            self.threshold = None
            self.range_plot.set_data(THRESHOLD_KEY, [], [])
        self.redraw()

    def _add_threshold_row(self):
        points = self._threshold_points() or []
        r = (points[-1][0] + 1.0) if points else 1.0
        v = points[-1][1] if points else 0.0
        self._set_threshold_rows([p[0] for p in points] + [r], [p[1] for p in points] + [v])
        self._threshold_edited()

    def _remove_threshold_row(self):
        row = self.thr_table.currentRow()
        if row < 0:
            row = self.thr_table.rowCount() - 1
        if row >= 0:
            self.thr_table.removeRow(row)
            self._threshold_edited()

    # -------------------------------------------------------------------- view

    def reset_view(self):
        if self.range_vec is None:
            return
        for edit in (self.levels_edit, self.range_edit, self.angle_edit, self.power_edit):
            edit.reset()
        self.fan_tile.reset_view()
