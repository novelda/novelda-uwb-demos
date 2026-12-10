# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
Base class of the plotters that run in the plotter process (NoveldaUtils/plot_proc_runner.py).

It has the plotter interface the runner calls (init_window, receive_data, start_event_loop),
builds the window, keeps the buffer of received frames and plays them back with a Transport.
A plotter subclass builds its plots and settings in build_ui, sets itself up from the node
parameters in on_params, stores the data frames in store_frame and draws one buffered frame
in draw.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime

import numpy as np
from PySide6.QtCore import QEvent, QObject, QSettings, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QAbstractItemView, QAbstractSpinBox, QApplication, QComboBox, QLineEdit,
                               QToolButton, QVBoxLayout, QWidget)

from NoveldaUtils.frame_time import FrameTime
from NoveldaUtils.misc import format_play_time, plot_buffer_limits
from NoveldaUtils.playback_time_helper import PlayState
from NoveldaUtils.plotui import theme as th
from NoveldaUtils.plotui.plots import LinePlot
from NoveldaUtils.plotui.transport import LiveVideoPanel, Transport, VideoPanel, video_files_exist
from NoveldaUtils.VidRecorder.live_view import LIVE_VIDEO_ENV
from NoveldaUtils.plotui.widgets import Card, InfoTable
from NoveldaUtils.plotui.window import PlotterWindow
from NoveldaUtils.ui_theme import ICON_FILE

# JSON with the demo name, the preset and the recording folder, set by the preset runner
# (NoveldaUtils/generic_preset_runner.py) for the window header
PLOT_INFO_ENV = "NOVELDA_PLOT_INFO"

# TxChannelSequence value with all Tx off
ALL_TX_OFF = 2**16 - 1


class _KeyFilter(QObject):
    """Installed on the application, it hands key presses to the plotter. Text fields, tables
    and open popups keep their keys, Escape takes the focus from a text field or a table."""

    def __init__(self, callback):
        super().__init__()
        self._callback = callback

    def eventFilter(self, obj, event):
        if event.type() != QEvent.KeyPress or QApplication.activeModalWidget() is not None \
                or QApplication.activePopupWidget() is not None:
            return False
        focus = QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QAbstractSpinBox, QAbstractItemView)) \
                or (isinstance(focus, QComboBox) and focus.isEditable()):
            if event.key() == Qt.Key_Escape:
                focus.clearFocus()
                return True
            return False
        return self._callback(event)


def radar_source_rows(params, with_tx_sequence: bool = True) -> list:
    """Rows of the X7 RadarSource parameters, params has fields with the parameter names. The
    fields an X4 flow does not have are None, so their rows are left out."""
    def get(name):
        return getattr(params, name, None)
    fps = get("FPS")
    rows = [
        ("FPS", None if fps is None else f"{fps:g}"),
        ("PulsePeriod", get("PulsePeriod")),
        ("MframesPerPulse", get("MframesPerPulse")),
        ("PulsesPerIteration", get("PulsesPerIteration")),
        ("IterationsPerFrame", get("IterationsPerFrame")),
        ("TxPower", get("TxPower")),
    ]
    seq = get("TxChannelSequence")
    if with_tx_sequence and seq is not None:
        rows.append(("TxChannelSequence",
                     ", ".join("Off" if tx == ALL_TX_OFF else str(tx) for tx in np.ravel(seq).tolist())))
    return rows


def pulse_doppler_rows(params) -> list:
    """Rows of the pulse-Doppler parameters of the range-Doppler plotters."""
    fps = params.FPS

    def frames(num: int) -> str:
        return f"{num} ({num / fps:.3g} s)" if fps > 0 else f"{num}"

    rows = [("NumFramesInPD", frames(params.NumFramesInPD)), ("FramesBetweenPD", frames(params.FramesBetweenPD)),
            ("FFTSize", params.FFTSize), ("DC removal", "On" if params.enableDCRemoval else "Off")]
    if params.FFTSize:
        rows.append(("Doppler resolution", f"{fps / params.FFTSize:.3g} Hz"))
    return rows


def lim_vec(vec, default: tuple[float, float]) -> tuple[float, float]:
    """The min and max of a limit parameter, default when the parameter doesn't have two values."""
    return (float(vec[0]), float(vec[1])) if vec is not None and np.size(vec) == 2 else default


def range_bins(num: int, offset, length) -> np.ndarray:
    """The range of each bin, offset + i * length. A missing offset is 0, a missing length is 1."""
    return np.arange(num) * (1.0 if length is None else length) + (0.0 if offset is None else offset)


def range_lims(vec, values: np.ndarray, start: float) -> tuple[float, float]:
    """The range limits of a limit parameter, else the bins from start on. The bins closer than
    start are mostly the direct path."""
    lo, hi = float(values[0]), float(values[-1])
    return lim_vec(vec, (start, hi) if lo < start < hi else (lo, hi))


def format_vec(vals) -> str | None:
    """A parameter vector as text, more than 6 evenly spaced values as "-90 to 90, step 15"."""
    vals = np.ravel(vals).astype(float)
    if vals.size == 0:
        return None
    if vals.size > 6:
        steps = np.diff(vals)
        if np.allclose(steps, steps[0]):
            return f"{vals[0]:g} to {vals[-1]:g}, step {steps[0]:g}"
    return ", ".join(f"{val:g}" for val in vals)


class VideoCard(Card):
    """The camera video of a recording, or the live camera image of the recording that runs now, in
    the side panel. Pop out shows it in its own window."""

    def __init__(self, panel: VideoPanel | LiveVideoPanel, title: str = "Camera"):
        super().__init__(title)
        self.panel = panel
        panel.setMinimumHeight(170)
        self.add_widget(panel)
        self.pop_btn = QToolButton()
        self.pop_btn.setObjectName("Flat")
        self.pop_btn.setText("Pop out")
        self.pop_btn.setFocusPolicy(Qt.NoFocus)
        self.pop_btn.clicked.connect(self.pop_out)
        self.add_header_widget(self.pop_btn)
        self._window: QWidget = None

    def pop_out(self):
        if self._window is not None:
            self._window.raise_()
            return
        # a child of the main window, so Qt owns it and deletes it, not the Python reference
        win = QWidget(self.window(), Qt.Window)
        win.setWindowTitle("Camera")
        lay = QVBoxLayout(win)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.panel)
        win.resize(720, 430)
        win.closeEvent = self._dock_back
        self._window = win
        self.hide()
        win.show()

    def _dock_back(self, event):
        self.add_widget(self.panel)
        self.show()
        event.accept()
        # deleted after its close event is done
        self._window.deleteLater()
        self._window = None


class PlotterBase:

    # window title and the group of the saved view settings
    title = "Plotter"
    settings_name = "Plotter"
    # the node sends one object of this class first, it sets up the plotter
    params_class = type(None)
    # True for plotters with 3D (OpenGL) views
    uses_opengl = False

    def __init__(self, shm_on_exit=None, sharedmem_owner=None):
        # shm_on_exit releases the shared memory, the node then ends the flow
        self.shm_on_exit = shm_on_exit
        self.app: QApplication = None
        self.win: PlotterWindow = None
        self.mainwin: PlotterWindow = None
        self.settings: QSettings = None
        self.params = None
        self.is_live = True
        # the node has sent its last object, see flow_ended
        self.ended = False
        self.transport: Transport = None
        self.video: VideoPanel = None
        self.run_info: dict = {}
        # the colormap of the heatmaps, a saved setting, see colormap_box
        self.cmap: str = None

        # one entry per buffered frame, timestamps is the timeline of the Transport, in ms
        self.frames: list = []
        self.timestamps: list = []
        self._buf_limits: tuple[int, int] = None

        # PC time or board time, known when the first data frame arrives
        self.frame_time = FrameTime()
        self.first_timestamp: int = None
        self.received = 0
        self.removed = 0
        # set by redraw, a plotter draws the shown frame again when it is set
        self._dirty = False
        self._drawing = False
        self._rate_mark = (time.monotonic(), 0)
        self._key_filter = None

    # ----------------------------------------------------------- plotter interface

    def init_window(self):
        self.app = QApplication.instance() or QApplication([])
        th.apply_theme(self.app)
        # also for the windows without an icon of their own, like the popped out camera video
        self.app.setWindowIcon(QIcon(str(ICON_FILE)))
        self.settings = QSettings(QSettings.IniFormat, QSettings.UserScope, "Novelda", "X7Plotters")
        self.cmap = self.pref("colormap", th.COLORMAPS[0])

        self.win = PlotterWindow(self.title, self.exit)
        self.mainwin = self.win
        self._read_run_info()

        self.stat_input = self.win.add_stat("Input")
        self.stat_buffer = self.win.add_stat("Buffered")
        self.build_ui()
        self.frame_card = self.win.add_card(Card("Frame"))
        self.frame_table = InfoTable()
        self.frame_card.add_widget(self.frame_table)

        self.win.help.set_sections(self._help_sections())
        self.win.shot_btn.clicked.connect(self.screenshot)
        self._restore_window()
        if self.uses_opengl:
            # Qt makes the window again when the first OpenGL widget comes into a shown window,
            # which flickers. With this 1 x 1 pixel one the window has OpenGL from the start.
            from PySide6.QtOpenGLWidgets import QOpenGLWidget
            gl = QOpenGLWidget()
            gl.setFixedSize(1, 1)
            self.win.statusBar().addPermanentWidget(gl)
        # shown when the event loop runs. Until then the plotter waits for the node parameters and
        # builds its plots without handling window messages, and the taskbar, which asks a new
        # window for its icon, would show the generic icon of the Qt window class instead.
        QTimer.singleShot(0, self.win.show)
        self.win.waiting.show_message("Waiting for the flow", "The plotter gets its settings first")

        self._key_filter = _KeyFilter(self._on_key)
        self.app.installEventFilter(self._key_filter)
        self._stats_timer = QTimer(self.win, interval=500)
        self._stats_timer.timeout.connect(self._update_stats)
        self._stats_timer.start()

    def start_event_loop(self):
        self.app.exec()
        # The window has closed. The process ends here without the cleanup of Qt and Python,
        # which deletes the windows and can crash. Ending it in the close event of the window
        # instead crashed Python on macOS: the window was deleted while it was still closing.
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(0)

    def exit(self):
        """Called by the close event of the window. The event loop ends after this event."""
        try:
            self._save_window()
            if self.shm_on_exit is not None:
                self.shm_on_exit()
        finally:
            self.app.exit(0)

    def receive_data(self, data):
        if self.params is None:
            if isinstance(data, self.params_class):
                self._handle_params(data)
            return
        if isinstance(data, self.params_class):
            return
        # the plotters work in ms, the µs of the board time are converted here
        data.timestamp = self.frame_time.to_ms(data.timestamp)
        if not self.store_frame(data):
            return
        self.received += 1
        if self.first_timestamp is None and self.timestamps:
            self.first_timestamp = self.timestamps[-1]
            self.win.waiting.hide_message()

    def flow_ended(self):
        """The node has sent its last object: the flow has ended or was stopped. The window stays
        open with the frames it has."""
        self.ended = True
        rec = self.run_info.get("recording")
        if rec:
            self.win.rec_badge.setText(f"■ REC  {rec}")
            self.win.rec_badge.setStyleSheet(f"background: {th.SURFACE_2}; color: {th.MUTED};")
            self.win.rec_badge.setToolTip("The recording to this folder has stopped")
        if self.first_timestamp is None:
            self.win.waiting.show_message("The run has ended", "No data came", animate=False)
        elif self.is_live:
            self.win.toast.show_text("The run has ended. The frames in the window can still be played back.", 6000)
        if self.transport is not None:
            self.win.transport_bar.set_live(False)
            self._update_state_pill()
        self._update_stats()

    # ------------------------------------------------------------ subclass hooks

    def build_ui(self):
        """Make the plots and the side panel cards."""

    def on_params(self, params):
        """Set the plotter up from the node parameters, before the Transport starts."""

    def waiting_hint(self) -> str:
        return ""

    def store_frame(self, data) -> bool:
        """Keep a data frame, False leaves it out. Keep this cheap, drawing happens in draw."""
        self.frames.append(data)
        self.timestamps.append(data.timestamp)
        return True

    def draw(self, inx: int, ts: int):
        """Draw buffered frame inx."""

    def frame_seq(self, inx: int):
        return getattr(self.frames[inx], "seq_num", None)

    def frame_bytes(self, frame) -> int:
        return 100_000

    def frames_per_second(self) -> float:
        fps = getattr(self.params, "FPS", None)
        return float(fps) if fps else 10.0

    def on_trimmed(self, num: int):
        """num of the oldest frames were removed from frames and timestamps."""

    def reset_view(self):
        """The R key: the default limits and view."""

    def on_key(self, event) -> bool:
        """Keys of the plotter, True when it used the key."""
        return False

    def on_escape(self):
        """Escape, after the pinned markers of the line plots are removed."""

    def help_plot_section(self) -> list[tuple[str, str]]:
        return [("Wheel", "Zoom the plot under the mouse"), ("Drag", "Move the plot"),
                ("Click", "Pin a marker"), ("Right click", "Remove the marker")]

    # ---------------------------------------------------------------- buffer

    def max_buffered_frames(self) -> int:
        value = int(getattr(self.params, "MaxBufferedFrames", -1))
        return 1_000_000_000 if value < 0 else max(value, 1000)

    def trim_buffer(self) -> int:
        """Remove the oldest frames when the buffer is full, see plot_buffer_limits."""
        if not self.frames:
            return 0
        if self._buf_limits is None:
            self._buf_limits = plot_buffer_limits(self.frame_bytes(self.frames[0]), self.max_buffered_frames(),
                                                  self.frames_per_second())
        keep, trim_at = self._buf_limits
        if len(self.frames) <= trim_at:
            return 0
        num = len(self.frames) - keep
        del self.frames[:num]
        del self.timestamps[:num]
        self.on_trimmed(num)
        return num

    # -------------------------------------------------------------- internals

    def _read_run_info(self):
        try:
            self.run_info = json.loads(os.environ.get(PLOT_INFO_ENV, "{}"))
        except ValueError:
            self.run_info = {}
        self.set_subtitle("")
        rec = self.run_info.get("recording")
        if rec:
            self.win.rec_badge.setText(f"● REC  {rec}")
            self.win.rec_badge.setToolTip("This live run is being recorded to this folder")
            self.win.rec_badge.show()

    def set_subtitle(self, extra: str):
        parts = [p for p in (self.run_info.get("preset", ""), extra) if p]
        self.win.sub_label.setText("   ·   ".join(parts))
        self.win.sub_label.setToolTip(self.run_info.get("preset_path", ""))

    def _handle_params(self, params):
        self.params = params
        self.is_live = bool(getattr(params, "IsLive", True))
        self.on_params(params)

        freq = int(getattr(params, "GraphicsUpdateFreq", 25) or 25)
        self.transport = Transport(freq, self.timestamps, self.frame_time)
        self.transport.add_pre_graph_callback(self._pre_draw)
        self.transport.add_graphics_callback(self._draw)
        self.transport.state_listeners.append(lambda _state: self._update_state_pill())
        self.win.transport_bar.bind(self.transport, self.is_live)

        vid, sync = getattr(params, "VideoFilePath", None), getattr(params, "VideoSyncPath", None)
        live_video = os.environ.get(LIVE_VIDEO_ENV)
        if not self.is_live and video_files_exist(vid, sync):
            self.video = VideoPanel(vid, sync, *self._recorded_video_settings(params))
        elif live_video:
            # a recording with a camera runs now
            try:
                self.video = LiveVideoPanel(json.loads(live_video))
            except ValueError as e:
                print(f"Warning: live video not shown, {LIVE_VIDEO_ENV} is not valid json: {e}")
        if self.video is not None:
            card = VideoCard(self.video, "Camera (live)" if isinstance(self.video, LiveVideoPanel) else "Camera")
            self.win.side_lay.insertWidget(0, card)
            self.transport.tick_listeners.append(lambda: self.video.on_tick(self.transport))

        if self.is_live:
            self.transport.trigger_latest()
        else:
            self.transport.trigger_play()
        self.win.waiting.show_message("Waiting for data", self.waiting_hint())

    def _recorded_video_settings(self, params) -> tuple[int | None, str | None]:
        """(camera delay in ms, VideoCodec) the video of a recording was recorded with:
        VideoCameraDelay_ms of the params, else CameraDelay_ms and VideoCodec of the RecordVideo
        section that recordings made before 2026-11-30 saved. None for a value that is not known,
        VideoPanel then reads the codec from the video file."""
        delay = getattr(params, "VideoCameraDelay_ms", None)
        if delay is not None:
            return delay, None
        try:
            with open(self.run_info["preset_path"], "r", encoding="utf-8-sig") as f:
                section = json.load(f).get("RecordVideo", {})
        except (KeyError, OSError, ValueError):
            return None, None
        if not isinstance(section, dict):
            return None, None
        try:
            delay = round(float(str(section.get("CameraDelay_ms", "0")).strip().strip("\"")))
        except ValueError:
            delay = None
        codec = str(section.get("VideoCodec", "")).strip().strip("\"") or None
        return delay, codec

    def _update_state_pill(self):
        state = self.transport.play_state
        if state is PlayState.PAUSE:
            self.win.state_pill.set_state("PAUSED", th.PAUSED)
        elif self.is_live and state is PlayState.LATEST and self.ended:
            self.win.state_pill.set_state("ENDED", th.PAUSED)
        elif self.is_live and state is PlayState.LATEST:
            self.win.state_pill.set_state("● LIVE", th.LIVE)
        elif self.is_live:
            self.win.state_pill.set_state("REPLAY", th.PLAYBACK)
        else:
            self.win.state_pill.set_state("PLAYBACK", th.PLAYBACK)

    def _pre_draw(self):
        num = self.trim_buffer()
        if num:
            self.removed += num
            self.transport.reconcile_after_drop()

    def _draw(self, inx, ts):
        if inx is None or not self.timestamps:
            return
        self._drawing = True
        try:
            self.draw(inx, ts)
        finally:
            self._drawing = False
        self._update_frame_table(inx, ts)

    def redraw(self):
        """Draw the shown frame again, after a change of the settings. During draw it only sets
        the dirty flag, the running draw then draws everything."""
        self._dirty = True
        if self.transport is not None and not self._drawing:
            self.transport.redraw()

    def _update_frame_table(self, inx: int, ts: int):
        first = self.transport.first_ts if self.transport.first_ts is not None else ts
        since = ts - first
        self.frame_table.set_rows([
            ("Time", self.frame_time.text(ts)),
            ("Date", self.frame_time.date_text(ts)),
            ("Since start", format_play_time(since, since >= 3_600_000)),
            ("Sequence number", self.frame_seq(inx)),
            ("Frames received", f"{self.received:,}"),
            ("Removed from buffer", f"{self.removed:,}"),
        ])

    def _update_stats(self):
        now = time.monotonic()
        t0, n0 = self._rate_mark
        if self.ended:
            self.stat_input.set_value("ended" if self.is_live else "loaded")
        elif now - t0 >= 0.9:
            rate = (self.received - n0) / (now - t0)
            self._rate_mark = (now, self.received)
            self.stat_input.set_value(f"{rate:.1f} fps" if self.received else "-")
        if self.timestamps:
            span = (self.timestamps[-1] - self.timestamps[0]) / 1000
            self.stat_buffer.set_value(f"{len(self.timestamps):,}  ·  {span:.1f} s")

    def _help_sections(self):
        return [
            ("Playback", [("Space", "Play / pause"), ("←  →", "One frame back / forward"),
                          ("Shift ← →", "Ten frames back / forward"), ("Home", "First buffered frame"),
                          ("L  End", "Follow the newest frame"), ("[  ]", "Slower / faster playback")]),
            ("Window", [("H", "Show / hide the side panel"), ("P", "Screenshot, saved and copied"),
                        ("F11", "Full screen"), ("R", "Reset the view"), ("F1", "This help"),
                        ("Esc", "Remove markers, leave a text field")]),
            ("Plots", self.help_plot_section()),
        ]

    def _on_key(self, event) -> bool:
        # a window of the plotter with the property ownKeys handles its keys itself, other
        # windows, like the popped out camera video, control the plotter
        active = QApplication.activeWindow()
        if active is not None and active is not self.win and active.property("ownKeys"):
            return False
        if self.win.help.isVisible():
            self.win.help.hide()
            return True
        key = event.key()
        if key in (Qt.Key_F1, Qt.Key_Question):
            self.win.help.toggle()
            return True
        if key == Qt.Key_Escape:
            for plot in self.win.findChildren(LinePlot):
                plot.clear_pin()
            self.on_escape()
            self.win.setFocus()
            return True
        if key == Qt.Key_F11:
            self.win.toggle_full_screen()
            return True
        if key == Qt.Key_H:
            self.win.panel_btn.toggle()
            return True
        if key == Qt.Key_P:
            self.screenshot()
            return True
        if self.transport is None:
            return False
        if self.on_key(event):
            return True
        if key in (Qt.Key_A, Qt.Key_D) and self._move_pin(-1 if key == Qt.Key_A else 1):
            return True
        t = self.transport
        shift = bool(event.modifiers() & Qt.ShiftModifier)
        if key == Qt.Key_Space:
            t.toggle_play_pause()
        elif key == Qt.Key_Left:
            t.step(-10 if shift else -1)
        elif key == Qt.Key_Right:
            t.step(10 if shift else 1)
        elif key == Qt.Key_Home:
            t.go_first()
        elif key in (Qt.Key_End, Qt.Key_L):
            t.trigger_latest()
        elif key == Qt.Key_BracketLeft:
            self.win.transport_bar.change_speed(-1)
        elif key == Qt.Key_BracketRight:
            self.win.transport_bar.change_speed(1)
        elif key == Qt.Key_R:
            self.reset_view()
        else:
            return False
        return True

    @staticmethod
    def _move_pin(direction: int) -> bool:
        """Move the pinned marker of the line plot that has the focus, False without one."""
        widget = QApplication.focusWidget()
        while widget is not None and not isinstance(widget, LinePlot):
            widget = widget.parentWidget()
        if widget is None:
            return False
        widget.move_pin(direction)
        return True

    # ------------------------------------------------------------- screenshot

    def screenshot(self):
        pix = self.win.plot_area.grab()
        QApplication.clipboard().setPixmap(pix)
        try:
            from NoveldaUtils.local_settings import recordings_dir
            folder = recordings_dir() / "Screenshots"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{self.settings_name}_{datetime.now():%Y%m%d_%H%M%S}.png"
            pix.save(str(path))
            self.win.toast.show_text(f"Screenshot copied to the clipboard and saved to\n{path}")
        except OSError as e:
            self.win.toast.show_text(f"Screenshot copied to the clipboard, saving it failed: {e}")

    # --------------------------------------------------------------- settings

    def pref(self, key: str, default):
        """A saved view setting of this plotter, default when there is none."""
        value = self.settings.value(f"{self.settings_name}/{key}", None)
        if value is None:
            return default
        try:
            if isinstance(default, bool):
                return str(value).lower() in ("true", "1")
            return type(default)(value)
        except (TypeError, ValueError):
            return default

    def set_pref(self, key: str, value):
        self.settings.setValue(f"{self.settings_name}/{key}", value)

    def colormap_box(self, on_change) -> QComboBox:
        """A choice of th.COLORMAPS that shows self.cmap. A new choice becomes self.cmap, is saved
        and goes to on_change(name)."""
        box = QComboBox()
        for name in th.COLORMAPS:
            box.addItem(th.COLORMAP_NAMES[name], name)
        box.setCurrentIndex(max(0, box.findData(self.cmap)))

        def changed(_inx: int):
            self.cmap = box.currentData()
            self.set_pref("colormap", self.cmap)
            on_change(self.cmap)

        box.currentIndexChanged.connect(changed)
        return box

    def _restore_window(self):
        geometry = self.settings.value(f"{self.settings_name}/geometry")
        if geometry is None or not self.win.restoreGeometry(geometry):
            screen = self.app.primaryScreen().availableGeometry()
            w, h = min(1680, int(screen.width() * 0.92)), min(1020, int(screen.height() * 0.9))
            self.win.resize(w, h)
            self.win.move(screen.x() + (screen.width() - w) // 2, screen.y() + (screen.height() - h) // 2)
        splitter = self.settings.value(f"{self.settings_name}/splitter")
        if splitter is not None:
            self.win.splitter.restoreState(splitter)
        self.win.panel_btn.setChecked(self.pref("panel", True))

    def _save_window(self):
        if self.settings is None or self.win is None:
            return
        self.set_pref("geometry", self.win.saveGeometry())
        self.set_pref("splitter", self.win.splitter.saveState())
        self.set_pref("panel", self.win.panel_btn.isChecked())
        self.settings.sync()
