# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

from NoveldaUtils.plotui import theme as th
from NoveldaUtils.plotui.base import (ALL_TX_OFF, PlotterBase, lim_vec, pulse_doppler_rows, radar_source_rows, range_bins,
                               range_lims)
from NoveldaUtils.plotui.maps import HEATMAP, SURFACE, Axis, MapGrid
from NoveldaUtils.plotui.plots import LinePlot, TileGrid
from NoveldaUtils.plotui.widgets import Card, InfoTable, RangeEdit, Segmented, switch_row

from RangeDopplerPlotter.rangedoppler_data import RDRawPlotData, RDRawSetup, RangeDopplerParams


class RangeDopplerPlotter(PlotterBase):
    """Range-Doppler maps of the raw channels, one per (TX, RX), as heatmaps or 3D surfaces.
    Below them a range cut and a Doppler cut through one cell of all maps: the strongest
    moving target, or a cell picked with a click."""

    title = "Range-Doppler Raw"
    settings_name = "RangeDopplerRaw"
    params_class = RangeDopplerParams
    uses_opengl = True

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.setup: RDRawSetup = None
        self.range_axis: Axis = None
        self.doppler_axis: Axis = None
        self.keys: list[tuple[int, int]] = []
        self.shown: RDRawPlotData = None
        # (range m, Doppler Hz) of the cuts
        self.cut: tuple[float, float] = None

    # ---------------------------------------------------------------------- ui

    def build_ui(self):
        self.mode = self.pref("view", SURFACE)
        self.show_cuts = self.pref("cuts", True)
        self.follow = self.pref("follow", True)
        self.wireframe = self.pref("wireframe", False)

        self.maps = MapGrid(self.cmap, (-70.0, 10.0))
        self.maps.cell_clicked.connect(self._cell_clicked)
        self.maps.view_changed.connect(self._maps_zoomed)
        self.cut_grid = TileGrid()
        self.range_cut = LinePlot("Range cut", "Range", "m", "Power", "dB", x_fmt="{:.3f}", index_name="bin")
        self.doppler_cut = LinePlot("Doppler cut", "Doppler", "Hz", "Power", "dB", x_fmt="{:.2f}")
        self.cut_grid.set_tiles([self.range_cut, self.doppler_cut], 2)
        self.cut_grid.setVisible(self.show_cuts)
        self.win.plot_lay.addWidget(self.maps, 3)
        self.win.plot_lay.addWidget(self.cut_grid, 1)

        card = self.win.add_card(Card("Display"))
        self.view_seg = Segmented([(HEATMAP, "Heatmap"), (SURFACE, "3D surface")], self.mode)
        self.view_seg.changed.connect(self._view_changed)
        card.add_row("View", self.view_seg)
        self.range_edit = RangeEdit("m", 2, 0.1)
        self.range_edit.changed.connect(lambda lo, hi: self._limits_changed())
        card.add_row("Range", self.range_edit)
        self.doppler_edit = RangeEdit("Hz", 1, 1.0)
        self.doppler_edit.changed.connect(lambda lo, hi: self._limits_changed())
        card.add_row("Doppler", self.doppler_edit)
        self.power_edit = RangeEdit("dB", 1, 5.0)
        self.power_edit.changed.connect(self._power_changed)
        card.add_row("Power", self.power_edit)
        self.maps.colorbar.levels_changed.connect(self._colorbar_dragged)
        card.add_row("Colors", self.colormap_box(self.maps.set_colormap), "The colors of the heatmaps and the 3D surfaces")
        row, self.wire_sw = switch_row("Wireframe", self.wireframe, "A grid on the 3D surfaces")
        self.wire_sw.toggled.connect(self._wire_changed)
        self.wire_row = card.add_widget(row)
        card.add_buttons(("Reset view", self.reset_view))

        cuts = self.win.add_card(Card("Cuts"))
        row, self.cuts_sw = switch_row("Show range and Doppler cuts", self.show_cuts)
        self.cuts_sw.toggled.connect(self._cuts_changed)
        cuts.add_widget(row)
        row, self.follow_sw = switch_row("Follow the strongest target", self.follow,
                                         "The cuts go through the strongest cell that is not at 0 Hz, "
                                         "in the shown range and Doppler limits")
        self.follow_sw.toggled.connect(self._follow_changed)
        cuts.add_widget(row)
        self.cut_label = QLabel("-")
        cuts.add_row("Cut at", self.cut_label)
        hint = QLabel("Click a heatmap cell to pin the cuts there, W A S D move them")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        cuts.add_widget(hint)

        rd = self.win.add_card(Card("Range-Doppler"))
        self.rd_table = InfoTable()
        rd.add_widget(self.rd_table)
        radar = self.win.add_card(Card("Radar"))
        self.radar_table = InfoTable()
        radar.add_widget(self.radar_table)
        self._mode_widgets()

    def help_plot_section(self):
        return [("Wheel", "Zoom, all heatmaps together"), ("Drag", "Move the heatmaps"),
                ("Click", "Pin the cuts on a cell"), ("W A S D", "Move the pinned cuts"),
                ("X  Y  Z", "3D: look along an axis"), ("Right click", "3D: mark a point")]

    # ------------------------------------------------------------------ params

    def on_params(self, params: RangeDopplerParams):
        self.win.setWindowTitle(f"{params.ModuleType} Range-Doppler Raw")
        self.set_subtitle(params.ModuleType)
        self.power_edit.set_defaults(*lim_vec(params.ZLimVec, (-70.0, 10.0)))
        self.maps.set_levels(*self.power_edit.values())
        self.radar_table.set_rows(radar_source_rows(params, with_tx_sequence=False))
        fps = params.FPS
        rows = pulse_doppler_rows(params)
        if params.FFTSize:
            rows.append(("Doppler span", f"±{fps / 2:g} Hz"))
        if params.FramesBetweenPD > 0 and fps > 0:
            rows.append(("Map rate", f"{fps / params.FramesBetweenPD:.3g} per s"))
        self.rd_table.set_rows(rows)

    def waiting_hint(self) -> str:
        p = self.params
        if p.FPS > 0 and p.NumFramesInPD > 0:
            return f"The first map comes about {p.NumFramesInPD / p.FPS:.1f} s after the radar starts"
        return ""

    def frame_bytes(self, frame: RDRawPlotData) -> int:
        return sum(arr.nbytes for arr in frame.rd_dict_data.values() if arr is not None)

    def frames_per_second(self) -> float:
        return self.params.FPS / max(self.params.FramesBetweenPD, 1)

    def max_buffered_frames(self) -> int:
        value = int(self.params.MaxBufferedFrames)
        return 1_000_000 if value < 0 else max(value, 1000)

    # ----------------------------------------------------------------- drawing

    def _init_axes(self, frame: RDRawPlotData):
        s = self.setup = frame.RDRawSetup
        p = self.params
        self.range_axis = Axis("Range", "m", range_bins(s.num_bins_range, s.range_offset, s.bin_length), "{:.3f}")
        # Doppler bin j is (j - n/2) * fps / fft_size
        res = s.fps / s.fft_size if s.fft_size else 1.0
        self.doppler_axis = Axis("Doppler", "Hz", (np.arange(s.num_bins_doppler) - s.num_bins_doppler / 2) * res)
        self.range_edit.set_defaults(*range_lims(p.XLimVec, self.range_axis.values, p.default_start_range))
        self.doppler_edit.set_defaults(*lim_vec(p.YLimVec, self.doppler_axis.lims()))
        self._limits_changed()

    def _channel_title(self, key) -> str:
        tx, rx = key
        return f"{'TX off' if tx == ALL_TX_OFF else f'TX {tx}'} · RX {rx}"

    def _layout(self):
        txs = sorted({k[0] for k in self.keys})
        rxs = sorted({k[1] for k in self.keys})
        # a row per TX and a column per RX, a channel that is missing leaves no gap
        items = [((tx, rx), self._channel_title((tx, rx))) for tx in txs for rx in rxs if (tx, rx) in self.keys]
        self.maps.configure(items, self.doppler_axis, self.range_axis, max(1, len(rxs)), self.mode)
        self.maps.set_wireframe(self.wireframe)
        self.maps.set_levels(*self.power_edit.values())
        self.maps.set_colormap(self.cmap)
        # a line per channel in the cuts, made again so lines of channels that are gone go too
        for cut in (self.range_cut, self.doppler_cut):
            for key in list(cut.order):
                cut.remove_series(key)
            for k, key in enumerate(self.keys):
                cut.add_series(key, self._channel_title(key), th.SERIES[k % len(th.SERIES)], width=1.6)

    def draw(self, inx: int, ts: int):
        frame: RDRawPlotData = self.frames[inx]
        if self.setup is None:
            self.keys = sorted(frame.rd_dict_data)
            self._init_axes(frame)
            self._layout()
        elif sorted(frame.rd_dict_data) != self.keys:
            self.keys = sorted(frame.rd_dict_data)
            self._layout()
        if self.shown is frame and not self._dirty:
            return
        self._dirty = False
        self.shown = frame
        for key, data in frame.rd_dict_data.items():
            if data is not None:
                self.maps.set_data(key, data)
        self._draw_cuts(frame)

    def _strongest_cell(self, frame: RDRawPlotData) -> tuple[float, float] | None:
        maps = [d for d in frame.rd_dict_data.values() if d is not None]
        if not maps:
            return None
        # the highest value of every cell over all maps, in a copy that the limits are written into
        peak = np.array(maps[0], dtype=float)
        for data in maps[1:]:
            np.maximum(peak, data, out=peak)
        r, d = self.range_axis.values, self.doppler_axis.values
        rlo, rhi = self.range_edit.values()
        dlo, dhi = self.doppler_edit.values()
        res = abs(d[1] - d[0]) if d.size > 1 else 0.0
        rmask = ((r >= rlo) & (r <= rhi))[:peak.shape[0]]
        # 0 Hz is the static scene, the cell next to it too
        dmask = ((d >= dlo) & (d <= dhi) & (np.abs(d) > res * 1.5))[:peak.shape[1]]
        if not rmask.any() or not dmask.any():
            return None
        sub = peak[:rmask.size, :dmask.size]
        sub[~rmask, :] = -np.inf
        sub[:, ~dmask] = -np.inf
        ri, di = np.unravel_index(int(np.argmax(sub)), sub.shape)
        return float(r[ri]), float(d[di])

    def _draw_cuts(self, frame: RDRawPlotData):
        if self.follow or self.cut is None:
            cell = self._strongest_cell(frame)
            if cell is not None:
                self.cut = cell
        if self.cut is None:
            return
        rng, dop = self.cut
        ri = self.range_axis.index(rng)
        di = self.doppler_axis.index(dop)
        self.maps.set_pin(dop, rng)
        self.cut_label.setText(f"{self.range_axis.values[ri]:.2f} m, {self.doppler_axis.values[di]:.2f} Hz"
                               + ("  (strongest)" if self.follow else "  (pinned)"))
        if not self.show_cuts:
            return
        self.range_cut.set_title("Range cut", f"at {self.doppler_axis.values[di]:.2f} Hz")
        self.doppler_cut.set_title("Doppler cut", f"at {self.range_axis.values[ri]:.2f} m")
        for key, data in frame.rd_dict_data.items():
            if data is None or not self.range_cut.has_series(key):
                continue
            self.range_cut.set_data(key, self.range_axis.values[:data.shape[0]], data[:, di])
            self.doppler_cut.set_data(key, self.doppler_axis.values[:data.shape[1]], data[ri, :])
        self.range_cut.refresh_readout()
        self.doppler_cut.refresh_readout()

    # --------------------------------------------------------------- settings

    def _mode_widgets(self):
        self.wire_row.setEnabled(self.mode == SURFACE)

    def _view_changed(self, mode: str):
        self.mode = mode
        self.set_pref("view", mode)
        self._mode_widgets()
        if self.setup is not None:
            # a heatmap zoomed out past the data would leave limits the surfaces can't show
            self.range_edit.set_values(*self.range_axis.clamp(self.range_edit.values()))
            self.doppler_edit.set_values(*self.doppler_axis.clamp(self.doppler_edit.values()))
            self._layout()
            self._limits_changed()
            self.redraw()

    def _limits_changed(self):
        if self.range_axis is None:
            return
        rlo, rhi = self.range_edit.values()
        dlo, dhi = self.doppler_edit.values()
        self.maps.set_view((dlo, dhi), (rlo, rhi))
        self.range_cut.set_x_range(rlo, rhi)
        self.doppler_cut.set_x_range(dlo, dhi)
        plo, phi = self.power_edit.values()
        for cut in (self.range_cut, self.doppler_cut):
            cut.set_y_range(plo, phi)
        if self.follow:
            self.redraw()

    def _maps_zoomed(self, x_range, y_range):
        self.doppler_edit.set_values(*x_range)
        self.range_edit.set_values(*y_range)
        self.range_cut.set_x_range(*y_range)
        self.doppler_cut.set_x_range(*x_range)

    def _power_changed(self, lo: float, hi: float):
        self.maps.set_levels(lo, hi)
        for cut in (self.range_cut, self.doppler_cut):
            cut.set_y_range(lo, hi)

    def _colorbar_dragged(self, lo: float, hi: float):
        self.power_edit.set_values(lo, hi)
        for cut in (self.range_cut, self.doppler_cut):
            cut.set_y_range(lo, hi)

    def _wire_changed(self, on: bool):
        self.wireframe = on
        self.set_pref("wireframe", on)
        self.maps.set_wireframe(on)

    def _cuts_changed(self, on: bool):
        self.show_cuts = on
        self.set_pref("cuts", on)
        self.cut_grid.setVisible(on)
        self.redraw()

    def _follow_changed(self, on: bool):
        self.follow = on
        self.set_pref("follow", on)
        self.redraw()

    def _cell_clicked(self, doppler: float, rng: float):
        self.cut = (rng, doppler)
        self.follow_sw.setChecked(False)
        self.redraw()

    def _move_cut(self, d_range: int, d_doppler: int):
        if self.cut is None:
            return
        r, d = self.range_axis.values, self.doppler_axis.values
        ri = int(np.clip(self.range_axis.index(self.cut[0]) + d_range, 0, r.size - 1))
        di = int(np.clip(self.doppler_axis.index(self.cut[1]) + d_doppler, 0, d.size - 1))
        self.cut = (float(r[ri]), float(d[di]))
        self.follow_sw.setChecked(False)
        self.redraw()

    def reset_view(self):
        if self.range_axis is None:
            return
        self.range_edit.reset(emit=False)
        self.doppler_edit.reset(emit=False)
        self.power_edit.reset()
        self._limits_changed()
        self.maps.reset_camera()

    def on_key(self, event) -> bool:
        key = event.key()
        if self.maps.camera_key(key):
            return True
        if self.mode == HEATMAP and key in (Qt.Key_W, Qt.Key_A, Qt.Key_S, Qt.Key_D):
            self._move_cut(*{Qt.Key_W: (1, 0), Qt.Key_S: (-1, 0), Qt.Key_A: (0, -1), Qt.Key_D: (0, 1)}[key])
            return True
        return False
