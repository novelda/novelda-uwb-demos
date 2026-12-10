# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""Playback in the plotter windows: the Transport decides which buffered frame is drawn, the
TransportBar is its row of controls at the bottom of the window, the VideoPanel shows the
camera video of a recording in step with the radar data, and the LiveVideoPanel shows the
camera image of the recording that runs now."""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QIntValidator, QPainter
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QLabel, QLineEdit, QProxyStyle,
                               QPushButton, QSizePolicy, QSlider, QStyle, QToolButton, QWidget)

from CameraSource.camera_preview import FrameView
from NoveldaUtils.frame_time import FrameTime
from NoveldaUtils.misc import format_play_time
from NoveldaUtils.playback_time_helper import PlaybackTimeHelper, PlayState
from NoveldaUtils.plotui import theme as th

# seek slider positions, more than the slider has pixels, so the slider follows the mouse exactly
SEEK_STEPS = 1000
SPEEDS = (0.1, 0.25, 0.5, 1.0, 2.0, 4.0, 8.0)


class Transport(PlaybackTimeHelper):
    """PlaybackTimeHelper with listeners: on_state after a change of play, pause or live, and
    on_tick after every timer tick, also when no new frame was drawn."""

    def __init__(self, update_freq: int, timestamps: list, frame_time: FrameTime = None):
        super().__init__(update_freq, frame_time)
        self.timestamp_list = timestamps
        self.state_listeners = []
        self.tick_listeners = []
        # the time shown counts from the first frame, also after old frames are dropped
        self.first_ts: int = None

    def _notify_state(self):
        for func in self.state_listeners:
            func(self.play_state)

    def trigger_play(self):
        super().trigger_play()
        self._notify_state()

    def trigger_pause(self):
        super().trigger_pause()
        self._notify_state()

    def trigger_latest(self):
        super().trigger_latest()
        self._notify_state()

    def toggle_play_pause(self):
        if self.play_state == PlayState.PAUSE:
            self.trigger_play()
        else:
            self.trigger_pause()

    def set_playback_speed(self, new_factor: float):
        # the speed is a playback setting, it does not leave live or pause
        if self.play_state is PlayState.PLAY and self.curr_drawn_ts is not None:
            self._set_play_anchor()
        self.playback_speed = new_factor

    def step(self, num: int):
        """Pause and move num frames, negative is back."""
        if self.curr_drawn_inx is None or not self.timestamp_list:
            return
        self.trigger_pause()
        self.jump_to_inx(max(0, min(self.curr_drawn_inx + num, len(self.timestamp_list) - 1)))

    def go_first(self):
        if self.timestamp_list:
            self.trigger_pause()
            self.jump_to_inx(0)

    def redraw(self):
        """Draw the current frame again, after a change of the display settings."""
        if self.curr_drawn_inx is not None and self.timestamp_list:
            self.call_graph_funcs(self.curr_drawn_inx, self.curr_drawn_ts)

    def graphics_update(self):
        if self.first_ts is None and self.timestamp_list:
            self.first_ts = self.timestamp_list[0]
        super().graphics_update()
        for func in self.tick_listeners:
            func()


class JumpToClickStyle(QProxyStyle):
    """A left click on a slider moves the handle to the click, the Fusion style moves one page."""

    def __init__(self):
        super().__init__(QApplication.style().name())

    def styleHint(self, hint, option=None, widget=None, returnData=None):
        if hint == QStyle.StyleHint.SH_Slider_AbsoluteSetButtons:
            return Qt.MouseButton.LeftButton.value
        return super().styleHint(hint, option, widget, returnData)


def _tool(icon_name: str, tooltip: str, object_name: str = "Flat", size: int = 30) -> QToolButton:
    btn = QToolButton()
    btn.setObjectName(object_name)
    btn.setIcon(th.icon(icon_name))
    btn.setToolTip(tooltip)
    btn.setFocusPolicy(Qt.NoFocus)
    btn.setFixedSize(size, size)
    return btn


class TransportBar(QWidget):
    """Play / pause, frame steps, the live button, the timeline, the time, the frame number and
    the speed, in one row."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Transport")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.transport: Transport = None
        self.is_live = True

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 7, 14, 7)
        lay.setSpacing(6)

        self.back_btn = _tool("step_back", "One frame back (Left, Shift+Left: 10 frames)")
        self.play_btn = _tool("pause", "Play / pause (Space)", "PlayButton", 36)
        self.fwd_btn = _tool("step_fwd", "One frame forward (Right, Shift+Right: 10 frames)")
        self.live_btn = QPushButton("LIVE")
        self.live_btn.setObjectName("LiveButton")
        self.live_btn.setCheckable(True)
        self.live_btn.setFocusPolicy(Qt.NoFocus)
        self.live_btn.setIcon(th.icon("dot", th.LIVE))

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, SEEK_STEPS)
        self.slider.setPageStep(SEEK_STEPS // 10)
        self.slider.setFocusPolicy(Qt.NoFocus)
        self._slider_style = JumpToClickStyle()
        self.slider.setStyle(self._slider_style)
        self.slider.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self.time_label = QLabel("00:00.000 / 00:00.000")
        self.time_label.setObjectName("TimeLabel")
        self.time_label.setToolTip("Time of the shown frame / time of the newest frame, from the first frame")

        frame_caption = QLabel("Frame")
        frame_caption.setObjectName("Muted")
        self.frame_edit = QLineEdit("-")
        self.frame_edit.setValidator(QIntValidator(1, 1_000_000_000))
        self.frame_edit.setFixedWidth(70)
        self.frame_edit.setAlignment(Qt.AlignRight)
        self.frame_edit.setToolTip("Type a frame number and press Enter to go there")
        self.total_label = QLabel("/ 0")
        self.total_label.setObjectName("Muted")
        self.total_label.setMinimumWidth(56)

        self.speed_box = QComboBox()
        for speed in SPEEDS:
            self.speed_box.addItem(f"{speed:g}x", speed)
        self.speed_box.setCurrentIndex(SPEEDS.index(1.0))
        self.speed_box.setToolTip("Playback speed ([ and ])")
        self.speed_box.setFocusPolicy(Qt.NoFocus)

        for w in (self.back_btn, self.play_btn, self.fwd_btn):
            lay.addWidget(w)
        lay.addSpacing(6)
        lay.addWidget(self.live_btn)
        lay.addSpacing(8)
        lay.addWidget(self.slider, 1)
        lay.addSpacing(8)
        lay.addWidget(self.time_label)
        lay.addSpacing(12)
        lay.addWidget(frame_caption)
        lay.addWidget(self.frame_edit)
        lay.addWidget(self.total_label)
        lay.addSpacing(6)
        lay.addWidget(self.speed_box)

        self._texts = {}
        self.setEnabled(False)

    def bind(self, transport: Transport, is_live: bool):
        self.transport = transport
        self.set_live(is_live)
        self.live_btn.setToolTip("Follow the newest frame (L or End)")

        self.back_btn.clicked.connect(lambda: transport.step(-1))
        self.fwd_btn.clicked.connect(lambda: transport.step(1))
        self.play_btn.clicked.connect(transport.toggle_play_pause)
        self.live_btn.clicked.connect(lambda: transport.trigger_latest())
        self.slider.valueChanged.connect(self._slider_moved)
        self.frame_edit.returnPressed.connect(self._frame_entered)
        self.speed_box.currentIndexChanged.connect(
            lambda i: transport.set_playback_speed(self.speed_box.itemData(i)))
        transport.state_listeners.append(self._state_changed)
        transport.tick_listeners.append(self.refresh)
        self._state_changed(transport.play_state)
        self.setEnabled(True)

    def set_live(self, is_live: bool):
        """The button that follows the newest frame says LIVE in green while a live run sends
        frames, and LATEST for a playback and after a live run has ended."""
        self.is_live = is_live
        self.live_btn.setText("LIVE" if is_live else "LATEST")
        self.live_btn.setIcon(th.icon("dot", th.LIVE if is_live else th.ACCENT))
        self.live_btn.setStyleSheet("" if is_live else
                                    f"QPushButton#LiveButton:checked {{ background: #1F3546; border-color: {th.ACCENT}; "
                                    f"color: {th.ACCENT}; }}")

    def change_speed(self, direction: int):
        i = max(0, min(self.speed_box.currentIndex() + direction, self.speed_box.count() - 1))
        self.speed_box.setCurrentIndex(i)

    def _set_text(self, label, text: str):
        if self._texts.get(id(label)) != text:
            self._texts[id(label)] = text
            label.setText(text)

    def _state_changed(self, state: PlayState):
        playing = state in (PlayState.PLAY, PlayState.LATEST)
        self.play_btn.setIcon(th.icon("pause" if playing else "play", "white"))
        self.live_btn.setChecked(state is PlayState.LATEST)

    def _slider_moved(self, value: int):
        t = self.transport
        if not t.timestamp_list:
            return
        span = t.timestamp_list[-1] - t.timestamp_list[0]
        if t.play_state is PlayState.LATEST:
            t.trigger_play()
        t.jump_to_ts(int(t.timestamp_list[0] + value / SEEK_STEPS * span))

    def _frame_entered(self):
        t = self.transport
        try:
            inx = int(self.frame_edit.text()) - 1
        except ValueError:
            inx = -1
        if 0 <= inx < len(t.timestamp_list):
            t.trigger_pause()
            t.jump_to_inx(inx)
        self.frame_edit.clearFocus()
        self.refresh()

    def refresh(self):
        t = self.transport
        if t is None or not t.timestamp_list or t.curr_drawn_inx is None:
            return
        n = len(t.timestamp_list)
        self._set_text(self.total_label, f"/ {n:,}")
        if not self.frame_edit.hasFocus():
            text = f"{t.curr_drawn_inx + 1}"
            if self.frame_edit.text() != text:
                self.frame_edit.setText(text)

        first = t.first_ts if t.first_ts is not None else t.timestamp_list[0]
        end_ms = t.timestamp_list[-1] - first
        hours = end_ms >= 3_600_000
        self._set_text(self.time_label, f"{format_play_time(t.curr_drawn_ts - first, hours)} / "
                                        f"{format_play_time(end_ms, hours)}")

        # while the user holds the slider, the handle stays under the mouse
        if not self.slider.isSliderDown():
            span = t.timestamp_list[-1] - t.timestamp_list[0]
            value = SEEK_STEPS if span <= 0 else round((t.curr_drawn_ts - t.timestamp_list[0]) / span * SEEK_STEPS)
            if value != self.slider.value():
                self.slider.blockSignals(True)
                self.slider.setValue(value)
                self.slider.blockSignals(False)


# ------------------------------------------------------------------------------- video

class VideoView(FrameView):
    """A FrameView that shows a text while it has no frame."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = "No video"
        self.setMinimumSize(160, 100)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_text(self, text: str):
        self._text = text
        self._frame = self._image = None
        self.info.hide()
        self.update()

    def paintEvent(self, event):
        if self._image is not None:
            super().paintEvent(event)
            return
        p = QPainter(self)
        p.fillRect(self.rect(), Qt.black)
        p.setPen(Qt.white)
        p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, self._text)


def parse_sync_file(sync_fp: str) -> list[int]:
    """The time of every video frame, one JSON object per line:
    {"TimeStamp": 1770884677131, "RGBCameraRecorderData": {"VideoFrameNumber": 1}}"""
    frame_ts = []
    with open(sync_fp, "r") as file:
        for line in file:
            try:
                frame_ts.append(int(json.loads(line)["TimeStamp"]))
            except (ValueError, KeyError, TypeError):
                # e.g. the last line of a recording that was stopped while writing it
                continue
    return frame_ts


def video_files_exist(vid_fp, sync_fp) -> bool:
    return bool(vid_fp) and bool(sync_fp) and os.path.isfile(vid_fp) and os.path.isfile(sync_fp)


class VideoPanel(VideoView):
    """The camera video of a recording, the frame taken at or before the radar time that the
    Transport is at. Needs OpenCV, which is only imported here."""

    # Forward jumps up to this many frames are read, longer ones seek. A seek takes about as
    # long as reading 30 frames of 1280 x 720, however far it goes.
    SEEK_THRESHOLD = 30

    def __init__(self, vid_fp: str, sync_fp: str, delay_ms: int | None = None, codec: str | None = None,
                 parent=None):
        super().__init__(parent)
        self.cap = None
        self.frame_ts = None
        self.current_frame = -1
        # every video frame is read into this array, made by the first read
        self._buf = None
        # the rows of the info label that stay the same. delay_ms and codec are the CameraDelay_ms and
        # VideoCodec the video was recorded with, None when the preset doesn't say
        self._details = ()
        try:
            import cv2
            self._cv2 = cv2
            self.cap = cv2.VideoCapture(vid_fp)
            if not self.cap.isOpened():
                raise RuntimeError(f"OpenCV can not open {vid_fp}")
            self.frame_ts = np.array(parse_sync_file(sync_fp), dtype=np.int64)
            if not len(self.frame_ts):
                raise RuntimeError(f"no frame times in {sync_fp}")
        except Exception as e:
            print(f"Warning: video not shown, {e}")
            self.cap = None
            self.set_text(f"Video not shown:\n{e}")
            return
        if not codec:
            # the codec of the file, FFmpeg names some differently: an "mp4v" video gives "FMP4"
            fourcc = int(self.cap.get(cv2.CAP_PROP_FOURCC))
            codec = "".join(chr((fourcc >> 8 * i) & 0xFF) for i in range(4)).strip("\x00 ")
        self._details = (
            ("Resolution", f"{int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))} x "
                           f"{int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))}"),
            ("Frame rate", f"{self.cap.get(cv2.CAP_PROP_FPS):.1f} FPS"),
            ("Format", codec or None),
            ("Camera delay", None if delay_ms is None else f"{delay_ms} ms, subtracted"),
            ("File", Path(vid_fp).name))

    def on_tick(self, transport: Transport):
        if self.cap is None or not self.isVisible() or not transport.timestamp_list:
            return
        if transport.frame_time.is_wall_clock is False:
            # the video frames have the PC time, so they can not be matched to the board time
            self.cap.release()
            self.cap = None
            self.set_text("Video not shown:\nthe radar frames have the time of the board, not the PC time")
            return
        t = transport
        if t.play_state is PlayState.LATEST:
            target = t.timestamp_list[-1]
        elif t.play_state is PlayState.PLAY and t.play_anchor_real_ms is not None:
            target = t.play_anchor_data_ts + int((t.get_curr_time_ms() - t.play_anchor_real_ms) * t.playback_speed)
        elif t.curr_drawn_ts is not None:
            target = t.curr_drawn_ts
        else:
            return
        # the play clock runs on past the newest radar frame, the video stays with the radar
        target = min(max(target, t.timestamp_list[0]), t.timestamp_list[-1])
        inx = min(max(int(np.searchsorted(self.frame_ts, target, side="right")) - 1, 0), len(self.frame_ts) - 1)
        self._goto(inx)
        frame_ts = int(self.frame_ts[inx])
        # how far the radar time is from the time of the frame shown for it
        self.info.set_frame_info(frame_ts, (("Frame", f"{inx + 1} / {len(self.frame_ts)}"),
                                            ("Radar - video", f"{int(target - frame_ts):+d} ms")) + self._details)

    def _goto(self, frame_number: int):
        diff = frame_number - self.current_frame
        if diff == 0:
            return
        if 1 <= diff <= self.SEEK_THRESHOLD:
            for _ in range(diff - 1):
                self.cap.grab()
        else:
            self.cap.set(self._cv2.CAP_PROP_POS_FRAMES, frame_number)
        ret, frame = self.cap.read(self._buf)
        self.current_frame = frame_number
        if ret:
            self._buf = frame
            self.set_frame(frame)


class LiveVideoPanel(VideoView):
    """
    The camera image of the recording that runs now: the newest frame the camera process saved
    (NoveldaUtils/VidRecorder/live_view.py). It stays live while older radar frames are shown. info is
    the json of LIVE_VIDEO_ENV with the region name and the settings of the recording.
    """

    def __init__(self, info: dict, parent=None):
        super().__init__(parent)
        self.reader = None
        self._details = ()
        try:
            from NoveldaUtils.VidRecorder.live_view import LiveFrameReader
            self.reader = LiveFrameReader(info["shm"])
        except Exception as e:
            print(f"Warning: live video not shown, {e}")
            self.set_text(f"Live video not shown:\n{e}")
            return
        r = self.reader
        delay_ms = info.get("delay_ms")
        self._details = (
            ("Resolution", f"{r.width} x {r.height}"),
            ("Frame rate", f"{r.fps:.1f} FPS"),
            ("Format", info.get("codec")),
            ("Camera delay", None if delay_ms is None else f"{delay_ms} ms, subtracted"),
            ("Camera", info.get("device")),
            ("File", info.get("file")))
        self.set_text("Waiting for the camera")

    def on_tick(self, transport: Transport):
        if self.reader is None or not self.isVisible():
            return
        got = self.reader.read()
        if got is None:
            return
        frame_ts, frame_number = got
        # read() copies every new frame into the same array
        self.set_frame(self.reader.frame)
        # how far the newest radar frame is from the newest camera frame, only for the PC time
        radar_ts = (transport.timestamp_list[-1]
                    if transport.timestamp_list and transport.frame_time.is_wall_clock else None)
        self.info.set_frame_info(frame_ts, (
            ("Frame", frame_number),
            ("Radar - video", None if radar_ts is None else f"{radar_ts - frame_ts:+d} ms")) + self._details)
