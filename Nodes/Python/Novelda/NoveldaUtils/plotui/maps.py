# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""A grid of 2D maps over the same two axes, for example range-Doppler maps of several channels,
drawn as heatmaps with one color bar, or as 3D surfaces."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QWidget

from NoveldaUtils.plotui import theme as th
from NoveldaUtils.plotui.plots import ColorBar, HeatmapTile, PlotTile, TileGrid

HEATMAP = "heatmap"
SURFACE = "surface"
# range-angle data drawn as a polar fan, see fan.py
FAN = "fan"


class Axis:
    """Name, unit and the evenly spaced values of one map axis."""

    def __init__(self, name: str, unit: str, values: np.ndarray, fmt: str = "{:.2f}"):
        self.name = name
        self.unit = unit
        self.values = np.asarray(values, dtype=float)
        self.fmt = fmt

    def lims(self) -> tuple[float, float]:
        return float(self.values[0]), float(self.values[-1])

    def index(self, value: float) -> int:
        """The index of the axis value nearest to value."""
        return int(np.abs(self.values - value).argmin())

    def clamp(self, rng) -> tuple[float, float]:
        """rng limited to the values of the axis, all of the axis when they don't overlap."""
        lo, hi = sorted(self.lims())
        if lo == hi:
            return tuple(rng)
        a, b = max(min(rng), lo), min(max(rng), hi)
        return (a, b) if a < b else (lo, hi)


class SurfaceTile(PlotTile):
    """A 3D surface (RangeDopplerPlotter/surface_plot_widget.py) in a tile. The title row shows
    the values of the point marked with a right click."""

    def __init__(self, title: str, row_axis, col_axis, z_axis, cmap: str):
        super().__init__(title)
        from RangeDopplerPlotter.surface_plot_widget import Matrix3DPlot
        self.plot3d = Matrix3DPlot(row_axis, col_axis, z_axis, background_color=th.PLOT_BG,
                                   cmap=th.colormap(cmap), text_color=th.MUTED, font=th.tick_font())
        self.plot3d.mark_changed = self._show_mark
        self.plot3d.local_view.setFocusPolicy(Qt.ClickFocus)
        self.body.addWidget(self.plot3d.local_view)
        self.plot3d.initialize_plot()

    def _show_mark(self, values):
        if values is None:
            self.set_readout("")
            return
        p = self.plot3d
        parts = [f"{axis.name} <b style='color:{th.TEXT}'>{fmt.format(value)} {axis.unit}</b>"
                 for axis, value, fmt in zip((p.x_axis, p.y_axis, p.z_axis), values, ("{:.2f}", "{:.2f}", "{:.1f}"))]
        self.set_readout("&#128204; " + " &nbsp; ".join(parts))


class MapGrid(QWidget):
    """Map tiles in a grid and a color bar on the right. The heatmaps share their zoom.
    cell_clicked sends the x and y value of a clicked heatmap cell."""

    cell_clicked = Signal(float, float)
    # x range, y range after a zoom with the mouse
    view_changed = Signal(tuple, tuple)

    def __init__(self, cmap: str, levels: tuple[float, float], z_name: str = "Power", z_unit: str = "dB",
                 parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.grid = TileGrid()
        self.colorbar = ColorBar(cmap, *levels, label=f"{z_name} ({z_unit})")
        lay.addWidget(self.grid, 1)
        lay.addWidget(self.colorbar)
        self.z_name, self.z_unit = z_name, z_unit
        self.cmap = cmap
        self.mode = HEATMAP
        self.tiles: dict = {}
        self.x_axis: Axis = None
        self.y_axis: Axis = None
        self.x_range: tuple = None
        self.y_range: tuple = None
        self.levels = tuple(levels)
        self.wireframe = False
        self._axis3d = None
        self._signature = None

    # ----------------------------------------------------------------- layout

    def configure(self, items: list[tuple], x_axis: Axis, y_axis: Axis, cols: int, mode: str = HEATMAP,
                  fan: dict = None):
        """items are (key, title). New tiles are made when the keys, the axes or the mode change.
        A FAN map needs the FanTile.setup arguments in fan, its data is (angles, range bins)."""
        self.fan_args = fan
        signature = (tuple(k for k, _ in items), x_axis.name, x_axis.values.size, y_axis.name,
                     y_axis.values.size, mode)
        if signature != self._signature:
            for tile in self.tiles.values():
                tile.hide()
                tile.deleteLater()
            self.tiles = {}
            self._signature = signature
            self.mode = mode
            self.x_axis, self.y_axis = x_axis, y_axis
            if mode == SURFACE:
                self._make_surface_axes()
            for key, title in items:
                self.tiles[key] = self._make_tile(title)
            # also without heatmaps: the images of the deleted tiles must not stay in the color bar,
            # a later set_colormap or set_levels would raise on them
            self.colorbar.set_images([t.image for t in self.tiles.values()] if mode != SURFACE else [])
            self.colorbar.setVisible(mode != SURFACE)
            if mode != SURFACE:
                self.colorbar.set_levels(*self.levels)
        else:
            self.x_axis, self.y_axis = x_axis, y_axis
            for key, title in items:
                self.tiles[key].set_title(title)
        self.grid.set_tiles(list(self.tiles.values()), cols)
        self.apply_view()

    def _make_tile(self, title: str):
        if self.mode == SURFACE:
            tile = SurfaceTile(title, *self._axis3d, self.cmap)
            tile.plot3d.wireframe_change_state(self.wireframe)
            return tile
        if self.mode == FAN:
            from NoveldaUtils.plotui.fan import FanTile
            tile = FanTile(title)
            tile.setup(**self.fan_args)
            return tile
        x, y = self.x_axis, self.y_axis
        tile = HeatmapTile(title, x.name, x.unit, y.name, y.unit, z_unit=self.z_unit, x_fmt=x.fmt, y_fmt=y.fmt)
        tile.set_axes(x.values, y.values)
        first = next((t for t in self.tiles.values()), None)
        if first is not None:
            tile.plot.setXLink(first.plot)
            tile.plot.setYLink(first.plot)
        else:
            tile.plot.sigRangeChanged.connect(self._zoomed)
        tile.cell_clicked.connect(self.cell_clicked)
        return tile

    def _make_surface_axes(self):
        """The surfaces share axis configs: rows of the data are their x axis, columns the y axis."""
        from RangeDopplerPlotter.surface_plot_widget import AxisConfig
        rows, cols = self.y_axis, self.x_axis
        lo, hi = self.levels
        self._axis3d = (AxisConfig(rows.name, rows.unit, rows.values[0], rows.values[-1], rows.values.size),
                        AxisConfig(cols.name, cols.unit, cols.values[0], cols.values[-1], cols.values.size),
                        AxisConfig(self.z_name, self.z_unit, lo, hi, 10))

    def _zoomed(self, _vb, ranges):
        self.x_range, self.y_range = tuple(ranges[0]), tuple(ranges[1])
        self.view_changed.emit(self.x_range, self.y_range)

    # ------------------------------------------------------------------- data

    def set_data(self, key, data: np.ndarray):
        """data has a row per y value and a column per x value."""
        tile = self.tiles.get(key)
        if tile is None:
            return
        if self.mode == SURFACE:
            tile.plot3d.update_data(data)
        elif self.mode == FAN:
            tile.set_data(data)
        else:
            tile.set_image(data)

    def set_view(self, x_range=None, y_range=None):
        if x_range is not None:
            self.x_range = tuple(x_range)
        if y_range is not None:
            self.y_range = tuple(y_range)
        self.apply_view()

    def apply_view(self):
        if not self.tiles or self.mode == FAN:
            return
        if self.mode == SURFACE:
            # a surface can't show more than its data, a heatmap zoomed out can
            self._set_surface_limits(x=None if self.y_range is None else self.y_axis.clamp(self.y_range),
                                     y=None if self.x_range is None else self.x_axis.clamp(self.x_range))
        else:
            first = next(iter(self.tiles.values()))
            first.plot.blockSignals(True)
            first.set_view(self.x_range, self.y_range)
            first.plot.blockSignals(False)

    def set_levels(self, lo: float, hi: float):
        self.levels = (float(lo), float(hi))
        if self.mode == SURFACE:
            self._set_surface_limits(z=self.levels)
        else:
            self.colorbar.set_levels(lo, hi)

    def _set_surface_limits(self, **lims):
        """The surfaces share their axis configs, so the first one sets the limits and the others
        only show them."""
        plots = [tile.plot3d for tile in self.tiles.values()]
        if plots:
            plots[0].set_limits(**lims)
        for plot in plots[1:]:
            plot.update_changed_lims()

    def set_colormap(self, cmap: str):
        self.cmap = cmap
        self.colorbar.set_colormap(cmap)
        if self.mode == SURFACE:
            for tile in self.tiles.values():
                tile.plot3d.set_colormap(th.colormap(cmap))

    def fan_tiles(self) -> list:
        return list(self.tiles.values()) if self.mode == FAN else []

    def set_pin(self, x: float | None, y: float | None):
        if self.mode == HEATMAP:
            for tile in self.tiles.values():
                tile.set_pin(x, y)

    def set_wireframe(self, on: bool):
        self.wireframe = on
        if self.mode == SURFACE:
            for tile in self.tiles.values():
                tile.plot3d.wireframe_change_state(on)

    def camera_key(self, key) -> bool:
        """X, Y and Z look at the 3D surfaces along that axis. False for other keys and other views."""
        if self.mode != SURFACE or key not in (Qt.Key_X, Qt.Key_Y, Qt.Key_Z):
            return False
        from RangeDopplerPlotter.surface_plot_widget import CameraState
        state = {Qt.Key_X: CameraState.ORTHO_X, Qt.Key_Y: CameraState.ORTHO_Y, Qt.Key_Z: CameraState.ORTHO_Z}[key]
        for tile in self.tiles.values():
            tile.plot3d.switch_cam_state(state)
        return True

    def reset_camera(self):
        if self.mode == SURFACE:
            for tile in self.tiles.values():
                tile.plot3d.reset_camera()
