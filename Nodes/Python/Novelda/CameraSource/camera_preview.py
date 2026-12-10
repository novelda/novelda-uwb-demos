# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""Widgets that show camera frames: FrameView in any window, CameraPreview as the live window of
the CameraSource node, and VideoInfoLabel with the time of the shown frame."""

from datetime import datetime, timezone
from html import escape

from PySide6.QtCore import QRect, QSettings, QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPainter
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from NoveldaUtils.ui_theme import BORDER, ICON_FILE, MUTED, TEXT

_INFO_STYLE = (f"QLabel {{ background: rgba(31, 34, 38, 215); color: {TEXT}; border: 1px solid {BORDER};"
               " border-radius: 6px; padding: 3px 7px; font-family: Consolas, Menlo, monospace;"
               " font-size: 9pt; }")
# shared by all video views, also of other processes
_EXPANDED_KEY = "VideoInfo/expanded"


class VideoInfoLabel(QLabel):
    """
    The time of the shown video frame, in the top left corner of a video view. A click on it
    shows or hides more about the frame and the video: the date, UTC and POSIX time, and the
    details the view gives, such as the resolution and the frame rate. A drag over the text
    selects it, so it can be copied.
    """

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setStyleSheet(_INFO_STYLE)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to show or hide more about the video, drag over the text to select it")
        self._press_pos = None
        self._settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "Novelda", "X7Plotters")
        self.expanded = str(self._settings.value(_EXPANDED_KEY, "false")).lower() == "true"
        self._timestamp_ms = None
        self._details = ()
        self._shown = None
        self.move(6, 6)
        self.hide()

    def set_frame_info(self, timestamp_ms: int | None, details=()):
        """timestamp_ms is the POSIX time of the shown frame in ms. details are (name, value) rows,
        shown when the label is expanded."""
        self._timestamp_ms = timestamp_ms
        self._details = details
        self._render()

    def _render(self):
        key = (self._timestamp_ms, tuple(self._details) if self.expanded else None, self.expanded)
        if key == self._shown:
            return
        self._shown = key
        ts = self._timestamp_ms
        local = datetime.fromtimestamp(ts / 1000) if ts is not None else None
        head = local.strftime("%H:%M:%S.%f")[:-3] if local is not None else "--:--:--.---"
        if not self.expanded:
            self.setText(f"&#9656; {head}")
        else:
            rows = []
            if ts is not None:
                utc = datetime.fromtimestamp(ts / 1000, timezone.utc)
                rows += [("Date", local.strftime("%Y-%m-%d")), ("UTC", utc.strftime("%H:%M:%S.%f")[:-3]),
                         ("POSIX", f"{ts} ms")]
            rows += [(name, value) for name, value in self._details if value is not None]
            table = "".join(f"<tr><td style='color:{MUTED}; padding-right:10px'>{escape(name)}</td>"
                            f"<td>{escape(str(value))}</td></tr>" for name, value in rows)
            self.setText(f"&#9662; {head}<table cellspacing='0' cellpadding='0'>{table}</table>")
        self.adjustSize()
        self.show()

    def mousePressEvent(self, event):
        self._press_pos = event.position() if event.button() == Qt.MouseButton.LeftButton else None
        super().mousePressEvent(event)
        event.accept()

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        # a click without a drag that selected text
        moved = (self._press_pos is None or
                 (event.position() - self._press_pos).manhattanLength() >= QApplication.startDragDistance())
        if event.button() == Qt.MouseButton.LeftButton and not moved and not self.hasSelectedText():
            self.expanded = not self.expanded
            self._settings.setValue(_EXPANDED_KEY, "true" if self.expanded else "false")
            self._render()
        self._press_pos = None
        event.accept()


class FrameView(QWidget):
    """
    Draws a BGR numpy frame, scaled to the widget with the aspect ratio kept. The QImage
    uses the memory of the frame, so a new camera frame in the same buffer needs only a
    repaint and no copy. self.info shows the time of the frame when it is given.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._frame = None
        self._image: QImage = None
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.info = VideoInfoLabel(self)

    def set_frame(self, frame):
        if frame is not self._frame:
            height, width = frame.shape[:2]
            self._frame = frame
            self._image = QImage(frame.data, width, height, frame.strides[0], QImage.Format.Format_BGR888)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        target = self.rect()
        if self._image is None:
            painter.fillRect(target, Qt.GlobalColor.black)
            return
        size = self._image.size().scaled(target.size(), Qt.AspectRatioMode.KeepAspectRatio)
        rect = QRect((target.width() - size.width()) // 2, (target.height() - size.height()) // 2,
                     size.width(), size.height())
        if rect != target:
            painter.fillRect(target, Qt.GlobalColor.black)
        painter.drawImage(rect, self._image)


class CameraPreview(FrameView):
    """Live window of the CameraSource node, shows the frame buffer of the node."""

    def __init__(self, frame, title: str):
        self._app = QApplication.instance() or QApplication([])
        # closing the window stops only the preview, not the recording
        self._app.setQuitOnLastWindowClosed(False)
        self._app.setWindowIcon(QIcon(str(ICON_FILE)))
        super().__init__()
        self.set_frame(frame)
        self._opened = False

        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        height, width = frame.shape[:2]
        size = QSize(width, height)
        max_size = self.screen().availableGeometry().size() * 0.8
        if size.width() > max_size.width() or size.height() > max_size.height():
            size = size.scaled(max_size, Qt.AspectRatioMode.KeepAspectRatio)
        self.resize(size)

    def show_frame(self, timestamp_ms: int = None, details=()):
        """Repaint with the frame that is in the buffer now, and handle the window events. The
        window opens with the first frame: from then on it handles its events with every frame,
        so it answers the taskbar, which asks a new window for its icon."""
        if not self._opened:
            self._opened = True
            self.show()
        if self.isVisible():
            self.info.set_frame_info(timestamp_ms, details)
            self.update()
        self._app.processEvents()
