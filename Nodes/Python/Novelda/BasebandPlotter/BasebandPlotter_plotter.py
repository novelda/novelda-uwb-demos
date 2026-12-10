# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from __future__ import annotations

import bisect

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDoubleSpinBox

from NoveldaUtils.plotui import theme as th
from NoveldaUtils.plotui.base import ALL_TX_OFF, PlotterBase, lim_vec, radar_source_rows, range_bins, range_lims
from NoveldaUtils.plotui.plots import ColorBar, HeatmapTile, LinePlot, TileGrid
from NoveldaUtils.plotui.widgets import Card, InfoTable, RangeEdit, Segmented, switch_row

from BasebandPlotter.baseband_data import BasebandDataFrame, BasebandParams

# rows of the range-time image at most, more frames in the history time are skipped evenly
MAX_HISTORY_ROWS = 500


def _db(amplitude: np.ndarray) -> np.ndarray:
    return 20 * np.log10(amplitude + 1e-16)


class BasebandPlotter(PlotterBase):
    """The baseband amplitude over range, one plot per (chip, TX) with a line per RX. Below
    them an optional range-time image of the last seconds, and a max hold line."""

    title = "Baseband Raw"
    settings_name = "Baseband"
    params_class = BasebandParams

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        # (chip, tx) -> numbers of the buffered frames of it, ascending.
        # Frame number = index in frames + removed.
        self.tx_frame_nums: dict[tuple[int, int], list[int]] = {}
        self.tiles: dict[tuple[int, int], LinePlot] = {}
        self.history_tiles: dict[tuple[int, int], HeatmapTile] = {}
        # (chip, tx) -> the frame its plot shows
        self.shown: dict[tuple[int, int], BasebandDataFrame] = {}
        self.range_vals: np.ndarray = None
        self.db_lims = (-70.0, 40.0)
        self.lin_lims: tuple[float, float] = None
        # (chip, tx) -> (frame numbers, {rx: their amplitudes as one array}, {rx: the same in dB})
        # of the last history window, the next window reuses the rows that are still in it
        self._win_cache: dict = {}
        self._resetting = False

    # ---------------------------------------------------------------------- ui

    def build_ui(self):
        self.linear = self.pref("linear", False)
        self.show_history = self.pref("history", False)
        self.max_hold = self.pref("max_hold", False)
        self.auto_y = self.pref("auto_y", False)
        self.history_s = self.pref("history_s", 5.0)
        self.history_rx = self.pref("history_rx", 0)

        self.profile_grid = TileGrid()
        self.history_grid = TileGrid()
        self.win.plot_lay.addWidget(self.profile_grid, 3)
        self.win.plot_lay.addWidget(self.history_grid, 2)
        self.history_grid.setVisible(self.show_history)

        card = self.win.add_card(Card("Display"))
        self.scale_seg = Segmented([("db", "dB"), ("linear", "Linear")], "linear" if self.linear else "db")
        self.scale_seg.changed.connect(self._scale_changed)
        card.add_row("Scale", self.scale_seg, "dB is 20 log10 of the amplitude |I + jQ|")
        self.range_edit = RangeEdit("m", 2, 0.1)
        self.range_edit.changed.connect(self._range_changed)
        card.add_row("Range", self.range_edit)
        self.power_edit = RangeEdit("dB", 1, 5.0)
        self.power_edit.changed.connect(self._power_changed)
        card.add_row("Power", self.power_edit)
        self.power_label = card.last_label
        sw_row, self.auto_sw = switch_row("Fit power axis to the data", self.auto_y,
                                          "Fits the power axis to the lines in the shown range, on every frame")
        self.auto_sw.toggled.connect(self._auto_changed)
        card.add_widget(sw_row)
        sw_row, self.hold_sw = switch_row("Max hold", self.max_hold,
                                          "Dashed lines: the highest value of every range bin in the history time")
        self.hold_sw.toggled.connect(self._hold_changed)
        card.add_widget(sw_row)
        card.add_buttons(("Reset view", self.reset_view))

        hist = self.win.add_card(Card("History"))
        sw_row, self.hist_sw = switch_row("Show range over time", self.show_history,
                                          "Images of the amplitude over range and time below the plots")
        self.hist_sw.toggled.connect(self._history_changed)
        hist.add_widget(sw_row)
        self.hist_time = QDoubleSpinBox()
        self.hist_time.setRange(0.5, 30.0)
        self.hist_time.setDecimals(1)
        self.hist_time.setSingleStep(0.5)
        self.hist_time.setSuffix(" s")
        self.hist_time.setValue(self.history_s)
        self.hist_time.setKeyboardTracking(False)
        self.hist_time.valueChanged.connect(self._history_time_changed)
        hist.add_row("History time", self.hist_time, "The time of the range-time images and of the max hold")
        self.rx_seg = Segmented([("0", "Rx 0"), ("1", "Rx 1")], str(self.history_rx))
        self.rx_seg.changed.connect(self._history_rx_changed)
        hist.add_row("Image of", self.rx_seg)
        hist.add_row("Colors", self.colormap_box(lambda name: self.colorbar.set_colormap(name)))
        self.colorbar = ColorBar(self.cmap, *self.db_lims, horizontal=True, background=th.SURFACE_2)
        self.colorbar.setToolTip("Drag the ends to change the color range of the images")
        hist.add_widget(self.colorbar)

        radar = self.win.add_card(Card("Radar"))
        self.radar_table = InfoTable()
        radar.add_widget(self.radar_table)

    def help_plot_section(self):
        return [("Wheel", "Zoom, all plots together"), ("Drag", "Move the plots"),
                ("Click", "Pin a marker on a range bin"), ("A  D", "Move the pinned marker"),
                ("Right click", "Remove the marker")]

    # ------------------------------------------------------------------ params

    def on_params(self, params: BasebandParams):
        self.win.setWindowTitle(f"{params.ModuleType} Baseband Raw")
        self.set_subtitle(params.ModuleType)
        if params.PlotLinearScale:
            self.linear = True
            self.scale_seg.set_current("linear")
        self.db_lims = lim_vec(params.YLimVec, self.db_lims)
        self.colorbar.set_levels(*self.db_lims)
        self.radar_table.set_rows([*radar_source_rows(params),
                                   ("DC removal", "On" if params.DCRemoval else "Off")])

    def waiting_hint(self) -> str:
        return "The first radar frame comes right after the radar starts"

    # ------------------------------------------------------------------ buffer

    def store_frame(self, data: BasebandDataFrame) -> bool:
        # the node sends no amplitudes for IF data
        if not data.power_data_dict:
            return False
        key = (int(data.trx_vec[0]), int(data.trx_vec[1]))
        # the frame number of this frame is the received count before it
        self.tx_frame_nums.setdefault(key, []).append(self.received)
        return super().store_frame(data)

    def frame_bytes(self, frame) -> int:
        return sum(arr.nbytes for arr in frame.power_data_dict.values()) + 2_000

    def on_trimmed(self, num: int):
        first = self.removed + num
        for nums in self.tx_frame_nums.values():
            del nums[:bisect.bisect_left(nums, first)]

    # ----------------------------------------------------------------- drawing

    def _init_axes(self, frame: BasebandDataFrame):
        num_bins = next(iter(frame.power_data_dict.values())).shape[-1]
        p = self.params
        self.range_vals = range_bins(num_bins, p.RangeOffset, p.BinLength)
        self.range_edit.set_defaults(*range_lims(p.XLimVec, self.range_vals, p.default_start_range))
        self._set_power_edit()

    def _tile_title(self, key) -> str:
        chip, tx = key
        name = "TX off" if tx == ALL_TX_OFF else f"TX {tx}"
        return f"Chip {chip} · {name}" if chip else name

    def _make_tiles(self, key):
        tile = LinePlot(self._tile_title(key), "Range", "m", "Power", "dB", x_fmt="{:.3f}", index_name="bin")
        tile.set_x_range(*self.range_edit.values())
        tile.set_y_range(*self.power_edit.values())
        first = next(iter(self.tiles.values()), None)
        if first is not None:
            tile.plot.setXLink(first.plot)
            tile.plot.setYLink(first.plot)
        else:
            tile.plot.sigXRangeChanged.connect(lambda _vb, r: self.range_edit.set_values(*r))
            tile.plot.sigYRangeChanged.connect(lambda _vb, r: self.power_edit.set_values(*r))
        self._label_axes(tile)
        self.tiles[key] = tile

        hist = HeatmapTile(f"{self._tile_title(key)} over time", "Range", "m", "Time", "s", x_fmt="{:.3f}")
        hist.plot.setXLink(tile.plot)
        hist.plot.getViewBox().setMouseEnabled(x=True, y=False)
        self.history_tiles[key] = hist
        self.colorbar.set_images([t.image for t in self.history_tiles.values()])
        self.colorbar.set_colormap(self.cmap)

        keys = sorted(self.tiles)
        self.profile_grid.set_tiles([self.tiles[k] for k in keys], len(keys))
        self.history_grid.set_tiles([self.history_tiles[k] for k in keys], len(keys))

    def _label_axes(self, tile: LinePlot):
        label, unit = ("Amplitude", None) if self.linear else ("Power", "dB")
        tile.plot.setLabel("left", f"{label} ({unit})" if unit else label, color=th.MUTED)
        tile.y_unit = "" if self.linear else "dB"
        tile.y_fmt = "{:.4g}" if self.linear else "{:.1f}"

    def draw(self, inx: int, ts: int):
        frame: BasebandDataFrame = self.frames[inx]
        if self.range_vals is None:
            self._init_axes(frame)
        if self._dirty:
            self.shown.clear()
            self._dirty = False

        # when frames are skipped, the plots of the other TXs show their newest frame at or
        # before this one, found with a bisect instead of a search through the buffer
        this_key = (int(frame.trx_vec[0]), int(frame.trx_vec[1]))
        frame_num = inx + self.removed
        to_draw = {this_key: frame}
        for key, nums in self.tx_frame_nums.items():
            if key != this_key:
                j = bisect.bisect_right(nums, frame_num) - 1
                if j >= 0:
                    to_draw[key] = self.frames[nums[j] - self.removed]

        drawn = False
        for key, f in to_draw.items():
            if self.shown.get(key) is f:
                continue
            if key not in self.tiles:
                self._make_tiles(key)
            self._draw_tile(key, f)
            self.shown[key] = f
            drawn = True

        # the plots share the power axis, so it fits the lines of all of them
        if self.auto_y and drawn and self.tiles:
            extents = [tile.y_extent() for tile in self.tiles.values()]
            lo, hi = min(e[0] for e in extents), max(e[1] for e in extents)
            next(iter(self.tiles.values())).auto_y((lo, hi))

    def _draw_tile(self, key, frame: BasebandDataFrame):
        tile = self.tiles[key]
        for (chip, tx, rx), amp in sorted(frame.power_data_dict.items()):
            if self.linear:
                y = amp
            else:
                y = frame.db_data_dict.get((chip, tx, rx))
                if y is None:
                    y = _db(amp)
                    frame.db_data_dict[(chip, tx, rx)] = y
            skey = ("rx", rx)
            if not tile.has_series(skey):
                tile.add_series(skey, f"Rx {rx}", th.SERIES[rx % len(th.SERIES)], width=2, z=2)
            tile.set_data(skey, self.range_vals, y)

        if self.max_hold or self.show_history:
            self._draw_window(key, frame)
        tile.refresh_readout()

    def _window(self, key, frame: BasebandDataFrame, rxs: list[int]) -> tuple[list[int], dict, dict]:
        """The frame numbers of key in the history time up to frame, oldest first, and the
        amplitudes of each rx in them as one array, and the same in dB. The rows of the last window
        that are still in this one are reused, so a new frame only adds its own rows."""
        nums = self.tx_frame_nums[key]
        ts = frame.timestamp
        removed = self.removed
        stamps = self.timestamps
        hi = bisect.bisect_right(nums, ts, key=lambda n: stamps[n - removed])
        lo = bisect.bisect_left(nums, ts - int(self.history_s * 1000), key=lambda n: stamps[n - removed])
        sel = nums[lo:hi]
        if not sel:
            return sel, {}, {}

        # sel and the cached numbers are runs of the same ascending list, so equal ends mean
        # that the cached run from start on is the beginning of sel
        keep, start = 0, 0
        cached = self._win_cache.get(key)
        if cached is not None and cached[0] and sorted(cached[1]) == rxs:
            c_nums = cached[0]
            start = bisect.bisect_left(c_nums, sel[0])
            tail = len(c_nums) - start
            if 0 < tail <= len(sel) and c_nums[start] == sel[0] and c_nums[-1] == sel[tail - 1]:
                keep = tail

        num_bins = self.range_vals.size
        new_frames = [self.frames[n - removed] for n in sel[keep:]]
        stacks, db_stacks = {}, {}
        for rx in rxs:
            rows = [f.power_data_dict.get((key[0], key[1], rx)) for f in new_frames]
            # a frame without this rx, or with other range bins, gives a row of zeros
            rows = [r if r is not None and r.shape[-1] == num_bins else np.zeros(num_bins, np.float32)
                    for r in rows]
            new = np.stack(rows) if rows else np.zeros((0, num_bins), np.float32)
            stacks[rx] = np.concatenate((cached[1][rx][start:], new)) if keep else new
            db_stacks[rx] = np.concatenate((cached[2][rx][start:], _db(new))) if keep else _db(new)
        self._win_cache[key] = (sel, stacks, db_stacks)
        return sel, stacks, db_stacks

    def _draw_window(self, key, frame: BasebandDataFrame):
        tile = self.tiles[key]
        rxs = sorted(rx for (_c, _t, rx) in frame.power_data_dict)
        sel, stacks, db_stacks = self._window(key, frame, rxs)
        if not sel:
            return

        for rx in rxs:
            hkey = ("hold", rx)
            if self.max_hold and rx in stacks:
                peak = stacks[rx].max(axis=0)
                if not tile.has_series(hkey):
                    # 1 pixel wide: a wider dashed line that follows noisy data is slow to paint
                    tile.add_series(hkey, f"Rx {rx} max", th.SERIES[rx % len(th.SERIES)], width=1,
                                    style=Qt.DashLine, z=1)
                tile.set_data(hkey, self.range_vals, peak if self.linear else _db(peak))
            elif tile.has_series(hkey):
                tile.remove_series(hkey)

        if self.show_history:
            rx = self.history_rx if self.history_rx in stacks else next(iter(stacks), None)
            if rx is None:
                return
            img = db_stacks[rx]
            if len(img) > MAX_HISTORY_ROWS:
                img = img[::-(-len(img) // MAX_HISTORY_ROWS)][-MAX_HISTORY_ROWS:]
            hist = self.history_tiles[key]
            span = (frame.timestamp - self.timestamps[sel[0] - self.removed]) / 1000
            hist.set_axes(self.range_vals, np.linspace(-span, 0.0, len(img)) if len(img) > 1 else np.zeros(1))
            hist.set_image(img)
            hist.set_title(f"{self._tile_title(key)} · Rx {rx} over time")
            hist.set_view(y_range=(-self.history_s, 0.0))

    # --------------------------------------------------------------- settings

    def _set_power_edit(self):
        """The power limits of the scale, the linear ones start at 1.2 times the newest peak."""
        self.power_label.setText("Amplitude" if self.linear else "Power")
        self.power_edit.unit_label.setText("" if self.linear else "dB")
        self.power_edit.set_decimals(4 if self.linear else 1)
        if self.linear:
            if self.lin_lims is None:
                peak = 1.0
                if self.frames:
                    peak = max(float(a.max()) for a in self.frames[-1].power_data_dict.values())
                self.lin_lims = (0.0, peak * 1.2 or 1.0)
            self.power_edit.set_defaults(*self.lin_lims)
        else:
            self.power_edit.set_defaults(*self.db_lims)
        for tile in self.tiles.values():
            tile.set_y_range(*self.power_edit.values())

    def _scale_changed(self, key: str):
        self.linear = key == "linear"
        self.set_pref("linear", self.linear)
        for tile in self.tiles.values():
            self._label_axes(tile)
        if self.range_vals is not None:
            self._set_power_edit()
        self.redraw()

    def _range_changed(self, lo: float, hi: float):
        for tile in self.tiles.values():
            tile.set_x_range(lo, hi)

    def _power_changed(self, lo: float, hi: float):
        # limits typed by the user end the fitting, a reset does not
        if self.auto_y and not self._resetting:
            self.auto_sw.setChecked(False)
        for tile in self.tiles.values():
            tile.set_y_range(lo, hi)

    def _auto_changed(self, on: bool):
        self.auto_y = on
        self.set_pref("auto_y", on)
        if not on:
            for tile in self.tiles.values():
                tile.set_y_range(*self.power_edit.values())
        self.redraw()

    def _hold_changed(self, on: bool):
        self.max_hold = on
        self.set_pref("max_hold", on)
        if not on:
            for tile in self.tiles.values():
                for key in [k for k in tile.order if k[0] == "hold"]:
                    tile.remove_series(key)
        self.redraw()

    def _history_changed(self, on: bool):
        self.show_history = on
        self.set_pref("history", on)
        self.history_grid.setVisible(on)
        self.redraw()

    def _history_time_changed(self, value: float):
        self.history_s = float(value)
        self.set_pref("history_s", self.history_s)
        self.redraw()

    def _history_rx_changed(self, key: str):
        self.history_rx = int(key)
        self.set_pref("history_rx", self.history_rx)
        self.redraw()

    def reset_view(self):
        if self.range_vals is None:
            return
        self._resetting = True
        try:
            self.range_edit.reset()
            if self.linear:
                self.lin_lims = None
                self._set_power_edit()
            self.power_edit.reset()
        finally:
            self._resetting = False
        self.colorbar.set_levels(*self.db_lims)
