# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QLabel, QSpinBox

from NoveldaUtils.plotui.base import (PlotterBase, format_vec, lim_vec, pulse_doppler_rows, radar_source_rows, range_bins,
                               range_lims)
from NoveldaUtils.plotui.fan import INTERPOLATED, SECTORS
from NoveldaUtils.plotui.maps import FAN, HEATMAP, SURFACE, Axis, MapGrid
from NoveldaUtils.plotui.widgets import Card, InfoTable, RangeEdit, Segmented, SliceChips, switch_row

from MultiRangeDopplerPlotter.multirangedoppler_data import MultiRDPlotData, MultiRDSetup, MultiRangeDopplerParams

# the maps of a view and the axis its slices are taken along
RANGE_DOPPLER = "range_doppler"
RANGE_ANGLE = "range_angle"
ANGLE_DOPPLER = "angle_doppler"
SLICE_AXIS = {RANGE_DOPPLER: "angle", RANGE_ANGLE: "doppler", ANGLE_DOPPLER: "range"}
MAX_KEY = ("max",)


class MultiRangeDopplerPlotter(PlotterBase):
    """Range-Doppler maps of the beams of the beamforming, cut three ways: range-Doppler maps of
    some beam angles, range-angle maps of some Doppler frequencies (also as a fan) and
    angle-Doppler maps of some ranges. A map of the maximum over the slice axis can be added."""

    title = "Range-Doppler Beamforming"
    settings_name = "RangeDopplerBeamforming"
    params_class = MultiRangeDopplerParams
    uses_opengl = True

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.setup: MultiRDSetup = None
        self.axes: dict[str, Axis] = {}
        self.slices: dict[str, list[int]] = {}
        self.single_angle = False
        self.shown: MultiRDPlotData = None

    # ---------------------------------------------------------------------- ui

    def build_ui(self):
        self.view = self.pref("maps", RANGE_DOPPLER)
        self.mode = self.pref("view", SURFACE)
        self.fan = self.pref("fan", True)
        self.fan_mode = self.pref("fan_mode", INTERPOLATED)
        self.show_max = self.pref("max", False)
        self.wireframe = self.pref("wireframe", False)

        self.maps = MapGrid(self.cmap, (-60.0, 20.0))
        self.maps.view_changed.connect(self._maps_zoomed)
        self.win.plot_lay.addWidget(self.maps, 1)

        maps_card = self.win.add_card(Card("Maps"))
        self.view_seg = Segmented([(RANGE_DOPPLER, "Range-Doppler"), (RANGE_ANGLE, "Range-Angle"),
                                   (ANGLE_DOPPLER, "Angle-Doppler")], self.view)
        self.view_seg.changed.connect(self._maps_changed)
        maps_card.add_widget(self.view_seg)
        self.slice_name = QLabel()
        self.slice_name.setObjectName("InfoName")
        maps_card.add_widget(self.slice_name)
        self.chips = {"angle": SliceChips("°", 1, colored=False), "doppler": SliceChips("Hz", 1),
                      "range": SliceChips("m", 2)}
        for name, chips in self.chips.items():
            chips.changed.connect(lambda inx, n=name: self._slices_changed(n, inx))
            maps_card.add_widget(chips)
        row, self.max_sw = switch_row("Add a map of the maximum", self.show_max)
        self.max_sw.toggled.connect(self._max_changed)
        maps_card.add_widget(row)
        self.cols_spin = QSpinBox()
        self.cols_spin.setRange(1, 8)
        self.cols_spin.setKeyboardTracking(False)
        self.cols_spin.valueChanged.connect(lambda _v: self._relayout())
        maps_card.add_row("Columns", self.cols_spin)
        maps_card.add_buttons(("Save layout…", self.save_layout), ("Load layout…", self.load_layout),
                              tooltip="The slices, limits and columns as MultiRDPlottingParameters in a JSON file")

        card = self.win.add_card(Card("Display"))
        self.mode_seg = Segmented([(HEATMAP, "Heatmap"), (SURFACE, "3D surface")], self.mode)
        self.mode_seg.changed.connect(self._mode_changed)
        card.add_row("View", self.mode_seg)
        row, self.fan_sw = switch_row("Range-angle as a fan", self.fan, "Draw the range-angle maps seen from above")
        self.fan_sw.toggled.connect(self._fan_changed)
        self.fan_row = card.add_widget(row)
        self.fan_seg = Segmented([(INTERPOLATED, "Interpolated"), (SECTORS, "Beam sectors")], self.fan_mode)
        self.fan_seg.changed.connect(self._fan_mode_changed)
        card.add_row("Fan", self.fan_seg, "Interpolate between the beams, or one sector per beam")
        self.fan_seg_label = card.last_label
        self.edits = {"range": RangeEdit("m", 2, 0.1), "doppler": RangeEdit("Hz", 1, 1.0),
                      "angle": RangeEdit("°", 1, 5.0)}
        for name, text in (("range", "Range"), ("doppler", "Doppler"), ("angle", "Angle")):
            self.edits[name].changed.connect(lambda lo, hi: self._limits_changed())
            card.add_row(text, self.edits[name])
        self.power_edit = RangeEdit("dB", 1, 5.0)
        self.power_edit.changed.connect(self.maps.set_levels)
        card.add_row("Power", self.power_edit)
        self.maps.colorbar.levels_changed.connect(lambda lo, hi: self.power_edit.set_values(lo, hi))
        card.add_row("Colors", self.colormap_box(self.maps.set_colormap))
        row, self.wire_sw = switch_row("Wireframe", self.wireframe, "A grid on the 3D surfaces")
        self.wire_sw.toggled.connect(self._wire_changed)
        self.wire_row = card.add_widget(row)
        card.add_buttons(("Reset view", self.reset_view))

        info = self.win.add_card(Card("Beamforming"))
        self.info_table = InfoTable()
        info.add_widget(self.info_table)
        radar = self.win.add_card(Card("Radar"))
        self.radar_table = InfoTable()
        radar.add_widget(self.radar_table)
        self._update_widgets()

    def help_plot_section(self):
        return [("Wheel", "Zoom, all heatmaps together"), ("Drag", "Move the heatmaps"),
                ("1  2  3", "Range-Doppler, range-angle, angle-Doppler maps"),
                ("X  Y  Z", "3D: look along an axis"), ("Right click", "3D: mark a point")]

    # ------------------------------------------------------------------ params

    def on_params(self, params: MultiRangeDopplerParams):
        self.angles = np.asarray(params.azBeamAngles, dtype=float).ravel()
        self.cols_spin.blockSignals(True)
        self.cols_spin.setValue(int(params.GridColsPerRow) if params.GridColsPerRow >= 1 else 2)
        self.cols_spin.blockSignals(False)
        self.power_edit.set_defaults(*lim_vec(params.PowerLimVec, (-60.0, 20.0)))
        self.maps.set_levels(*self.power_edit.values())
        self.info_table.set_rows([("azBeamAngles", format_vec(self.angles)), *pulse_doppler_rows(params)])
        self.radar_table.set_rows(radar_source_rows(params, with_tx_sequence=False))

    def waiting_hint(self) -> str:
        p = self.params
        if p.FPS > 0 and p.NumFramesInPD > 0:
            return f"The first maps come about {p.NumFramesInPD / p.FPS:.1f} s after the radar starts"
        return ""

    def frame_bytes(self, frame: MultiRDPlotData) -> int:
        return frame.rd_data.nbytes

    def frames_per_second(self) -> float:
        return self.params.FPS / max(self.params.FramesBetweenPD, 1)

    def max_buffered_frames(self) -> int:
        value = int(self.params.MaxBufferedFrames)
        return 1_000_000 if value < 0 else max(value, 1000)

    # ------------------------------------------------------------------- axes

    def _init_axes(self, frame: MultiRDPlotData):
        s = self.setup = frame.multi_rd_setup
        p = self.params
        num_angles, num_range, num_doppler = frame.rd_data.shape
        res = s.fps / s.fft_size if s.fft_size else 1.0
        angles = self.angles if self.angles.size == num_angles else np.arange(num_angles, dtype=float)
        self.axes = {"range": Axis("Range", "m", range_bins(num_range, s.range_offset, s.bin_length), "{:.3f}"),
                     "doppler": Axis("Doppler", "Hz", (np.arange(num_doppler) - num_doppler / 2) * res),
                     "angle": Axis("Angle", "°", angles, "{:.1f}")}
        self.single_angle = num_angles == 1
        if self.single_angle:
            self.view = RANGE_DOPPLER
            self.view_seg.set_current(RANGE_DOPPLER)
            self.view_seg.setEnabled(False)
            self.view_seg.setToolTip("The data has one beam angle only")

        self.edits["range"].set_defaults(*range_lims(p.RangeLimVec, self.axes["range"].values, p.default_start_range))
        self.edits["doppler"].set_defaults(*lim_vec(p.DopplerLimVec, self.axes["doppler"].lims()))
        self.edits["angle"].set_defaults(*lim_vec(p.AngleLimVec, self.axes["angle"].lims()))

        def nearest(axis: str, values) -> list[int]:
            return sorted({self.axes[axis].index(v) for v in np.ravel(values)}) or [0]

        self.slices = {"angle": nearest("angle", p.AngleSlicesToPlot),
                       "doppler": nearest("doppler", p.DopplerSlicesToPlot),
                       "range": nearest("range", p.RangeSlicesToPlot)}
        for name, chips in self.chips.items():
            chips.set_axis(self.axes[name].values, self.slices[name])
        self._update_widgets()
        self._relayout()

    def _tile_items(self) -> list[tuple]:
        axis = SLICE_AXIS[self.view]
        a = self.axes[axis]
        items = [((i,), f"{a.name} {a.fmt.format(a.values[i])} {a.unit}".replace(" °", "°"))
                 for i in self.slices[axis]]
        if self.show_max:
            what = {"angle": "all beams", "doppler": "Doppler, without 0 Hz", "range": "range"}[axis]
            items.append((MAX_KEY, f"Maximum over {what}"))
        return items

    def _map_axes(self) -> tuple[Axis, Axis]:
        """x and y axis of the maps of the view."""
        if self.view == RANGE_DOPPLER:
            return self.axes["doppler"], self.axes["range"]
        if self.view == RANGE_ANGLE:
            return self.axes["angle"], self.axes["range"]
        return self.axes["doppler"], self.axes["angle"]

    def _fan_shown(self) -> bool:
        return self.view == RANGE_ANGLE and self.fan and self.mode == HEATMAP and not self.single_angle

    def _relayout(self):
        if not self.axes:
            return
        x, y = self._map_axes()
        mode = FAN if self._fan_shown() else self.mode
        fan = None
        if mode == FAN:
            r = self.axes["range"].values
            fan = dict(angles_deg=self.axes["angle"].values, num_range_bins=r.size, range_offset=float(r[0]),
                       bin_length=float(r[1] - r[0]) if r.size > 1 else 1.0)
        self.maps.configure(self._tile_items(), x, y, self.cols_spin.value(), mode, fan)
        for tile in self.maps.fan_tiles():
            tile.set_mode(self.fan_mode)
        self.maps.set_wireframe(self.wireframe)
        self.maps.set_levels(*self.power_edit.values())
        self.maps.set_colormap(self.cmap)
        self._limits_changed()
        self.redraw()

    # ----------------------------------------------------------------- drawing

    def draw(self, inx: int, ts: int):
        frame: MultiRDPlotData = self.frames[inx]
        if self.setup is None:
            self._init_axes(frame)
        if self.shown is frame and not self._dirty:
            return
        self._dirty = False
        self.shown = frame
        rd = frame.rd_data
        fan = self._fan_shown()
        for key, _title in self._tile_items():
            self.maps.set_data(key, self._map(rd, key, fan))

    def _map(self, rd: np.ndarray, key: tuple, fan: bool) -> np.ndarray:
        """The map of one tile, a row per y value. A fan wants (angles, range bins)."""
        if self.view == RANGE_DOPPLER:
            return rd.max(axis=0) if key == MAX_KEY else rd[key[0]]
        if self.view == RANGE_ANGLE:
            if key == MAX_KEY:
                d = self.axes["doppler"].values
                res = abs(d[1] - d[0]) if d.size > 1 else 0.0
                moving = np.abs(d) > res * 1.5
                ra = rd[:, :, moving].max(axis=2) if moving.any() else rd.max(axis=2)
            else:
                ra = rd[:, :, key[0]]
            return ra if fan else np.ascontiguousarray(ra.T)
        return rd.max(axis=1) if key == MAX_KEY else rd[:, key[0], :]

    # --------------------------------------------------------------- settings

    def _update_widgets(self):
        axis = SLICE_AXIS[self.view]
        self.slice_name.setText({"angle": "One map per beam angle", "doppler": "One map per Doppler frequency",
                                 "range": "One map per range"}[axis])
        for name, chips in self.chips.items():
            chips.setVisible(name == axis)
        ra = self.view == RANGE_ANGLE
        self.fan_row.setEnabled(ra and self.mode == HEATMAP)
        self.fan_seg.setEnabled(self._fan_shown())
        self.wire_row.setEnabled(self.mode == SURFACE)
        self.edits["angle"].setEnabled(not self.single_angle)

    def _maps_changed(self, view: str):
        self.view = view
        self.set_pref("maps", view)
        self._update_widgets()
        self._clamp_limits()
        self._relayout()

    def _mode_changed(self, mode: str):
        self.mode = mode
        self.set_pref("view", mode)
        self._update_widgets()
        self._clamp_limits()
        self._relayout()

    def _clamp_limits(self):
        """A heatmap zoomed out past the data would leave limits the surfaces can't show."""
        for name, axis in self.axes.items():
            if name in self.edits:
                self.edits[name].set_values(*axis.clamp(self.edits[name].values()))

    def _fan_changed(self, on: bool):
        self.fan = on
        self.set_pref("fan", on)
        self._update_widgets()
        self._relayout()

    def _fan_mode_changed(self, mode: str):
        self.fan_mode = mode
        self.set_pref("fan_mode", mode)
        for tile in self.maps.fan_tiles():
            tile.set_mode(mode)

    def _slices_changed(self, axis: str, indices: list[int]):
        self.slices[axis] = indices
        self._relayout()

    def _max_changed(self, on: bool):
        self.show_max = on
        self.set_pref("max", on)
        self._relayout()

    def _limits_changed(self):
        if not self.axes or self._fan_shown():
            return
        names = {RANGE_DOPPLER: ("doppler", "range"), RANGE_ANGLE: ("angle", "range"),
                 ANGLE_DOPPLER: ("doppler", "angle")}[self.view]
        self.maps.set_view(self.edits[names[0]].values(), self.edits[names[1]].values())

    def _maps_zoomed(self, x_range, y_range):
        names = {RANGE_DOPPLER: ("doppler", "range"), RANGE_ANGLE: ("angle", "range"),
                 ANGLE_DOPPLER: ("doppler", "angle")}[self.view]
        self.edits[names[0]].set_values(*x_range)
        self.edits[names[1]].set_values(*y_range)

    def _wire_changed(self, on: bool):
        self.wireframe = on
        self.set_pref("wireframe", on)
        self.maps.set_wireframe(on)

    def reset_view(self):
        if not self.axes:
            return
        for edit in self.edits.values():
            edit.reset(emit=False)
        self.power_edit.reset()
        self._limits_changed()
        for tile in self.maps.fan_tiles():
            tile.reset_view()
        self.maps.reset_camera()

    def on_key(self, event) -> bool:
        key = event.key()
        views = {Qt.Key_1: RANGE_DOPPLER, Qt.Key_2: RANGE_ANGLE, Qt.Key_3: ANGLE_DOPPLER}
        if key in views and self.view_seg.isEnabled():
            self.view_seg.set_current(views[key], emit=True)
            return True
        return self.maps.camera_key(key)

    # ----------------------------------------------------------------- layout

    def save_layout(self):
        if not self.axes:
            return
        name, _ = QFileDialog.getSaveFileName(self.win, "Save the map layout", "", "JSON files (*.json)")
        if not name:
            return
        path = Path(name)

        def vec(values) -> str:
            return "{" + ", ".join(f"{v:.3f}" for v in values) + "}"

        params = {
            "MaxBufferedFrames": str(self.params.MaxBufferedFrames),
            "PowerLimVec": vec(self.power_edit.values()),
            "RangeLimVec": vec(self.edits["range"].values()),
            "DopplerLimVec": vec(self.edits["doppler"].values()),
            "AngleLimVec": vec(self.edits["angle"].values()),
            "RangeSlicesToPlot": vec(self.axes["range"].values[self.slices["range"]]),
            "DopplerSlicesToPlot": vec(self.axes["doppler"].values[self.slices["doppler"]]),
            "AngleSlicesToPlot": vec(self.axes["angle"].values[self.slices["angle"]]),
            "GridColsPerRow": str(self.cols_spin.value()),
        }
        # the rest of an existing file stays, so the layout can go into a preset
        content = {}
        if path.is_file():
            try:
                content = json.loads(path.read_text(encoding="utf-8-sig"))
            except ValueError:
                content = {}
        content["MultiRDPlottingParameters"] = params
        try:
            path.write_text(json.dumps(content, indent=4, ensure_ascii=False), encoding="utf-8")
            self.win.toast.show_text(f"Layout saved to {path}")
        except OSError as e:
            self.win.toast.show_text(f"Saving the layout failed: {e}")

    def load_layout(self):
        if not self.axes:
            return
        name, _ = QFileDialog.getOpenFileName(self.win, "Load a map layout", "", "JSON files (*.json)")
        if not name:
            return
        try:
            params = json.loads(Path(name).read_text(encoding="utf-8-sig"))["MultiRDPlottingParameters"]
        except (OSError, ValueError, KeyError) as e:
            self.win.toast.show_text(f"No layout loaded: {e}")
            return

        def numbers(text) -> list[float]:
            return [float(v) for v in str(text).strip("{} ").split(",") if v.strip()]

        try:
            for key, edit in (("PowerLimVec", self.power_edit), ("RangeLimVec", self.edits["range"]),
                              ("DopplerLimVec", self.edits["doppler"]), ("AngleLimVec", self.edits["angle"])):
                vals = numbers(params.get(key, ""))
                if len(vals) == 2 and vals[0] < vals[1]:
                    edit.set_values(*vals)
            for key, axis in (("RangeSlicesToPlot", "range"), ("DopplerSlicesToPlot", "doppler"),
                              ("AngleSlicesToPlot", "angle")):
                vals = numbers(params.get(key, ""))
                if vals:
                    self.slices[axis] = sorted({self.axes[axis].index(v) for v in vals})
                    self.chips[axis].set_indices(self.slices[axis], emit=False)
            if "GridColsPerRow" in params:
                self.cols_spin.blockSignals(True)
                self.cols_spin.setValue(int(params["GridColsPerRow"]))
                self.cols_spin.blockSignals(False)
        except ValueError:
            self.win.toast.show_text("No layout loaded: the values must be numbers separated by commas")
            return
        self.maps.set_levels(*self.power_edit.values())
        self._relayout()
        self.win.toast.show_text(f"Layout loaded from {name}")
