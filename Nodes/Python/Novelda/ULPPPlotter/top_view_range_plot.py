# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

import numpy as np
import pyqtgraph as pg
from dataclasses import dataclass

from NoveldaUtils.plotui import theme as th

def xy_to_radar(x, y):
    return y, x # "y" axis is already inverted in pyqtgraph

def polar_to_xy(r, theta):
    return r * np.cos(theta), r * np.sin(theta)

@dataclass
class DetectionArc:
    """The half circle and the range tag of one detection."""
    radius: float
    line: pg.PlotDataItem
    tag: pg.TextItem

    def set_visible(self, visible: bool):
        self.line.setVisible(visible)
        self.tag.setVisible(visible)


class TopViewRangePlot:
    def __init__(self):

        self.graphics_lay_w = pg.GraphicsLayoutWidget()
        self.graphics_lay_w.setBackground(th.PLOT_BG)
        self.plot: pg.PlotItem = self.graphics_lay_w.addPlot()

        self.zone_no_det_color = None
        self.zone_det_color = None
        self.det_line_color = None
        self.zone_rmin = None
        self.zone_rmax = None

        self.zone_det_color_brush = None
        self.zone_det_color_pen = None

        self.zone_no_det_color_brush = None
        self.zone_no_det_color_pen = None

        self.half_circle_zone = None

        # not flipped, the orientation invert_top_view calls top view
        self.top_view = True
        self.plot.invertY(False)
        self.plot.invertX(True)

        # Configure plot
        self.plot.setMenuEnabled(False)
        self.plot.hideButtons()

        # more params
        self.det_line_pixel_width = 3

        # one arc per detection of a frame, made when a frame has more detections than any before
        self._detection_arcs: list[DetectionArc] = []
        # a half circle of radius 1 in plot coordinates, an arc is this times its radius
        theta = np.linspace(-np.pi / 2, np.pi / 2, 100)
        self._unit_arc_x, self._unit_arc_y = xy_to_radar(np.cos(theta), np.sin(theta))
        self.tag_rmin = None
        self.tag_rmax = None

        # made on demand, one entry per const line label + one for the detection arcs
        self.legend: pg.LegendItem = None
        self.const_lines: dict[str, pg.PlotDataItem] = {}
        self.const_tags: dict[str, pg.TextItem] = {}
        self.det_legend_item: pg.PlotDataItem = None

        # the same axes as the top view, the two views swap places and must be the same size
        th.style_plot(self.plot, "y", "m", "x", "m", grid=False)

        # set axis equal
        self.plot.setAspectLocked(True)
        self.plot.disableAutoRange()

    def init_plot(self,
                 zone_rmin,
                 zone_rmax,
                 zone_no_det_color=th.color_alpha(th.MUTED, 30),
                 zone_det_color=pg.mkColor((63, 185, 80, 70)),
                 det_line_color=pg.mkColor(th.GOOD)):
        
        self.zone_rmin = zone_rmin
        self.zone_rmax = zone_rmax
        self.zone_no_det_color = zone_no_det_color
        self.zone_det_color = zone_det_color
        self.det_line_color = det_line_color

        self.zone_det_color_brush = pg.mkBrush(self.zone_det_color)
        self.zone_det_color_pen = pg.mkPen(color=self.zone_det_color.darker(120), width=1)
        self.zone_no_det_color_brush = pg.mkBrush(self.zone_no_det_color)
        self.zone_no_det_color_pen = pg.mkPen(color=self.zone_no_det_color.darker(120), width=1)

        self._set_xylims()
        self.draw_fov_lines_with_tags(self.zone_rmin, self.zone_rmax)
        self._add_detection_legend_entry()

    def _set_xylims(self):
        scale = 1.2
        y_min = -0.5
        self.plot.setXRange(-self.zone_rmax*scale, self.zone_rmax*scale, padding=0)
        self.plot.setYRange(y_min, self.zone_rmax*scale, padding=0)

    def invert_top_view(self):
        if not self.top_view:
            self.plot.invertY(False)
            self.plot.invertX(True)
            self.top_view = True
        else:
            self.plot.invertY(True)
            self.plot.invertX(False)
            self.top_view = False

    def draw_fov_lines_with_tags(self, rmin, rmax):
        """
        Draws a half circle from rmin to rmax with default color=self.zone_no_det_color
        Color will change based on detection / no detection
        Also draws range labels at rmin and rmax positions.
        """
        # Create angles for half circle (-90 to 90 degrees for top-facing radar)
        num_points = 100
        theta = np.linspace(-np.pi / 2, np.pi / 2, num_points)

        # Outer arc (rmax) - from left to right
        x_outer = rmax * np.cos(theta)
        y_outer = rmax * np.sin(theta)

        # Inner arc (rmin) - from right to left (reversed to close the polygon)
        x_inner = rmin * np.cos(theta[::-1])
        y_inner = rmin * np.sin(theta[::-1])

        # Combine to form closed polygon: outer arc -> inner arc (reversed)
        x_polygon = np.concatenate([x_outer, x_inner])
        y_polygon = np.concatenate([y_outer, y_inner])

        # Convert to radar coordinates (swap x and y for top view)
        radar_x, radar_y = xy_to_radar(x_polygon, y_polygon)

        # Create polygon using QGraphicsPolygonItem
        from pyqtgraph.Qt.QtGui import QPolygonF
        from pyqtgraph.Qt.QtCore import QPointF

        polygon = QPolygonF([QPointF(float(radar_x[i]), float(radar_y[i])) for i in range(len(radar_x))])

        self.half_circle_zone = pg.QtWidgets.QGraphicsPolygonItem(polygon)
        self.half_circle_zone.setBrush(self.zone_no_det_color_brush)
        self.half_circle_zone.setPen(self.zone_no_det_color_pen)

        # Add to the plot's view box
        self.plot.addItem(self.half_circle_zone)

        # Add range labels at rmin and rmax (positioned at the top of each arc, i.e., theta=0)
        # In radar coordinates: x=0, y=radius (since xy_to_radar swaps x and y)
        rmin_label_x, rmin_label_y = xy_to_radar(0, rmin)
        rmax_label_x, rmax_label_y = xy_to_radar(0, rmax)

        # Create text items for range labels
        self.tag_rmin = pg.TextItem(text=f"{rmin:.2f} m", anchor=(0, 0), color=th.MUTED)
        self.tag_rmin.setPos(rmin_label_x, rmin_label_y)
        self.plot.addItem(self.tag_rmin)

        self.tag_rmax = pg.TextItem(text=f"{rmax:.2f} m", anchor=(0, 0), color=th.MUTED)
        self.tag_rmax.setPos(rmax_label_x, rmax_label_y)
        self.plot.addItem(self.tag_rmax)

    def _get_or_make_legend(self) -> pg.LegendItem:
        """the legend is made on the first entry, negative x offset puts it top right"""

        if self.legend is None:
            self.legend = self.plot.addLegend(offset=(-10, 10), labelTextColor=th.TEXT, labelTextSize="8pt",
                                              brush=pg.mkBrush(th.color_alpha(th.SURFACE, 215)),
                                              pen=pg.mkPen(th.BORDER))

        return self.legend

    def _add_detection_legend_entry(self):
        """
        Detection arcs are made and hidden per radius, so all of them share the one
        "Detection" entry: an empty line that draws nothing but carries the arc pen.
        """

        if self.det_legend_item is not None:
            return

        self.det_legend_item = pg.PlotDataItem(
            [], [], pen=pg.mkPen(color=self.det_line_color, width=self.det_line_pixel_width)
        )
        self.plot.addItem(self.det_legend_item)
        self._get_or_make_legend().addItem(self.det_legend_item, "Detection")

    def add_const_line(self,
                       radius: float,
                       color=pg.mkColor((255, 255, 255, 255)),
                       label: str = "",
                       px_width: int = 2) -> pg.PlotDataItem:
        """
        Draws a half circle at a fixed radius and gives it a legend entry and a range tag
        in the line color. Calling it again with the same label replaces the old line,
        so a moving threshold can just be re-added.
        """

        if not label:
            label = f"{radius:.2f} m"

        # replace the line that already sits under this label
        self.remove_const_line(label)

        self._get_or_make_legend()

        theta = np.linspace(-np.pi / 2, np.pi / 2, 100)
        x_arc, y_arc = polar_to_xy(radius, theta)
        radar_x, radar_y = xy_to_radar(x_arc, y_arc)

        line = pg.PlotDataItem(radar_x, radar_y, pen=pg.mkPen(color=color, width=px_width), name=label)
        self.plot.addItem(line)

        # addItem already registers named items, this only catches it if it didn't
        if self.legend.getLabel(line) is None:
            self.legend.addItem(line, label)

        # range tag at the arc end opposite to the zone tags, so they don't overlap
        tag = pg.TextItem(text=f"{radius:.2f} m", anchor=(0, 0), color=color)
        tag_x, tag_y = xy_to_radar(0, -radius)
        tag.setPos(tag_x, tag_y)
        self.plot.addItem(tag)

        self.const_lines[label] = line
        self.const_tags[label] = tag
        return line

    def remove_const_line(self, label: str):
        """Drops the const line, its tag and its legend entry, no-op if there is none"""

        tag = self.const_tags.pop(label, None)
        if tag is not None:
            self.plot.removeItem(tag)

        line = self.const_lines.pop(label, None)

        if line is None:
            return

        if self.legend is not None:
            self.legend.removeItem(line)

        self.plot.removeItem(line)

    def _set_zone_detection_state(self, detected: bool):
        """
        Update the zone color based on detection state.
        """
        if self.half_circle_zone is not None:
            brush = self.zone_det_color_brush if detected else self.zone_no_det_color_brush
            pen = self.zone_det_color_pen if detected else self.zone_no_det_color_pen
            self.half_circle_zone.setBrush(brush)
            self.half_circle_zone.setPen(pen)


    def _draw_detection_half_circle_lines(self, radii):
        """A half circle with a range tag at each of the radii. The arcs are used again for the
        next frame, an arc only gets new points when its radius changes."""
        radii = sorted({float(r) for r in radii if r is not None})

        while len(self._detection_arcs) < len(radii):
            line = pg.PlotDataItem(pen=pg.mkPen(color=self.det_line_color, width=self.det_line_pixel_width))
            tag = pg.TextItem(anchor=(0.5, 1), color=th.TEXT)
            self.plot.addItem(line)
            self.plot.addItem(tag)
            self._detection_arcs.append(DetectionArc(radius=None, line=line, tag=tag))

        for arc, radius in zip(self._detection_arcs, radii):
            if arc.radius != radius:
                arc.radius = radius
                arc.line.setData(self._unit_arc_x * radius, self._unit_arc_y * radius)
                arc.tag.setText(f"{radius:.2f} m")
                arc.tag.setPos(*xy_to_radar(radius, 0))
            arc.set_visible(True)

        for arc in self._detection_arcs[len(radii):]:
            arc.set_visible(False)

    def update_plot(self, detection_radius: float | list[float] | None, detected: bool):
        """
        Call this method when new data arrives to update the plot.
        :param detection_radius: Radius (or list/array of radii) of detection.
                                 None or an empty list if no detection.
        :param detected: Boolean indicating if detection is present
        """
        if detection_radius is None:
            radii = ()
        elif np.isscalar(detection_radius):
            radii = (detection_radius,)
        else:
            radii = detection_radius

        self._set_zone_detection_state(detected)
        self._draw_detection_half_circle_lines(radii)
