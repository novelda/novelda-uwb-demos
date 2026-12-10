# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""A fan (polar) view of power over beam angle and range, seen from above with the radar at the
bottom. Positive angles are on the left, like the beam angles of the X7 beamforming."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, Signal

from NoveldaUtils.plotui import theme as th
from NoveldaUtils.plotui.plots import PlotTile, fmt_value

INTERPOLATED = "interpolated"
SECTORS = "sectors"

# The pixel geometry and the interpolation matrices of a fan take tens of ms to compute. All
# fans with the same beams and range bins share them, so a new tile does not compute them again.
_GEOMETRY: dict = {}
_MATRICES: dict = {}
_CACHE_SIZE = 16


def _cache_put(cache: dict, key, value):
    if len(cache) >= _CACHE_SIZE:
        cache.clear()
    cache[key] = value


def nice_step(span: float, max_lines: int = 7) -> float:
    for step in (0.25, 0.5, 1.0, 2.0, 2.5, 5.0, 10.0, 20.0, 50.0):
        if span / step <= max_lines:
            return step
    return 100.0


class FanTile(PlotTile):
    """Draws data of shape (angles, range bins) as a fan. clicked sends the range (m) and the
    beam angle (deg) of a click."""

    clicked = Signal(float, float)

    def __init__(self, title: str = "", img_height: int = 360, parent=None):
        super().__init__(title, parent)
        self.add_plot()
        self.plot.setMenuEnabled(False)
        self.plot.hideButtons()
        self.plot.hideAxis("left")
        self.plot.hideAxis("bottom")
        self.plot.setAspectLocked(True)
        self.image = pg.ImageItem(axisOrder="row-major")
        self.image.setLevels((0.0, 1.0))
        self.plot.addItem(self.image)

        self.img_h = img_height
        self.img_w = 2 * img_height
        self.mode = INTERPOLATED
        self.angles = np.zeros(0)
        self.range_vec = np.zeros(0)
        self.rmax = 1.0
        self.data: np.ndarray = None
        self._img: np.ndarray = None
        self._geo_key = None
        self._mat_input: np.ndarray = None
        self._nan_key = None

        self._grid_items = []
        self._beam_items = []
        self._marker_items = []
        self.flipped = False

    # ------------------------------------------------------------------- setup

    def setup(self, angles_deg, num_range_bins: int, range_offset: float, bin_length: float,
              sector_width_deg: float = 20.0):
        self.angles = np.asarray(angles_deg, dtype=float).ravel()
        self.range_vec = np.arange(num_range_bins) * float(bin_length) + float(range_offset)
        self.bin_length = float(bin_length)
        self.range_offset = float(range_offset)
        self.sector_half = np.deg2rad(sector_width_deg) / 2
        self.rmax = float(self.range_vec[-1]) if self.range_vec.size else 1.0
        self.rmin = max(0.0, float(self.range_vec[0])) if self.range_vec.size else 0.0
        self._geo_key = (tuple(self.angles.tolist()), int(num_range_bins), self.range_offset, self.bin_length,
                         float(sector_width_deg), self.img_h)
        self._nan_key = None
        if self.angles.size == 1:
            self.mode = SECTORS
        geometry = _GEOMETRY.get(self._geo_key)
        if geometry is None:
            self._precompute()
            _cache_put(_GEOMETRY, self._geo_key, (self._interp, self._sectors, self._range_idx))
        else:
            self._interp, self._sectors, self._range_idx = geometry
        # applied after the next setImage, ImageItem needs an image for it
        self._rect = QRectF(-self.rmax, 0.0, 2 * self.rmax, self.rmax)
        self._rect_applied = False
        self._draw_grid()
        self.reset_view()

    def reset_view(self):
        pad = self.rmax * 0.1
        self.plot.setRange(xRange=(-self.rmax - 1.6 * pad, self.rmax + 1.6 * pad),
                           yRange=(-pad * 0.6, self.rmax + pad * 1.4), padding=0)

    def _precompute(self):
        h, w = self.img_h, self.img_w
        xs = (np.arange(w) + 0.5) / w * 2 * self.rmax - self.rmax
        ys = (np.arange(h) + 0.5) / h * self.rmax
        xm, ym = np.meshgrid(xs, ys)
        rng = np.hypot(xm, ym)
        ang = -np.arctan2(xm, ym)
        az = np.deg2rad(self.angles)
        order = np.argsort(az)
        az_sorted = az[order]
        out_range = (rng < self.rmin) | (rng > self.rmax)

        # interpolated between the beams
        frac = np.interp(ang, az_sorted, np.arange(az.size), left=np.nan, right=np.nan)
        # order maps the sorted position back to the beam index of the data
        self._interp = (frac, order, np.isnan(frac) | out_range)

        # one sector per beam, at most sector_half to each side and half the gap to the neighbors
        half = np.full(az.size, self.sector_half)
        if az.size > 1:
            gaps = np.diff(az_sorted) / 2
            half_sorted = np.full(az.size, self.sector_half)
            half_sorted[:-1] = np.minimum(half_sorted[:-1], gaps)
            half_sorted[1:] = np.minimum(half_sorted[1:], gaps)
            half[order] = half_sorted
        sec_inx = np.full(ang.shape, -1, dtype=int)
        for i in range(az.size):
            sec_inx[(ang > az[i] - half[i]) & (ang < az[i] + half[i])] = i
        self._sectors = (sec_inx, (sec_inx < 0) | out_range)
        self._range_idx = (rng - self.range_offset) / self.bin_length

    def _matrix(self, shape):
        """(image pixels) x (data values + 1) sparse matrix (scipy csr_matrix): times the flat data
        with a NaN at the end it gives the image. The pixel positions do not change, so each frame
        is one product."""
        key = (self._geo_key, self.mode, shape)
        mat = _MATRICES.get(key)
        if mat is not None:
            return mat
        # imported here: it takes about 0.2 s, and a plotter that shows no fan does not need it
        from scipy import sparse
        num_ang, num_rng = shape
        nan_col = num_ang * num_rng
        num_px = self.img_h * self.img_w
        rng = self._range_idx.ravel()

        if self.mode == INTERPOLATED:
            frac, order, invalid = self._interp
            frac = frac.ravel()
            ok = ~invalid.ravel() & (rng >= 0) & (rng <= num_rng - 1)
            px = np.flatnonzero(ok)
            f = frac[px]
            r = rng[px]
            f_lo = np.floor(f).astype(np.intp)
            r_lo = np.floor(r).astype(np.intp)
            f_w1 = f - f_lo
            r_w1 = r - r_lo
            f_hi = np.minimum(f_lo + 1, num_ang - 1)
            r_hi = np.minimum(r_lo + 1, num_rng - 1)
            a_lo, a_hi = order[f_lo], order[f_hi]
            neighbors = ((a_lo, r_lo, (1 - f_w1) * (1 - r_w1)), (a_lo, r_hi, (1 - f_w1) * r_w1),
                         (a_hi, r_lo, f_w1 * (1 - r_w1)), (a_hi, r_hi, f_w1 * r_w1))
        else:
            sec_inx, invalid = self._sectors
            ok = ~invalid.ravel() & (rng >= 0) & (rng <= num_rng - 1)
            px = np.flatnonzero(ok)
            a = sec_inx.ravel()[px]
            r = rng[px]
            r_lo = np.floor(r).astype(np.intp)
            r_w1 = r - r_lo
            r_hi = np.minimum(r_lo + 1, num_rng - 1)
            neighbors = ((a, r_lo, 1 - r_w1), (a, r_hi, r_w1))

        k = len(neighbors)
        row_nnz = np.ones(num_px, dtype=np.intp)
        row_nnz[px] = k
        indptr = np.zeros(num_px + 1, dtype=np.intp)
        np.cumsum(row_nnz, out=indptr[1:])
        indices = np.full(indptr[-1], nan_col, dtype=np.intp)
        weights = np.ones(indptr[-1], dtype=np.float64)
        start = indptr[px]
        for j, (ai, ri, wj) in enumerate(neighbors):
            indices[start + j] = ai * num_rng + ri
            weights[start + j] = wj
        mat = sparse.csr_matrix((weights, indices, indptr), shape=(num_px, nan_col + 1))
        _cache_put(_MATRICES, key, mat)
        return mat

    def set_mode(self, mode: str):
        # one beam has no neighbor to interpolate to
        if self.angles.size == 1:
            mode = SECTORS
        if mode != self.mode:
            self.mode = mode
            self._nan_key = None
            if self.data is not None:
                self.set_data(self.data)

    def set_data(self, data: np.ndarray):
        """data: (angles, range bins), the bins past the ones of setup are not drawn."""
        self.data = data
        mat = self._matrix(data.shape)
        if self._mat_input is None or self._mat_input.size != mat.shape[1]:
            self._mat_input = np.empty(mat.shape[1], dtype=np.float64)
            self._mat_input[-1] = np.nan
        self._mat_input[:-1] = data.ravel()
        img = (mat @ self._mat_input).reshape(self.img_h, self.img_w)
        if self._img is None or self._img.shape != img.shape:
            self._img = np.empty(img.shape, dtype=np.float32)
        np.copyto(self._img, img)
        # with finite data the NaN pixels only change with the matrix, updateImage keeps the
        # NaN positions pyqtgraph found at the last setImage
        key = (self.mode, data.shape) if np.isfinite(data).all() else None
        if key is not None and key == self._nan_key:
            self.image.updateImage()
        else:
            self.image.setImage(self._img, autoLevels=False)
        if not self._rect_applied:
            self.image.setRect(self._rect)
            self._rect_applied = True
        self._nan_key = key
        self.on_hover()

    # ----------------------------------------------------------------- overlays

    @staticmethod
    def _xy(r, angle_deg):
        a = np.deg2rad(angle_deg)
        return -np.sin(a) * r, np.cos(a) * r

    def _add(self, item, store):
        # the view range is set by reset_view, the overlays never change it
        self.plot.addItem(item, ignoreBounds=True)
        store.append(item)
        return item

    @staticmethod
    def _lines(segments) -> tuple[np.ndarray, np.ndarray]:
        """Line segments as one x, y pair with NaN between them, drawn as one curve."""
        xs, ys = [], []
        for x, y in segments:
            xs += [np.atleast_1d(x), [np.nan]]
            ys += [np.atleast_1d(y), [np.nan]]
        return np.concatenate(xs), np.concatenate(ys)

    def _draw_grid(self):
        for item in self._grid_items + self._beam_items:
            self.plot.removeItem(item)
        self._grid_items.clear()
        self._beam_items.clear()
        grid_pen = pg.mkPen(th.color_alpha("#FFFFFF", 45), width=1)
        step = nice_step(self.rmax)
        arc = np.linspace(-90, 90, 181)
        rings = np.arange(step, self.rmax + 1e-9, step)
        spokes = range(-90, 91, 30)
        segments = [self._xy(r, arc) for r in rings]
        segments += [self._xy(np.array([0.0, self.rmax]), a) for a in spokes]
        self._add(pg.PlotCurveItem(*self._lines(segments), pen=grid_pen, antialias=True, connect="finite"),
                  self._grid_items)
        outer = pg.mkPen(th.color_alpha("#FFFFFF", 80), width=1)
        self._add(pg.PlotCurveItem(*self._xy(self.rmax, arc), pen=outer, antialias=True), self._grid_items)
        for r in rings:
            label = pg.TextItem(f"{r:g} m", color=th.MUTED, anchor=(0.5, 0))
            label.setPos(r, 0)
            self._add(label, self._grid_items)
        for a in spokes:
            label = pg.TextItem(f"{a}°", color=th.MUTED, anchor=(0.5, 0.5))
            label.setPos(*self._xy(self.rmax * 1.06, a))
            self._add(label, self._grid_items)
        beam_pen = pg.mkPen(th.color_alpha(th.REFERENCE, 70), width=1, style=Qt.DotLine)
        beams = [self._xy(np.array([0.0, self.rmax]), a) for a in self.angles]
        self._add(pg.PlotCurveItem(*self._lines(beams), pen=beam_pen, connect="finite"), self._beam_items)

    def show_beams(self, visible: bool):
        for item in self._beam_items:
            item.setVisible(visible)

    def set_markers(self, angles: list[tuple[float, str]], ranges: list[tuple[float, str]]):
        """Lines at the beam angles and arcs at the ranges of the shown slices, in their colors."""
        for item in self._marker_items:
            self.plot.removeItem(item)
        self._marker_items.clear()
        for angle, color in angles:
            x, y = self._xy(np.array([0.0, self.rmax]), angle)
            self._add(pg.PlotCurveItem(x, y, pen=pg.mkPen(color, width=2), antialias=True), self._marker_items)
        arc = np.linspace(-90, 90, 181)
        for r, color in ranges:
            x, y = self._xy(r, arc)
            self._add(pg.PlotCurveItem(x, y, pen=pg.mkPen(color, width=2, style=Qt.DashLine), antialias=True),
                      self._marker_items)

    def set_flipped(self, flipped: bool):
        """Seen from the radar: the image upside down, so the left and right sides swap."""
        self.flipped = flipped
        self.plot.invertY(flipped)
        self.plot.invertX(flipped)

    # ------------------------------------------------------------------ readout

    def _cell(self, x: float, y: float):
        if self.data is None or not self.angles.size:
            return None
        r = float(np.hypot(x, y))
        a = float(-np.degrees(np.arctan2(x, y)))
        if y < 0 or r > self.rmax or r < self.rmin:
            return None
        ai = int(np.abs(self.angles - a).argmin())
        ri = int(round((r - self.range_offset) / self.bin_length))
        if not 0 <= ri < self.data.shape[1]:
            return None
        if abs(self.angles[ai] - a) > max(np.degrees(self.sector_half), 15):
            return None
        return ai, ri, r, a

    def on_hover(self):
        cell = None if self.hover is None else self._cell(*self.hover)
        if cell is None:
            self.set_readout("")
            return
        ai, ri, r, a = cell
        self.set_readout(f"Range <b style='color:{th.TEXT}'>{self.range_vec[ri]:.2f} m</b> &nbsp; "
                         f"Beam <b style='color:{th.TEXT}'>{self.angles[ai]:g}°</b> &nbsp; "
                         f"<b style='color:{th.TEXT}'>{fmt_value(float(self.data[ai, ri]), '{:.1f}')} dB</b>")

    def on_click(self, x: float, y: float, button):
        cell = self._cell(x, y) if button == Qt.LeftButton else None
        if cell is not None:
            self.clicked.emit(float(self.range_vec[cell[1]]), float(self.angles[cell[0]]))
