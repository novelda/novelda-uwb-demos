# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
Camera recording node. Reads the camera frames with OpenCV, saves them to a video file
and a sync file (one json line per saved frame), and shows them in a preview window or,
with LiveViewName, copies them into the shared memory region that the plotter shows them
from (NoveldaUtils/VidRecorder/live_view.py).

The time of a frame is the time it is read, minus CameraDelay_ms. The camera takes the image
some time before the node reads it. CameraDelay_ms is that delay, the node does not measure it.

The node has no inputs and sends no SignalFrame. NoveldaUtils/VidRecorder/CameraSource.sfw runs it.
Every camera frame is read into the same buffer, and the video writer and the preview
use that buffer, so no frame is resized or converted in Python. The live view is one copy.
"""

import time
from pathlib import Path

import cv2
import numpy as np

from PySignalFlow import ProcessResult

from CameraSource.camera_io import open_camera

# the first frames after opening a camera can come slower while the exposure settles
FPS_SETTLE_FRAMES = 5
FPS_MEASURE_S = 1.0


def _value(section, key, default):
    """Value of a parameter with the type of default, default when the section does not have it."""
    if key not in section:
        return default
    values = section[key].values
    # strings come as a list, numbers and bools as an array
    return type(default)(values[0] if isinstance(values, list) else np.asarray(values)[0])


class CameraSource:
    def __init__(self, *_):
        self.device_id = 0
        self.capture_backend = ""
        self.frame_rate = 0.0
        self.frame_width = 0
        self.frame_height = 0
        self.codec = "mp4v"
        self.camera_delay_ms = 0
        self.show_live_video = True
        self.live_view_name = ""
        self.save_video = True
        self.video_file = ""
        self.sync_file = ""
        self.root_dir = ""

        self._cap = None
        self._writer = None
        self._sync = None
        self._preview = None
        self._live = None
        self._info = ()
        self._frame = None
        self._grab_waits = True
        self._save_every_frame = True
        self._period = 0.0
        self._tolerance = 0.0
        self._next_save = 0.0
        self._saved_frames = 0

    def set_parameters(self, context, parameters, section_names):
        self.root_dir = context.rootdir
        for name in section_names:
            if name not in parameters:
                continue
            sec = parameters[name]
            self.device_id = _value(sec, "DeviceID", self.device_id)
            self.capture_backend = _value(sec, "CaptureBackendAPI", self.capture_backend)
            self.frame_rate = _value(sec, "FrameRate", self.frame_rate)
            self.frame_width = _value(sec, "VideoFrameWidth", self.frame_width)
            self.frame_height = _value(sec, "VideoFrameHeight", self.frame_height)
            self.codec = _value(sec, "VideoCodec", self.codec)
            self.camera_delay_ms = _value(sec, "CameraDelay_ms", self.camera_delay_ms)
            self.show_live_video = _value(sec, "ShowLiveVideo", self.show_live_video)
            self.live_view_name = _value(sec, "LiveViewName", self.live_view_name)
            self.save_video = _value(sec, "SaveVideo", self.save_video)
            self.video_file = _value(sec, "VideoFileName", self.video_file)
            self.sync_file = _value(sec, "SyncFileName", self.sync_file)

        if len(self.codec) != 4:
            raise ValueError(f"CameraSource: VideoCodec must have 4 characters, not \"{self.codec}\"")

    def buildup(self):
        cap = self._open_camera()

        ok, self._frame = cap.read()
        if not ok:
            raise RuntimeError(f"CameraSource: camera {self.device_id} does not deliver frames")
        height, width = self._frame.shape[:2]

        # before the frame rate is measured, so frames queued during the PySide6 import are not counted
        if self.show_live_video:
            from CameraSource.camera_preview import CameraPreview
            self._preview = CameraPreview(self._frame, f"Camera {self.device_id}")

        for _ in range(FPS_SETTLE_FRAMES):
            self._grab()
        camera_fps = self._measure_fps()

        # FrameRate 0, or at or above the camera frame rate, saves every frame at the measured
        # camera frame rate. A lower FrameRate saves the frames that keep the video at FrameRate.
        self._save_every_frame = self.frame_rate <= 0 or self.frame_rate >= camera_fps
        # 2 decimals: the mp4v codec does not take every frame rate above 65.5 with more
        fps = round(camera_fps if self._save_every_frame else self.frame_rate, 2)
        self._period = 1.0 / fps
        # a frame up to half a camera frame early is still saved, so camera jitter does not drop frames
        self._tolerance = 0.5 / camera_fps
        self._next_save = time.perf_counter()

        print(f"CameraSource: camera {self.device_id} ({cap.getBackendName()}) {width}x{height}, "
              f"{camera_fps:.1f} FPS measured, {cap.get(cv2.CAP_PROP_FPS):.1f} FPS reported")

        if self.save_video and self.video_file:
            self._open_files(fps, width, height)
            print(f"CameraSource: saving {fps:.1f} FPS with VideoCodec {self.codec}, "
                  f"CameraDelay_ms {self.camera_delay_ms}")

        if self.live_view_name:
            from NoveldaUtils.VidRecorder.live_view import LiveFrameWriter
            self._live = LiveFrameWriter(self.live_view_name, width, height, fps)

        # the rows of the info label of the preview window that stay the same
        self._info = (("Resolution", f"{width} x {height}"), ("Frame rate", f"{fps:.1f} FPS"),
                      ("Format", self.codec), ("Camera delay", f"{self.camera_delay_ms} ms, subtracted"),
                      ("Camera", f"{self.device_id} ({cap.getBackendName()})"),
                      ("File", Path(self.video_file).name if self.video_file else None))

    def _open_camera(self):
        self._cap = open_camera(self.device_id, self.capture_backend, self.frame_width, self.frame_height)
        # DSHOW waits for the frame in retrieve(), its grab() returns at once
        self._grab_waits = self._cap.getBackendName() != "DSHOW"
        return self._cap

    def _open_files(self, fps, width, height):
        video_fp = Path(self.root_dir, self.video_file)
        self._writer = cv2.VideoWriter(str(video_fp), cv2.CAP_FFMPEG, cv2.VideoWriter_fourcc(*self.codec),
                                       fps, (width, height))
        if not self._writer.isOpened():
            raise RuntimeError(f"CameraSource: can not write {video_fp} with VideoCodec {self.codec}")

        if not self.sync_file:
            raise ValueError("CameraSource: SyncFileName is not set")
        # line buffered: the recorder sees the first saved frame in the sync file
        self._sync = open(Path(self.root_dir, self.sync_file), "w", buffering=1, newline="\n")

    def _grab(self):
        """Wait for the next camera frame. It is in self._frame after _retrieve()."""
        ok = self._cap.grab() if self._grab_waits else self._cap.read(self._frame)[0]
        if not ok:
            raise RuntimeError(f"CameraSource: no frame from camera {self.device_id}")

    def _retrieve(self):
        if not self._grab_waits:
            return
        ok, frame = self._cap.retrieve(self._frame)
        if not ok:
            raise RuntimeError(f"CameraSource: no frame from camera {self.device_id}")
        if frame is not self._frame:
            raise RuntimeError(f"CameraSource: camera {self.device_id} changed the frame size")

    def _measure_fps(self):
        self._grab()
        start = time.perf_counter()
        frames = 0
        elapsed = 0.0
        while elapsed < FPS_MEASURE_S:
            self._grab()
            frames += 1
            elapsed = time.perf_counter() - start
        return frames / elapsed

    def process(self, signalBuffers):
        self._grab()
        # the time the camera took the image, the sync file and the live view use it
        timestamp_ms = time.time_ns() // 1_000_000 - self.camera_delay_ms

        if not self._save_every_frame:
            now = time.perf_counter()
            if now + self._tolerance < self._next_save:
                return None, ProcessResult.Break
            self._next_save += self._period
            # restart the timeline when the camera has fallen behind it, e.g. after a stall
            if self._next_save < now:
                self._next_save = now + self._period

        self._retrieve()
        frame = self._frame

        if self._writer is not None:
            self._writer.write(frame)
            self._saved_frames += 1
            self._sync.write(f"{{\"TimeStamp\": {timestamp_ms}, "
                             f"\"RGBCameraRecorderData\": {{\"VideoFrameNumber\": {self._saved_frames}}}}}\n")

        if self._live is not None:
            self._live.write(frame, timestamp_ms, self._saved_frames)

        if self._preview is not None:
            self._preview.show_frame(timestamp_ms, (("Frame", self._saved_frames),) + self._info)

        # the video and the sync file are the output, Break sends no SignalFrame
        return None, ProcessResult.Break

    def teardown(self):
        if self._cap is not None:
            self._cap.release()
        if self._writer is not None:
            self._writer.release()
            print(f"CameraSource: saved {self._saved_frames} video frames")
        if self._sync is not None:
            self._sync.close()
        if self._preview is not None:
            self._preview.close()
        if self._live is not None:
            self._live.close()
