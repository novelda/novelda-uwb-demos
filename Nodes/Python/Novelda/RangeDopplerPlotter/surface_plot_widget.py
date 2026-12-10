# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from enum import IntEnum
from dataclasses import dataclass
import pyqtgraph as pg
import pyqtgraph.opengl as gl
import numpy as np

from OpenGL.GL import (
    glEnableClientState, glDisableClientState, glVertexPointerf,
    glColorPointerf, glNormalPointerf, glColor4f, glDrawArrays, glDrawElements,
    GL_VERTEX_ARRAY, GL_COLOR_ARRAY, GL_NORMAL_ARRAY, GL_TRIANGLES, GL_UNSIGNED_INT,
    glGetDoublev, glGetIntegerv, glGenTextures, glBindTexture, glTexParameteri, glTexImage2D,
    glEnable, glDisable, glMatrixMode, glPushMatrix, glPopMatrix, glLoadIdentity, glOrtho,
    glBegin, glEnd, glTexCoord2f, glVertex2f,
    GL_MODELVIEW_MATRIX, GL_PROJECTION_MATRIX, GL_VIEWPORT, GL_MODELVIEW, GL_PROJECTION, GL_QUADS,
    GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_TEXTURE_MAG_FILTER, GL_NEAREST, GL_RGBA, GL_UNSIGNED_BYTE,
    GL_DEPTH_TEST, GL_BLEND, GL_CULL_FACE, GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA
)
from pyqtgraph.Qt import QtCore, QtGui

QKeys = QtCore.Qt.Key

from pyqtgraph.opengl.GLGraphicsItem import GLGraphicsItem


USED_KEYS = (QKeys.Key_Space, QKeys.Key_Left, QKeys.Key_Right,
             QKeys.Key_R, QKeys.Key_W, QKeys.Key_A, QKeys.Key_S, QKeys.Key_D,
             QKeys.Key_X, QKeys.Key_Z, QKeys.Key_Y)


class AxisConfig:
    """Configuration for a plot axis."""
    def __init__(self, name, unit, min_val, max_val, num_bins):
        self.name = name
        self.unit = unit
        self.min_val = np.float64(min_val)
        self.max_val = np.float64(max_val)
        self.num_bins = num_bins

        self.curr_min_val = np.float64(self.min_val)
        self.curr_max_val = np.float64(self.max_val)
    
    def bin2val(self, binval):
        return (binval / (self.num_bins-1)) * (self.max_val - self.min_val) + self.min_val

    def val2bin(self, val):
        """Remember, it returns float"""
        return (val - self.min_val) / (self.max_val - self.min_val) * (self.num_bins-1)

class NoArrowGLViewWidget(gl.GLViewWidget):

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._pick_callback = None  # set by Matrix3DPlot
        self._press_callback = None

    def keyPressEvent(self, event: pg.QtGui.QKeyEvent):
        if event.key() in USED_KEYS:
            self._press_callback(event)
            return
        super().keyPressEvent(event)
    
    def mousePressEvent(self, event: pg.QtGui.QMouseEvent):
        if (event.button() == QtCore.Qt.MouseButton.RightButton):
            self._pick_callback(event)
            event.accept()
            return
        
        super().mousePressEvent(event)
    
    def wheelEvent(self, event: pg.QtGui.QWheelEvent):
        if self.parent_plot.curr_cam_state != CameraState.DEFAULT:
            event.accept()
            return
        super().wheelEvent(event)

    def mouseMoveEvent(self, event: pg.QtGui.QMouseEvent):
        # disable panning with ctrl + left click
        if (event.buttons() & QtCore.Qt.MouseButton.LeftButton and
            event.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier):
            event.accept()
            return

        if (event.buttons() & QtCore.Qt.MouseButton.LeftButton and
            self.parent_plot.curr_cam_state != CameraState.DEFAULT):
            event.accept()
            return
        
        super().mouseMoveEvent(event)

# where the three value labels of an axis are: the lowest, the middle and the highest shown value
LABEL_FRACTIONS = (0.0, 0.5, 1.0)


class ValueLabel(GLGraphicsItem):
    """A text at a point of the 3D scene, drawn flat on the screen in screen pixels. anchor is the
    point of the text that is at the point of the scene, like the anchor of pg.TextItem: (0, 0) is
    the top left corner of the text and (1, 1) the bottom right corner. The text is a texture,
    because pyqtgraph's GLTextItem draws with a QPainter inside paintGL, which spoils the next
    frames and leaves the text out of screenshots."""

    GAP = 4  # pixels between the point and the text

    def __init__(self, font: QtGui.QFont, color):
        super().__init__()
        self.font = QtGui.QFont(font)
        self.color = QtGui.QColor(color)
        self.text = ""
        self.pos = (0.0, 0.0, 0.0)
        self.anchor = (0.0, 0.0)
        self._image: QtGui.QImage = None
        self._texture = None
        self._uploaded = False
        # no depth test and drawn after the surface and the lines, so the text is on top of them
        self.setGLOptions({GL_DEPTH_TEST: False, GL_BLEND: True, GL_CULL_FACE: False,
                           'glBlendFunc': (GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)})
        self.setDepthValue(10)

    def set_text(self, text: str):
        if text != self.text:
            self.text = text
            self._image = None
            self.update()

    def place(self, pos, anchor):
        self.pos, self.anchor = pos, anchor
        self.update()

    def _render_text(self, dpr: float) -> QtGui.QImage:
        metrics = QtGui.QFontMetricsF(self.font)
        image = QtGui.QImage(int(np.ceil((metrics.horizontalAdvance(self.text) + 2) * dpr)),
                             int(np.ceil(metrics.height() * dpr)), QtGui.QImage.Format_RGBA8888)
        image.setDevicePixelRatio(dpr)
        image.fill(QtCore.Qt.transparent)
        painter = QtGui.QPainter(image)
        painter.setFont(self.font)
        painter.setPen(self.color)
        painter.drawText(QtCore.QPointF(1, metrics.ascent()), self.text)
        painter.end()
        return image

    def paint(self):
        if not self.text:
            return
        dpr = self.view().devicePixelRatioF()
        if self._image is None or self._image.devicePixelRatio() != dpr:
            self._image = self._render_text(dpr)
            self._uploaded = False
        modelview = np.asarray(glGetDoublev(GL_MODELVIEW_MATRIX)).T
        projection = np.asarray(glGetDoublev(GL_PROJECTION_MATRIX)).T
        x, y, _, w = projection @ modelview @ np.append(self.pos, 1.0)
        if w <= 0:
            return  # behind the camera
        # the viewport and the image are in device pixels, a texel on a pixel keeps the text sharp
        _, _, vw, vh = glGetIntegerv(GL_VIEWPORT)
        iw, ih = self._image.width(), self._image.height()
        ax, ay = self.anchor
        gap = self.GAP * dpr
        left = round((1 + x / w) * vw / 2 - ax * iw + (1 - 2 * ax) * gap)
        top = round((1 - y / w) * vh / 2 - ay * ih + (1 - 2 * ay) * gap)

        self.setupGLState()
        if self._texture is None:
            self._texture = glGenTextures(1)
        glEnable(GL_TEXTURE_2D)
        glBindTexture(GL_TEXTURE_2D, self._texture)
        if not self._uploaded:
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST)
            glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, iw, ih, 0, GL_RGBA, GL_UNSIGNED_BYTE,
                         bytes(self._image.constBits()))
            self._uploaded = True
        glMatrixMode(GL_PROJECTION)
        glPushMatrix()
        glLoadIdentity()
        glOrtho(0, vw, vh, 0, -1, 1)
        glMatrixMode(GL_MODELVIEW)
        glPushMatrix()
        glLoadIdentity()
        glColor4f(1, 1, 1, 1)
        glBegin(GL_QUADS)
        for tx, ty in ((0, 0), (1, 0), (1, 1), (0, 1)):
            glTexCoord2f(tx, ty)
            glVertex2f(left + tx * iw, top + ty * ih)
        glEnd()
        glPopMatrix()
        glMatrixMode(GL_PROJECTION)
        glPopMatrix()
        glMatrixMode(GL_MODELVIEW)
        glBindTexture(GL_TEXTURE_2D, 0)
        glDisable(GL_TEXTURE_2D)

    # No __del__ that deletes the texture: the garbage collector runs it at any time, with the
    # OpenGL context of another plot current, and the texture number then deletes a label of that
    # plot. The texture is freed with the context of its own plot, like pyqtgraph's GLImageItem.

class ClippedGLSurfacePlotItem(gl.GLSurfacePlotItem):
    """GLSurfacePlotItem with axis-aligned XY clipping rectangle in item-local coords."""
    def __init__(self, *args, **kwargs):
        # flat uint32 face indexes for glDrawElements and the faces array they are made from
        self._faces_src = None
        self._faces_flat = None
        super().__init__(*args, **kwargs)
        self._clip_rect = None  # (xmin, xmax, ymin, ymax) in item-local coords

    def setData(self, x=None, y=None, z=None, colors=None):
        super().setData(x=x, y=y, z=z, colors=colors)
        # GLSurfacePlotItem makes the vertex array as float64, MeshData.setVertexes then casts
        # it to a new float32 array on every call (0.5 ms for 192 x 512 bins). The next calls
        # write into this float32 array, and MeshData uses it without a copy.
        if self._vertexes is not None and self._vertexes.dtype != np.float32:
            self._vertexes = self._vertexes.astype(np.float32)

    def set_clip_rect(self, xmin, xmax, ymin, ymax):
        self._clip_rect = (float(xmin), float(xmax), float(ymin), float(ymax))
        self.update()

    def _paint_mesh(self):
        """GLMeshItem.paint of pyqtgraph 0.13.7, but the face indexes are converted only when
        the faces change. GLMeshItem.paint makes two new copies of them on every paint
        (1.3 ms for 192 x 512 bins). The faces change only with the shape of the data."""
        # this copy does not draw edges, GLMeshItem.paint does
        if self.opts['drawEdges']:
            return super().paint()

        self.setupGLState()

        self.parseMeshData()

        if not self.opts['drawFaces']:
            return

        faces = self.faces
        if faces is not None and faces is not self._faces_src:
            self._faces_src = faces
            self._faces_flat = faces.astype(np.uint32).ravel()

        with self.shader():
            verts = self.vertexes
            norms = self.normals
            color = self.colors
            if verts is None:
                return
            glEnableClientState(GL_VERTEX_ARRAY)
            try:
                glVertexPointerf(verts)

                if self.colors is None:
                    color = self.opts['color']
                    if isinstance(color, QtGui.QColor):
                        glColor4f(*color.getRgbF())
                    else:
                        glColor4f(*color)
                else:
                    glEnableClientState(GL_COLOR_ARRAY)
                    glColorPointerf(color)

                if norms is not None:
                    glEnableClientState(GL_NORMAL_ARRAY)
                    glNormalPointerf(norms)

                if faces is None:
                    glDrawArrays(GL_TRIANGLES, 0, np.prod(verts.shape[:-1]))
                else:
                    glDrawElements(GL_TRIANGLES, self._faces_flat.shape[0], GL_UNSIGNED_INT, self._faces_flat)
            finally:
                glDisableClientState(GL_NORMAL_ARRAY)
                glDisableClientState(GL_VERTEX_ARRAY)
                glDisableClientState(GL_COLOR_ARRAY)

    def paint(self):
        if self._clip_rect is None:
            return self._paint_mesh()

        from OpenGL.GL import (
            glClipPlane, glEnable, glDisable,
            GL_CLIP_PLANE0, GL_CLIP_PLANE1, GL_CLIP_PLANE2, GL_CLIP_PLANE3
        )
        xmin, xmax, ymin, ymax = self._clip_rect

        # Keep points where all plane equations >= 0
        planes = [
            (GL_CLIP_PLANE0, (+1.0, 0.0, 0.0, -xmin)),  # x - xmin >= 0
            (GL_CLIP_PLANE1, (-1.0, 0.0, 0.0, +xmax)),  # xmax - x >= 0
            (GL_CLIP_PLANE2, (0.0, +1.0, 0.0, -ymin)),  # y - ymin >= 0
            (GL_CLIP_PLANE3, (0.0, -1.0, 0.0, +ymax)),  # ymax - y >= 0
        ]

        try:
            for enum, (a,b,c,d) in planes:
                glClipPlane(enum, (a, b, c, d))
                glEnable(enum)
            self._paint_mesh()
        finally:
            for enum, _ in planes:
                glDisable(enum)

class SurfaceMark:
    """The point marked with a right click and the two lines through it."""
    def __init__(self):
        self.xbin: int = -1
        self.ybin: int = -1
        self.zval: float = -1e10
        self.line: ClippedGLLinePlotItem = None

    @property
    def shown(self) -> bool:
        return self.line is not None and self.line.visible()

class ClippedGLLinePlotItem(gl.GLLinePlotItem):
    """GLLinePlotItem with axis-aligned XY clipping rectangle in item-local coords."""

    def set_clip_rect(self, xmin, xmax, ymin, ymax):
        self._clip_rect = (float(xmin), float(xmax), float(ymin), float(ymax))
        self.update()

    def paint(self):
        if not hasattr(self, '_clip_rect'):
            self._clip_rect = None

        if self._clip_rect is None:
            return super().paint()

        from OpenGL.GL import (
            glClipPlane, glEnable, glDisable,
            GL_CLIP_PLANE0, GL_CLIP_PLANE1, GL_CLIP_PLANE2, GL_CLIP_PLANE3
        )
        xmin, xmax, ymin, ymax = self._clip_rect

        # Keep points where all plane equations >= 0
        planes = [
            (GL_CLIP_PLANE0, (+1.0, 0.0, 0.0, -xmin)),  # x - xmin >= 0
            (GL_CLIP_PLANE1, (-1.0, 0.0, 0.0, +xmax)),  # xmax - x >= 0
            (GL_CLIP_PLANE2, (0.0, +1.0, 0.0, -ymin)),  # y - ymin >= 0
            (GL_CLIP_PLANE3, (0.0, -1.0, 0.0, +ymax)),  # ymax - y >= 0
        ]

        try:
            for enum, (a,b,c,d) in planes:
                glClipPlane(enum, (a, b, c, d))
                glEnable(enum)
            super().paint()
        finally:
            for enum, _ in planes:
                glDisable(enum)

class CameraState(IntEnum):
    ORTHO_X = 0
    ORTHO_Y = 1
    ORTHO_Z = 2
    DEFAULT = 3

@dataclass
class CameraSetup:
    distance: float
    azimuth: float
    elevation: float
    fov: float
    # the point the camera looks at
    center: tuple = (0.0, 0.0, 0.0)

class Matrix3DPlot(object):
    def __init__(self, 
                 x_axis_config: AxisConfig,
                 y_axis_config: AxisConfig, 
                 z_axis_config: AxisConfig,
                 camera_distance=35,
                 camera_azimuth=-45,
                 background_color="#024254",
                 cmap: pg.ColorMap = None,
                 text_color="#FFFFFF",
                 font: QtGui.QFont = None):

        self.initialized = False

        # the plots of a MapGrid share their axis configs, so they show the same limits
        self.x_axis = x_axis_config
        self.y_axis = y_axis_config
        self.z_axis = z_axis_config

        self.camera_distance = camera_distance
        self.camera_azimuth = camera_azimuth
        
        self.local_view = NoArrowGLViewWidget()
        self.local_view.setBackgroundColor(background_color)

        self.local_view._pick_callback = self.click_plot_info_label
        self.local_view._press_callback = self.hotkey_callback
        self.local_view.parent_plot = self

        self.data_view = None

        self.things_to_trans: list[GLGraphicsItem] = []

        self.wireframe_line: ClippedGLLinePlotItem = None
        self.wireframe_data: np.ndarray = None
        self.wireframe_on = False
        # views of the Z values of the row and column lines in wireframe_data
        self.wire_rows_z: np.ndarray = None
        self.wire_cols_z: np.ndarray = None

        self.surface_mark: SurfaceMark = SurfaceMark()

        self.current_data: np.ndarray = None

        # the value labels of each axis, at LABEL_FRACTIONS of the shown range
        self.x_labels: list[ValueLabel] = []
        self.y_labels: list[ValueLabel] = []
        self.z_labels: list[ValueLabel] = []
        self.text_color = text_color
        self.font = font if font is not None else QtGui.QFont()

        self.color_bar_glimg: gl.GLImageItem = None
        self.colorbar_trans_dct: dict[CameraState, pg.Transform3D] = {}
        self.cmap: pg.ColorMap = None
        # RGB colors from 0 to 1, from the lowest to the highest shown value
        self.lut: np.ndarray = None
        self.set_colormap(cmap if cmap is not None else pg.colormap.get("viridis"))

        # called with the (x, y, z) values of the marked point, and with None when the mark is removed
        self.mark_changed = lambda values: None

        self.camera_setups: dict[CameraState, CameraSetup] = {
            # these two look a little to the side of the color bar, so its labels fit in the view
            CameraState.ORTHO_X: CameraSetup(distance=3000*5, azimuth=-90, elevation=0, fov=0.1, center=(2.5, 0, 0)),
            CameraState.ORTHO_Y: CameraSetup(distance=3000*5, azimuth=0, elevation=0, fov=0.1, center=(0, 2.5, 0)),
            CameraState.ORTHO_Z: CameraSetup(distance=5600*5, azimuth=0, elevation=90, fov=0.1),
            CameraState.DEFAULT: CameraSetup(distance=self.camera_distance, azimuth=self.camera_azimuth, elevation=28, fov=60),
        }

        self.curr_cam_state = CameraState.DEFAULT

        self.non_clipped_curr_data = None

    def hotkey_callback(self, event: pg.QtGui.QKeyEvent):
        if event.key() == QKeys.Key_W:
            self.place_surface_mark(self.surface_mark.xbin-1, self.surface_mark.ybin)
        if event.key() == QKeys.Key_A:
            self.place_surface_mark(self.surface_mark.xbin, self.surface_mark.ybin-1)
        if event.key() == QKeys.Key_S:
            self.place_surface_mark(self.surface_mark.xbin+1, self.surface_mark.ybin)
        if event.key() == QKeys.Key_D:
            self.place_surface_mark(self.surface_mark.xbin, self.surface_mark.ybin+1)
    
    def world2data(self, pos: np.ndarray):
        """3D point convert"""
        if self._xscale_world is None:
            raise Exception("No saved transform for world2data conversion.")
        return np.array([
            (pos[0] - self._xtrans_world) / self._xscale_world,
            (pos[1] - self._ytrans_world) / self._yscale_world,
            (pos[2] - self._ztrans_world) / self._zscale_world,
        ])

    def _qmat4_to_np(self, m: QtGui.QMatrix4x4) -> np.ndarray:
        """Convert QMatrix4x4 to numpy 4x4 (float64) honoring column-major storage."""
        return np.array(m.data(), dtype=float).reshape((4, 4), order='F')

    def get_ray(self, x_coord: int, y_coord: int) -> tuple[np.ndarray, np.ndarray]:
        """
        Return (origin, direction) in world space for a click at widget-local pixel (x_coord, y_coord).
        The viewport is in device pixels, so the mouse position is scaled with the device pixel ratio.
        """
        dpr = self.local_view.devicePixelRatioF()
        phys_x = x_coord * dpr
        phys_y = y_coord * dpr

        x0, y0, width, height = self.local_view.getViewport()

        nx = ((phys_x - x0) / width) * 2.0 - 1.0
        ny = 1.0 - ((phys_y - y0) / height) * 2.0  # flip Y

        proj = self._qmat4_to_np(self.local_view.projectionMatrix())
        view = self._qmat4_to_np(self.local_view.viewMatrix())

        inv_view = np.linalg.inv(view)
        inv_pv = np.linalg.inv(proj @ view)

        near_ndc = np.array([nx, ny, -1.0, 1.0])
        far_ndc  = np.array([nx, ny,  1.0, 1.0])

        near_world = inv_pv @ near_ndc
        far_world  = inv_pv @ far_ndc
        near_world /= near_world[3]
        far_world  /= far_world[3]

        cam_world = (inv_view @ np.array([0.0, 0.0, 0.0, 1.0]))[:3]
        direction = far_world[:3] - cam_world
        direction /= np.linalg.norm(direction)
        return cam_world, direction
    
    def click_plot_info_label(self, event: pg.QtGui.QMouseEvent):

        min_dist = 1.5
        
        pos = event.position() if hasattr(event, "position") else event.pos()
        xbin, ybin, zval, closest_dist = self.get_point_of_click_surface(int(pos.x()), int(pos.y()), min_dist=min_dist)

        if closest_dist > 5:
            self.remove_surface_mark()
            return

        if xbin is None or xbin < self.x_axis.val2bin(self.x_axis.curr_min_val) or xbin >= self.x_axis.val2bin(self.x_axis.curr_max_val) or \
            ybin is None or ybin < self.y_axis.val2bin(self.y_axis.curr_min_val) or ybin >= self.y_axis.val2bin(self.y_axis.curr_max_val):
            self.remove_surface_mark()
            return
        
        self.place_surface_mark(int(xbin), int(ybin))
    
    def place_surface_mark(self, xbin: int, ybin: int, even_if_same=False):
        if self.current_data is None:
            return
        
        if xbin < 0 or xbin >= self.x_axis.num_bins or ybin < 0 or ybin >= self.y_axis.num_bins:
            return

        zval = self.current_data[xbin, ybin]

        if (self.surface_mark.xbin == xbin and self.surface_mark.ybin == ybin and self.surface_mark.zval == zval
                and self.surface_mark.shown and not even_if_same):
            return
        
        xminbin = int(np.ceil(self.x_axis.val2bin(self.x_axis.curr_min_val)))
        xmaxbin = int(self.x_axis.val2bin(self.x_axis.curr_max_val))
        yminbin = int(np.ceil(self.y_axis.val2bin(self.y_axis.curr_min_val)))
        ymaxbin = int(self.y_axis.val2bin(self.y_axis.curr_max_val))

        xbin = np.clip(xbin, xminbin, xmaxbin)
        ybin = np.clip(ybin, yminbin, ymaxbin)
        zval = self.current_data[xbin, ybin]

        self.surface_mark.xbin = xbin
        self.surface_mark.ybin = ybin
        self.surface_mark.zval = zval
        was_shown = self.surface_mark.shown

        # Vectorized generation of line data (one row, separator, one column)
        x_bins = self.x_axis.num_bins
        y_bins = self.y_axis.num_bins

        # Row (vary x, fixed ybin)
        x_idx = np.arange(x_bins, dtype=np.float32)
        row_z = self.current_data[:, ybin].astype(np.float32) + 0.1
        row = np.column_stack((x_idx,
                       np.full(x_bins, ybin, dtype=np.float32),
                       row_z))

        # Column (vary y, fixed xbin)
        y_idx = np.arange(y_bins, dtype=np.float32)
        col_z = self.current_data[xbin, :].astype(np.float32) + 0.1
        col = np.column_stack((np.full(y_bins, xbin, dtype=np.float32),
                       y_idx,
                       col_z))

        # Separator
        sep = np.array([[np.nan, np.nan, np.nan]], dtype=np.float32)

        # Concatenate
        line_data = np.vstack((row, sep, col))

        if self.surface_mark.line is not None:
            self.surface_mark.line.setData(pos=line_data)
            self.surface_mark.line.show()
        else:
            self.surface_mark.line = ClippedGLLinePlotItem(pos=line_data,
                                                       color=(0, 1, 0, 1),
                                                       width=2,
                                                       antialias=True,
                                                       mode='line_strip',
                                                       glOptions='opaque')

            self.local_view.addItem(self.surface_mark.line)
            self.things_to_trans.append(self.surface_mark.line)

        self.surface_mark.line.set_clip_rect(self.x_axis.val2bin(self.x_axis.curr_min_val)-0.1,
                                            self.x_axis.val2bin(self.x_axis.curr_max_val)+0.1,
                                            self.y_axis.val2bin(self.y_axis.curr_min_val)-0.1,
                                            self.y_axis.val2bin(self.y_axis.curr_max_val)+0.1)

        self.mark_changed((float(self.x_axis.bin2val(xbin)), float(self.y_axis.bin2val(ybin)), float(zval)))
        # a new or hidden line gets the transform of the data, a shown one already has it
        if not was_shown:
            self.scale_data_view()

    def remove_surface_mark(self):
        if self.surface_mark.line is None:
            return

        self.surface_mark.line.hide()
        self.mark_changed(None)

    def get_point_of_click_surface(self, screen_x, screen_y, min_dist=1.0, prefer_frontmost=True):
        """
        Return (x_bin, y_bin, z_val, distance_to_ray).
        
        Selection logic:
        1. Compute perpendicular distance of every surface point to the pick ray.
        2. If prefer_frontmost is True:
            - Form a mask of points with perpendicular distance <= min_dist and t >= 0 (in front of camera).
            - If any, choose the one with smallest t (closest to camera along the ray).
        3. Fallback: if no masked points, choose globally closest perpendicular distance (original behavior).
        """
        if not self.initialized or self.current_data is None:
            return (None, None, None, np.inf)

        rayorg, raydir = self.get_ray(screen_x, screen_y)

        # Transform to data space
        rayorg = self.world2data(rayorg)
        scale_vec = np.array([1.0 / self._xscale_world,
                              1.0 / self._yscale_world,
                              1.0 / self._zscale_world])
        raydir = raydir * scale_vec
        raydir /= np.linalg.norm(raydir)

        xp = self.data_view._x  # (Nx,)
        yp = self.data_view._y  # (Ny,)
        zp = self.data_view._z  # (Nx,Ny)

        ox, oy, oz = rayorg
        dx, dy, dz = raydir

        vx = xp[:, None] - ox            # (Nx,1)
        vy = yp[None, :] - oy            # (1,Ny)
        vz = zp - oz                     # (Nx,Ny)

        t = vx * dx + vy * dy + vz * dz  # projection scalar (Nx,Ny)

        px = vx - t * dx
        py = vy - t * dy
        pz = vz - t * dz
        dist2 = px*px + py*py + pz*pz

        # Default: closest perpendicular distance
        imin_global = np.argmin(dist2)
        gx, gy = np.unravel_index(imin_global, dist2.shape)

        chosen_xi, chosen_yi = gx, gy

        if prefer_frontmost:
            thresh2 = min_dist * min_dist
            # Points within tube & in front (t >= 0)
            mask = (dist2 <= thresh2) & (t >= 0)
            if np.any(mask):
                # Among masked points choose smallest t (closest to camera)
                masked_t = t[mask]
                # Indices of masked points
                idxs = np.where(mask)
                imin_local = np.argmin(masked_t)
                chosen_xi = idxs[0][imin_local]
                chosen_yi = idxs[1][imin_local]

        d2 = dist2[chosen_xi, chosen_yi]
        return xp[chosen_xi], yp[chosen_yi], zp[chosen_xi, chosen_yi], float(np.sqrt(d2))

    def wireframe_change_state(self, checked: bool):
        if self.wireframe_line is None:
            return
        
        self.wireframe_on = checked

        # without data the wireframe is a flat grid at the placeholder height, update_data shows it
        if checked and self.current_data is not None:
            self.update_wireframe()
            self.wireframe_line.show()
        else:
            self.wireframe_line.hide()

    def reset_camera(self):
        """Back to the camera of a new plot: the first angle and distance, looking at the middle
        of the surface. switch_cam_state(DEFAULT) keeps the angle the user turned to."""
        self.camera_setups[CameraState.DEFAULT] = CameraSetup(
            distance=self.camera_distance, azimuth=self.camera_azimuth, elevation=28, fov=60)
        self.switch_cam_state(CameraState.DEFAULT, keep_current=False)

    def switch_cam_state(self, newstate: CameraState, keep_current=True):

        if keep_current and self.curr_cam_state == CameraState.DEFAULT and not self.current_data is None:
            self.camera_setups[CameraState.DEFAULT].azimuth = self.local_view.opts['azimuth']
            self.camera_setups[CameraState.DEFAULT].elevation = self.local_view.opts['elevation']
            self.camera_setups[CameraState.DEFAULT].distance = self.local_view.opts['distance']
            center = self.local_view.opts['center']
            self.camera_setups[CameraState.DEFAULT].center = (center.x(), center.y(), center.z())

        camsetup = self.camera_setups[newstate]
        self.local_view.setCameraPosition(
            pos=QtGui.QVector3D(*camsetup.center),
            azimuth=camsetup.azimuth,
            elevation=camsetup.elevation,
            distance=camsetup.distance)
        self.local_view.opts['fov'] = camsetup.fov
        self.curr_cam_state = newstate

        self.scale_data_view()
        self._place_labels()

    def draw_wireframe(self):
        color = (0.6, 0.6, 0.6, 1)
        width = 1

        x_bins = self.x_axis.num_bins
        y_bins = self.y_axis.num_bins

        # one line per y bin with x_bins points, then one line per x bin with y_bins points.
        # A NaN point after each line separates it from the next one.
        num_row_points = y_bins * (x_bins + 1)
        self.wireframe_data = np.full((num_row_points + x_bins * (y_bins + 1), 3), np.nan, dtype=np.float32)

        rows = self.wireframe_data[:num_row_points].reshape(y_bins, x_bins + 1, 3)[:, :x_bins]
        rows[..., 0] = np.arange(x_bins, dtype=np.float32)
        rows[..., 1] = np.arange(y_bins, dtype=np.float32)[:, np.newaxis]
        rows[..., 2] = 10.0  # placeholder Z

        cols = self.wireframe_data[num_row_points:].reshape(x_bins, y_bins + 1, 3)[:, :y_bins]
        cols[..., 0] = np.arange(x_bins, dtype=np.float32)[:, np.newaxis]
        cols[..., 1] = np.arange(y_bins, dtype=np.float32)
        cols[..., 2] = 10.0  # placeholder Z

        # update_wireframe writes the data into these views, no index arrays and no loops
        self.wire_rows_z = rows[..., 2]
        self.wire_cols_z = cols[..., 2]

        self.wireframe_line = ClippedGLLinePlotItem(pos=self.wireframe_data,
                                                color=color,
                                                width=width,
                                                antialias=True,
                                                mode='line_strip',
                                                glOptions='opaque')
        
        self.local_view.addItem(self.wireframe_line)
        self.wireframe_line.hide()

        self.things_to_trans.append(self.wireframe_line)
    
    def update_wireframe(self):
        if self.current_data is None or self.wireframe_line is None:
            return

        # row line yi is current_data[:, yi], column line xi is current_data[xi, :]
        np.add(self.current_data.T, 0.1, out=self.wire_rows_z)
        np.add(self.current_data, 0.1, out=self.wire_cols_z)

        self.set_clip_wireframe()
        # Push updated positions
        self.wireframe_line.setData(pos=self.wireframe_data)
    
    def set_clip_wireframe(self):
        if self.wireframe_line is not None:
            self.wireframe_line.set_clip_rect(self.x_axis.val2bin(self.x_axis.curr_min_val)-0.1,
                                             self.x_axis.val2bin(self.x_axis.curr_max_val)+0.1,
                                             self.y_axis.val2bin(self.y_axis.curr_min_val)-0.1,
                                             self.y_axis.val2bin(self.y_axis.curr_max_val)+0.1)
    
    def set_clip_rect_local(self, xmin, xmax, ymin, ymax):
        if self.data_view is not None:
            self.data_view.set_clip_rect(xmin, xmax, ymin, ymax)

    def initialize_plot(self):
        """Initialize the 3D plot with grids, labels, and colorbar."""
        if self.initialized:
            return

        x_bins = self.x_axis.num_bins
        y_bins = self.y_axis.num_bins
        
        self._add_grids()
        self._add_colorbar()
        self._add_axis_labels()

        # Set camera position, it places the labels and the color bar for it
        self.switch_cam_state(CameraState.DEFAULT)
        
        # Create surface plot item
        x = np.arange(x_bins)
        y = np.arange(y_bins)
        
        self.data_view = ClippedGLSurfacePlotItem(
            x=x,
            y=y,
            smooth=True,
            computeNormals=False
        )

        self.data_view.setGLOptions('opaque')

        self.things_to_trans.append(self.data_view)

        self.local_view.addItem(self.data_view)

        self.draw_wireframe()
        
        # Scale and position the surface
        self.scale_data_view()
        
        self.initialized = True

    def _add_grids(self):
        view = self.local_view
        
        # Y grid (horizontal)
        y_grid = gl.GLGridItem()
        y_grid.setSpacing(x=1, y=2, z=1)
        y_grid.scale(1, 0.5, 1)
        y_grid.rotate(90, 1, 0, 0)
        y_grid.translate(0, 10, 0)
        view.addItem(y_grid)
        
        # Z grid (vertical)
        z_grid = gl.GLGridItem()
        z_grid.setSpacing(x=2, y=1, z=1)
        z_grid.scale(0.5, 1, 1)
        z_grid.rotate(90, 0, 1, 0)
        z_grid.translate(-10, 0, 0)
        view.addItem(z_grid)

    def _add_colorbar(self):
        """A bar with the colors of the shown z range at the back right corner, from the lowest
        value at the bottom to the highest at the top. In ORTHO_Y it is turned to the camera."""
        self.color_bar_glimg = gl.GLImageItem(data=self._colorbar_image())
        self.color_bar_glimg.scale(0.1, 0.1, 0.1)
        self.color_bar_glimg.rotate(90, 1, 0, 0)
        self.color_bar_glimg.translate(10, 10, -5)
        self.local_view.addItem(self.color_bar_glimg)
        side = self.color_bar_glimg.transform()
        self.color_bar_glimg.rotate(90, 0, 1, 0, local=True)
        self.colorbar_trans_dct = {CameraState.DEFAULT: side, CameraState.ORTHO_X: side,
                                   CameraState.ORTHO_Y: self.color_bar_glimg.transform(),
                                   CameraState.ORTHO_Z: side}

    def _colorbar_image(self) -> np.ndarray:
        """The RGBA image of the color bar, 10 x 100 pixels."""
        return np.repeat(self.cmap.getLookupTable(0.0, 1.0, 100, alpha=True)[np.newaxis], 10, axis=0)

    def _add_axis_labels(self):
        for labels in (self.x_labels, self.y_labels, self.z_labels):
            for _ in LABEL_FRACTIONS:
                label = ValueLabel(self.font, self.text_color)
                self.local_view.addItem(label)
                labels.append(label)
        self._set_label_texts()

    def _set_label_texts(self):
        for axis, labels in ((self.x_axis, self.x_labels), (self.y_axis, self.y_labels), (self.z_axis, self.z_labels)):
            lo, hi = axis.curr_min_val, axis.curr_max_val
            for frac, label in zip(LABEL_FRACTIONS, labels):
                label.set_text(f"{lo + (hi - lo) * frac:.1f} {axis.unit}")

    def _place_labels(self):
        """Puts the value labels and the color bar where the current camera state shows them. The
        x labels are on the top edge of the back grid, the y labels on the top edge of the left
        grid, the z labels next to the color bar. The labels of an axis that points at the
        camera would all be at the same point, so they are hidden."""
        state = self.curr_cam_state
        for frac, label in zip(LABEL_FRACTIONS, self.x_labels):
            # the top view shows x from the top to the bottom, with this edge on the right
            label.place((-10 + 20 * frac, 10, 5), (0, frac) if state == CameraState.ORTHO_Z else (frac, 1))
            label.setVisible(state != CameraState.ORTHO_Y)
        for frac, label in zip(LABEL_FRACTIONS, self.y_labels):
            label.place((-10, -10 + 20 * frac, 5), (frac, 1))
            label.setVisible(state != CameraState.ORTHO_X)
        bar_x, bar_y = (10, 11) if state == CameraState.ORTHO_Y else (11, 10)
        for frac, label in zip(LABEL_FRACTIONS, self.z_labels):
            label.place((bar_x, bar_y, -5 + 10 * frac), (0, 1 - frac))
            label.setVisible(state != CameraState.ORTHO_Z)
        self.color_bar_glimg.setTransform(self.colorbar_trans_dct[state])
        self.color_bar_glimg.setVisible(state != CameraState.ORTHO_Z)

    def scale_data_view(self):
        if not len(self.things_to_trans):
            return
        
        for thing in self.things_to_trans:
            thing.resetTransform()
        
        toxbin = self.x_axis.val2bin(self.x_axis.curr_max_val)
        fromxbin = self.x_axis.val2bin(self.x_axis.curr_min_val)

        toybin = self.y_axis.val2bin(self.y_axis.curr_max_val)
        fromybin = self.y_axis.val2bin(self.y_axis.curr_min_val)

        self.xscale = self.x_axis.num_bins / (toxbin - fromxbin)

        self.yscale = self.y_axis.num_bins / (toybin - fromybin)

        self.set_clip_rect_local(fromxbin, toxbin, fromybin, toybin)

        xscale = 20.0/self.x_axis.num_bins * self.xscale
        yscale = 20.0/self.y_axis.num_bins * self.yscale
        zscale = 10.0/(self.z_axis.curr_max_val - self.z_axis.curr_min_val)

        xtrans = -(20.0/self.x_axis.num_bins * self.xscale) * fromxbin - 10.0
        ytrans = -(20.0/self.y_axis.num_bins * self.yscale) * fromybin - 10.0
        ztrans = -(10.0/(self.z_axis.curr_max_val - self.z_axis.curr_min_val)) * self.z_axis.curr_min_val - 5.0

        # store for inverse
        self._xscale_world = xscale
        self._yscale_world = yscale
        self._zscale_world = zscale
        self._xtrans_world = xtrans
        self._ytrans_world = ytrans
        self._ztrans_world = ztrans

        for thing in self.things_to_trans:
            thing.scale(xscale, yscale, zscale)
            thing.translate(xtrans, ytrans, ztrans)

        # in the top view the mark is lifted over the surface, so all of it is seen
        if self.surface_mark.shown and self.curr_cam_state == CameraState.ORTHO_Z:
            self.surface_mark.line.translate(0, 0, 100)

    def set_limits(self, x=None, y=None, z=None):
        """New (min, max) shown values of the axes. The plots of a MapGrid share their axis
        configs, so the other plots only need update_changed_lims."""
        for axis, lims in ((self.x_axis, x), (self.y_axis, y), (self.z_axis, z)):
            if lims is not None:
                axis.curr_min_val, axis.curr_max_val = lims
        self.update_changed_lims()

    def update_changed_lims(self):
        """Shows the current limits of the axis configs."""
        self._set_label_texts()
        if self.surface_mark.shown:
            self.place_surface_mark(self.surface_mark.xbin, self.surface_mark.ybin, even_if_same=True)
        self.scale_data_view()

        if self.current_data is not None:
            self.update_data(self.non_clipped_curr_data)

    def update_data(self, z_data: np.ndarray):
        """
        Update the surface plot with new data.
        
        Args:
            z_data: 2D numpy array of Z values
        """
        if not self.initialized:
            self.initialize_plot()

        self.non_clipped_curr_data = z_data

        self.current_data = np.maximum(z_data, self.z_axis.curr_min_val)

        if self.wireframe_on:
            self.update_wireframe()
            if not self.wireframe_line.visible():
                self.wireframe_line.show()

        self.data_view.setData(z=self.current_data, colors=self._colors(self.current_data))

        if self.surface_mark.shown:
            self.place_surface_mark(self.surface_mark.xbin, self.surface_mark.ybin)

    def _colors(self, z: np.ndarray) -> np.ndarray:
        """The RGB colors of z: the lowest shown value and below get the first color of the
        colormap, the highest shown value and above the last one."""
        top = len(self.lut) - 1
        inx = z - self.z_axis.curr_min_val
        inx *= top / (self.z_axis.curr_max_val - self.z_axis.curr_min_val)
        np.clip(inx, 0, top, out=inx)
        # np.take is about 2 times faster than self.lut[inx] for the same result
        return np.take(self.lut, inx.astype(np.uint8), axis=0)

    def set_colormap(self, cmap: pg.ColorMap):
        """The colors of the surface and the color bar."""
        self.cmap = cmap
        # float32 and contiguous like the vertex colors pyqtgraph uploads, so the colors of a
        # frame are used without another copy
        self.lut = np.ascontiguousarray(cmap.getLookupTable(0.0, 1.0, 256, alpha=False), dtype=np.float32) / 255
        if self.color_bar_glimg is not None:
            self.color_bar_glimg.setData(self._colorbar_image())
        if self.current_data is not None:
            self.update_data(self.non_clipped_curr_data)
