# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
Camera setup window, shown before a camera recording when the RecordVideo section of the
setup json has "ShowCameraSetup" : "true". Shows the live camera image and the recording
settings, and starts the recording with or without video, or cancels the run.

Started by NoveldaUtils/VidRecorder/video_recorder.py, which reads the result from stdout. Can also
be run alone to look at a camera.
argv:   --param KEY=VALUE (repeated), RecordVideo values in .par syntax, the start values
        --base-name NAME, name of the radar recording, for the video file name in the window
stdout: one json line, {"Result": "Record" | "NoVideo" | "Cancel", "RecordVideo": {...}},
        "RecordVideo" only with "Record", the chosen values in .par syntax
"""

import argparse
import json
import sys
import threading
import time
from collections import deque
from pathlib import Path

import NoveldaUtils.qt_misc as qm
from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout,
                               QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout)

from CameraSource.camera_io import OTHER_BACKENDS, default_backend, open_camera
from CameraSource.camera_preview import FrameView
from NoveldaUtils.misc import set_windows_app_id
from NoveldaUtils.VidRecorder.video_recorder import (RECORD_VIDEO_KEY, SETUP_CANCEL, SETUP_NO_VIDEO, SETUP_RECORD,
                                              video_file_names)

MAX_DEVICE_ID = 9
RESOLUTIONS = ("0x0", "640x480", "1280x720", "1920x1080")
CODECS = ("mp4v", "MJPG")
MAX_CAMERA_DELAY_MS = 10000
CAMERA_DELAY_STEP_MS = 10
FPS_WINDOW_S = 1.0
STATUS_PERIOD_S = 0.5
ERROR_STYLE = "color: #ff6b6b;"


def _unquote(val: str) -> str:
    return val.strip().strip("\"")


def _number(val: str, default, kind=int):
    try:
        return kind(_unquote(val or ""))
    except ValueError:
        return default


def _bool(val: str, default: bool) -> bool:
    val = _unquote(val or "").lower()
    return val == "true" if val in ("true", "false") else default


def _par_bool(val: bool) -> str:
    return "true" if val else "false"


def _select(combo: QComboBox, data: str, text: str):
    """Select the item with data, a value that is not in the list is added."""
    index = combo.findData(data)
    if index < 0:
        combo.addItem(text, data)
        index = combo.count() - 1
    combo.setCurrentIndex(index)


def _resolution_text(data: str) -> str:
    return "Camera default" if data == "0x0" else data.replace("x", " x ")


def _codec_text(codec: str) -> str:
    return f"{codec} ({Path(video_file_names('', codec)[0]).suffix})"


class CameraReader(QThread):
    """Reads the camera frames in its own thread, so the window reacts while it waits for the camera."""

    frame_ready = Signal(object, object)  # frame, its time in ms with the camera delay subtracted
    status = Signal(str, bool)  # text, is error

    def __init__(self):
        super().__init__()
        self.camera_delay_ms = 0
        self._lock = threading.Lock()
        self._new_settings = None
        self._running = True

    def open(self, device_id: int, backend: str, width: int, height: int):
        """Open this camera. The camera that is open now is closed."""
        with self._lock:
            self._new_settings = (device_id, backend, width, height)

    def stop(self):
        self._running = False
        self.wait()

    def run(self):
        try:
            self._read_frames()
        except Exception as e:
            self.status.emit(f"Camera error: {e}", True)

    def _read_frames(self):
        cap = None
        device_id = None
        times = deque()
        last_status = 0.0
        try:
            while self._running:
                with self._lock:
                    settings, self._new_settings = self._new_settings, None
                if settings is not None:
                    if cap is not None:
                        cap.release()
                        cap = None
                    device_id = settings[0]
                    self.status.emit(f"Opening camera {device_id} ...", False)
                    try:
                        cap = open_camera(*settings)
                    except (RuntimeError, ValueError) as e:
                        self.status.emit(str(e), True)
                    times.clear()

                if cap is None:
                    self.msleep(50)
                    continue

                ok, frame = cap.read()
                if not ok:
                    self.status.emit(f"No frame from camera {device_id}", True)
                    cap.release()
                    cap = None
                    continue

                now = time.perf_counter()
                times.append(now)
                while now - times[0] > FPS_WINDOW_S:
                    times.popleft()
                # the same time as in the sync file of the recording
                self.frame_ready.emit(frame, time.time_ns() // 1_000_000 - self.camera_delay_ms)

                if now - last_status >= STATUS_PERIOD_S and len(times) > 1:
                    last_status = now
                    fps = (len(times) - 1) / (times[-1] - times[0])
                    height, width = frame.shape[:2]
                    self.status.emit(f"{width} x {height}, {fps:.1f} FPS from the camera", False)
        finally:
            if cap is not None:
                cap.release()


class CameraSetupWindow(QDialog):

    def __init__(self, params: dict[str, str], base_name: str = ""):
        super().__init__()
        self.result_name = SETUP_CANCEL
        self._base_name = base_name

        self.setWindowTitle("Camera setup")
        qm.set_novelda_icon(self)
        self.resize(960, 540)

        self.view = FrameView()
        self.view.setMinimumSize(480, 270)
        self.status_label = QLabel()

        self.device_spin = QSpinBox()
        self.device_spin.setRange(0, MAX_DEVICE_ID)
        self.device_spin.setValue(_number(params.get("DeviceID"), 0))

        self.backend_combo = QComboBox()
        self.backend_combo.addItem(f"Default ({default_backend()})", "")
        for name in OTHER_BACKENDS.get(sys.platform, ()) + ("CAP_ANY",):
            self.backend_combo.addItem(name, name)
        backend = _unquote(params.get("CaptureBackendAPI", ""))
        _select(self.backend_combo, "" if backend == default_backend() else backend, backend)

        self.resolution_combo = QComboBox()
        for data in RESOLUTIONS:
            self.resolution_combo.addItem(_resolution_text(data), data)
        resolution = (f"{_number(params.get('VideoFrameWidth'), 0)}x"
                      f"{_number(params.get('VideoFrameHeight'), 0)}")
        _select(self.resolution_combo, resolution, _resolution_text(resolution))

        self.rate_spin = QDoubleSpinBox()
        self.rate_spin.setRange(0.0, 120.0)
        self.rate_spin.setDecimals(1)
        self.rate_spin.setSuffix(" FPS")
        self.rate_spin.setSpecialValueText("Every camera frame")
        self.rate_spin.setValue(_number(params.get("FrameRate"), 0.0, float))

        self.codec_combo = QComboBox()
        for codec in CODECS:
            self.codec_combo.addItem(_codec_text(codec), codec)
        codec = _unquote(params.get("VideoCodec", CODECS[0]))
        _select(self.codec_combo, codec, _codec_text(codec))

        self.delay_spin = QSpinBox()
        self.delay_spin.setRange(-MAX_CAMERA_DELAY_MS, MAX_CAMERA_DELAY_MS)
        self.delay_spin.setSingleStep(CAMERA_DELAY_STEP_MS)
        self.delay_spin.setSuffix(" ms")
        self.delay_spin.setValue(round(_number(params.get("CameraDelay_ms"), 0.0, float)))
        self.delay_spin.setToolTip("Time from the camera image to the frame in the computer.\n"
                                   "Subtracted from the frame times in the video and the sync file.")

        self.show_live_check = QCheckBox("Show the video while recording")
        self.show_live_check.setToolTip("In the plotter window, or in a window of its own when the run "
                                        "has no plotter")
        self.show_live_check.setChecked(_bool(params.get("ShowLiveVideo"), True))

        self.file_label = QLabel()
        self.cancel_btn = QPushButton("Cancel")
        self.no_video_btn = QPushButton("Record without video")
        self.start_btn = QPushButton("Start recording")
        self.start_btn.setDefault(True)
        self.start_btn.setEnabled(False)

        form = QFormLayout()
        form.addRow("Camera", self.device_spin)
        form.addRow("Interface", self.backend_combo)
        form.addRow("Resolution", self.resolution_combo)
        form.addRow("Frame rate to save", self.rate_spin)
        form.addRow("Video format", self.codec_combo)
        form.addRow("Camera delay", self.delay_spin)
        form.addRow(self.show_live_check)
        # on Linux and macOS the only other interface is CAP_ANY, which gives the default one
        form.setRowVisible(self.backend_combo, sys.platform in OTHER_BACKENDS)
        settings = QVBoxLayout()
        settings.addLayout(form)
        settings.addStretch(1)

        preview = QVBoxLayout()
        preview.addWidget(self.view, 1)
        preview.addWidget(self.status_label)

        top = QHBoxLayout()
        top.addLayout(preview, 1)
        top.addLayout(settings)

        buttons = QHBoxLayout()
        buttons.addWidget(self.file_label, 1)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.no_video_btn)
        buttons.addWidget(self.start_btn)

        layout = QVBoxLayout(self)
        layout.addLayout(top, 1)
        layout.addLayout(buttons)

        self.reader = CameraReader()
        self.reader.camera_delay_ms = self.delay_spin.value()
        self.reader.frame_ready.connect(self._on_frame)
        self.reader.status.connect(self._on_status)

        self.device_spin.valueChanged.connect(self._open_camera)
        self.backend_combo.currentIndexChanged.connect(self._open_camera)
        self.resolution_combo.currentIndexChanged.connect(self._open_camera)
        self.codec_combo.currentIndexChanged.connect(self._update_file_label)
        self.delay_spin.valueChanged.connect(self._on_delay_changed)
        self.cancel_btn.clicked.connect(self.reject)
        self.no_video_btn.clicked.connect(lambda: self._finish(SETUP_NO_VIDEO))
        self.start_btn.clicked.connect(lambda: self._finish(SETUP_RECORD))

        self._update_file_label()
        self._open_camera()
        self.reader.start()

    def _resolution(self) -> tuple[int, int]:
        width, height = self.resolution_combo.currentData().split("x")
        return int(width), int(height)

    def _open_camera(self):
        # Start is enabled again with the first frame of the new camera
        self.start_btn.setEnabled(False)
        self.reader.open(self.device_spin.value(), self.backend_combo.currentData(), *self._resolution())

    def _on_frame(self, frame, timestamp_ms):
        self.view.set_frame(frame)
        delay = self.delay_spin.value()
        self.view.info.set_frame_info(timestamp_ms, (("Camera delay", f"{delay} ms, subtracted"),))
        self.start_btn.setEnabled(True)

    def _on_status(self, text: str, is_error: bool):
        self.status_label.setText(text)
        self.status_label.setStyleSheet(ERROR_STYLE if is_error else "")
        if is_error:
            self.start_btn.setEnabled(False)

    def _on_delay_changed(self, delay_ms: int):
        self.reader.camera_delay_ms = delay_ms

    def _update_file_label(self):
        if self._base_name:
            video_name, _ = video_file_names(self._base_name, self.codec_combo.currentData())
            self.file_label.setText(f"Video file: {video_name}")

    def _finish(self, result_name: str):
        self.result_name = result_name
        self.accept()

    def done(self, result: int):
        self.reader.stop()
        super().done(result)

    def chosen_params(self) -> dict[str, str]:
        """The RecordVideo values chosen in the window, in .par syntax."""
        width, height = self._resolution()
        return {
            "DeviceID": str(self.device_spin.value()),
            "CaptureBackendAPI": f"\"{self.backend_combo.currentData()}\"",
            "VideoFrameWidth": str(width),
            "VideoFrameHeight": str(height),
            "FrameRate": f"{self.rate_spin.value():.1f}",
            "VideoCodec": f"\"{self.codec_combo.currentData()}\"",
            "CameraDelay_ms": str(self.delay_spin.value()),
            "ShowLiveVideo": _par_bool(self.show_live_check.isChecked()),
        }


def main():
    parser = argparse.ArgumentParser(description="Camera setup window before a camera recording")
    parser.add_argument("--param", action="append", default=[], metavar="KEY=VALUE",
                        help="RecordVideo value in .par syntax, can be repeated")
    parser.add_argument("--base-name", default="", help="name of the radar recording")
    args = parser.parse_args()
    params = dict(kv.split("=", 1) for kv in args.param)

    set_windows_app_id("Novelda.X7Demos.Camera")
    app = QApplication(sys.argv[:1])
    qm.apply_dark_theme(app)

    win = CameraSetupWindow(params, args.base_name)
    win.show()
    win.raise_()
    win.activateWindow()
    win.exec()

    result = {"Result": win.result_name}
    if win.result_name == SETUP_RECORD:
        result[RECORD_VIDEO_KEY] = win.chosen_params()
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
