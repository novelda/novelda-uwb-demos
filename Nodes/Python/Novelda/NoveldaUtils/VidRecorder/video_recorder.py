# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
Camera video recording next to a live radar recording.

A setup json with a "RecordVideo" section records the camera in parallel with the
radar flow. This only happens in live runs with "DoRecording" : true and "Enabled" : "true"
in the section, the section is ignored otherwise. Apart from "Enabled" and "ShowCameraSetup"
the section holds cameraSource parameters in .par syntax, all optional (defaults in CameraSource.par):

    "RecordVideo" : {
        "Enabled" : "true",
        "ShowCameraSetup" : "true",
        "DeviceID" : "0",
        "FrameRate" : "0.0",
        "VideoCodec" : "\"mp4v\"",
        "CameraDelay_ms" : "0"
    }

CameraDelay_ms is the delay of the camera image in ms. CameraSource subtracts it from the
frame times in the sync file, so the video plays in sync with the radar data.

With "ShowLiveVideo" : "true" (the default) the camera image is shown while recording: in the
Camera card of the plotter when the run has a plotter (DemoAdapter.has_plotter), else in a
window of the camera process. For the plotter, the camera process copies its frames into a
shared memory region (live_view.py), and the plotter finds it through LIVE_VIDEO_ENV.

With "ShowCameraSetup" : "true", start_video_recording() first shows the camera setup
window (camera_setup_gui.py, in its own process) with the section values, and records
with the values chosen there. The window can also start the radar recording without video,
or cancel the run.

start_video_recording() starts video_rec_proc.py, which runs the CameraSource flow
in its own process, and waits until the first video frame is saved. Then the radar
flow starts. VideoRecorder.stop() closes the child's stdin, the child cancels its
flow and the CameraSource node finalizes the video file in teardown(). Only a child
that does not stop within VIDEO_STOP_TIMEOUT_S is killed.

The video goes into the radar recording folder, and the saved recording preset gets VideoFilePath / VideoSyncPath in the adapter's
video_param_section, so the plotter shows the video when the recording is replayed, and
VideoCameraDelay_ms, the CameraDelay_ms the video was recorded with, which the plotter only shows.
The saved preset gets no RecordVideo section, because a playback doesn't record.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from NoveldaUtils.VidRecorder.live_view import LIVE_VIDEO_ENV, new_live_view_name

RECORD_VIDEO_KEY = "RecordVideo"
# in the RecordVideo section, only "true" (or a json true) records, a missing key does not
ENABLED_KEY = "Enabled"
# "true" shows the camera setup window before the recording, a missing key does not
SETUP_KEY = "ShowCameraSetup"

# "Result" of the camera setup window
SETUP_RECORD = "Record"
SETUP_NO_VIDEO = "NoVideo"
SETUP_CANCEL = "Cancel"

VIDEO_START_TIMEOUT_S = 15.0  # opening the camera and saving the first frame
VIDEO_STOP_TIMEOUT_S = 10.0   # finalizing the video file after the stop request
_START_POLL_S = 0.1

VIDEO_PROC_SCRIPT = Path(__file__).resolve().parent / "video_rec_proc.py"
SETUP_SCRIPT = Path(__file__).resolve().parent / "camera_setup_gui.py"

# set by the recorder, values for these in the RecordVideo section are ignored
_RECORDER_KEYS = ("VideoFileName", "SyncFileName", "SaveVideo", "LiveViewName")
# RecordVideo keys of the recorder, cameraSource has no such parameters. OverlayTimeAsText is
# in older presets, the time is now shown next to the video instead of written into it.
_OWN_KEYS = (ENABLED_KEY, SETUP_KEY, "OverlayTimeAsText")

# video file extension per VideoCodec (fourcc), other codecs get .mp4
_CODEC_EXTENSIONS = {"MJPG": ".avi", "XVID": ".avi", "DIVX": ".avi"}


def _par_value(val) -> str:
    """A preset value as .par text, the json may hold a bool or a number."""
    if isinstance(val, bool):
        return "true" if val else "false"
    return str(val)


def _is_true(val) -> bool:
    return _par_value(val).strip().lower() == "true"


class RecordingCancelled(Exception):
    """The user cancelled the run in the camera setup window."""


def video_file_names(base_name: str, codec: str) -> tuple[str, str]:
    """(video file name, sync file name) for a recording named base_name."""
    ext = _CODEC_EXTENSIONS.get(codec, ".mp4")
    return f"{base_name}_cam{ext}", f"{base_name}_cam_sync.json"


def add_video_to_preset(preset_fp: str, section: str | None, video_name: str, sync_name: str,
                        delay_ms: int):
    """
    Add the video paths and the camera delay the video was recorded with to section of a saved
    recording preset. The video is in the same folder as the preset, so the paths are the file
    names (relative to the preset json).
    """
    if not section:
        return
    with open(preset_fp, "r", encoding="utf-8") as f:
        preset = json.load(f)

    sec = preset.setdefault(section, {})
    sec["VideoFilePath"] = f"\"{video_name}\""
    sec["VideoSyncPath"] = f"\"{sync_name}\""
    sec["VideoCameraDelay_ms"] = str(delay_ms)

    with open(preset_fp, "w", encoding="utf-8") as f:
        json.dump(preset, f, indent=4, ensure_ascii=False)


def run_camera_setup(cfg: dict, base_name: str) -> tuple[str, dict]:
    """
    Show the camera setup window with the RecordVideo values of cfg and wait until it is
    closed. Returns the result (SETUP_RECORD, SETUP_NO_VIDEO or SETUP_CANCEL) and, for
    SETUP_RECORD, the chosen RecordVideo values in .par syntax.
    """
    cmd = [sys.executable, str(SETUP_SCRIPT), "--base-name", base_name]
    for key, val in cfg.items():
        if key not in _RECORDER_KEYS and key not in _OWN_KEYS:
            cmd += ["--param", f"{key}={_par_value(val)}"]

    print("Waiting for the camera setup window")
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, text=True)

    # the result is the last stdout line, other lines are shown as they are
    lines = proc.stdout.strip().splitlines()
    for line in lines[:-1]:
        print(line)
    try:
        result = json.loads(lines[-1])
    except (IndexError, ValueError):
        raise RuntimeError(f"Camera setup window exited with code {proc.returncode} "
                           "without a result, see the output above") from None
    return result["Result"], result.get(RECORD_VIDEO_KEY, {})


def _par_int(val, default: int = 0) -> int:
    try:
        return round(float(_par_value(val).strip().strip("\"")))
    except ValueError:
        return default


class VideoRecorder:
    """One camera recording in a child process, see the module docstring."""

    def __init__(self, video_fp: Path, sync_fp: Path, params: dict[str, str]):
        self.video_fp = Path(video_fp)
        self.sync_fp = Path(sync_fp)
        # cameraSource parameters in .par syntax, passed to the child as arguments
        self.params = params
        self.proc: subprocess.Popen = None

    def start(self, timeout_s: float = VIDEO_START_TIMEOUT_S):
        """Start the camera process and wait until it has saved its first frame."""
        cmd = [sys.executable, str(VIDEO_PROC_SCRIPT)]
        for key, val in self.params.items():
            cmd += ["--param", f"{key}={val}"]

        # own process group / session: a Ctrl+C in the demo console reaches only the
        # demo, which then stops the recording through stop()
        if os.name == "nt":
            popen_kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        else:
            popen_kw = {"start_new_session": True}

        # an old sync file would look like a started camera in _wait_for_first_frame
        self.sync_fp.unlink(missing_ok=True)

        print(f"Starting video recording: {self.video_fp}")
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, **popen_kw)

        try:
            self._wait_for_first_frame(timeout_s)
        except BaseException:
            # No frame is saved yet, so there is no video file to finalize. A camera process
            # that hangs while it opens the camera would not see a stop request.
            proc, self.proc = self.proc, None
            proc.kill()
            proc.wait()
            raise

    def _wait_for_first_frame(self, timeout_s: float):
        # cameraSource writes one sync line per saved frame, so data in the sync
        # file means the camera is open and the video file is being written
        end = time.monotonic() + timeout_s
        while not self._first_frame_saved():
            if self.proc.poll() is not None:
                raise RuntimeError(f"Video recording process exited with code {self.proc.returncode} "
                                   "before the first frame, see the output above")
            if time.monotonic() > end:
                raise RuntimeError(f"No video frame saved within {timeout_s:.0f} s, "
                                   "check the camera and the RecordVideo parameters")
            time.sleep(_START_POLL_S)

    def _first_frame_saved(self) -> bool:
        try:
            return self.sync_fp.stat().st_size > 0
        except FileNotFoundError:
            return False

    def stop(self, timeout_s: float = VIDEO_STOP_TIMEOUT_S):
        """Stop the recording and wait until the video file is finalized. Safe to call more than once."""
        os.environ.pop(LIVE_VIDEO_ENV, None)
        if self.proc is None:
            return
        proc, self.proc = self.proc, None

        # the closed pipe is the stop request, the child's cancel function sees it
        if proc.stdin is not None and not proc.stdin.closed:
            proc.stdin.close()

        try:
            proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            print(f"Warning: video recording did not stop within {timeout_s:.0f} s and was killed, "
                  f"{self.video_fp.name} may not play")
            return

        if proc.returncode == 0:
            print(f"Video recording stopped: {self.video_fp}")
        else:
            print(f"Warning: video recording process exited with code {proc.returncode}")


def start_video_recording(adapter) -> VideoRecorder | None:
    """
    Start the camera recording that the adapter's preset asks for, before the radar
    flow runs. Returns None when the preset has no RecordVideo section, the section is
    not enabled, the run is not a live recording, or "Record without video" is chosen
    in the camera setup window. Raises RecordingCancelled when the run is cancelled in
    the camera setup window. Call stop() on the result when the radar flow has ended.
    """
    cfg = adapter.stp.get(RECORD_VIDEO_KEY)
    if not isinstance(cfg, dict):
        return None

    if not _is_true(cfg.get(ENABLED_KEY, False)):
        return None

    # rec_fp is set by parse_common_params only in live runs with DoRecording
    if adapter.rec_fp is None:
        return None

    # next to the radar recording made by prep_rec_dir
    rec_dir = Path(adapter.rec_fp).parent
    base_name = Path(adapter.rec_fp).stem

    if _is_true(cfg.get(SETUP_KEY, False)):
        result, chosen = run_camera_setup(cfg, base_name)
        if result == SETUP_CANCEL:
            # the runner removes the new recording folder, it has no radar data
            raise RecordingCancelled("Recording cancelled in the camera setup window")
        if result == SETUP_NO_VIDEO:
            print("Recording without video, as chosen in the camera setup window")
            return None
        # a new dict, the preset itself stays as it was loaded
        cfg = {**cfg, **chosen}

    # without VideoCodec the node records with the default of CameraSource.par
    codec = _par_value(cfg.get("VideoCodec", "")).strip().strip("\"") or "mp4v"
    video_name, sync_name = video_file_names(base_name, codec)
    video_fp = rec_dir / video_name
    sync_fp = rec_dir / sync_name

    params = {key: _par_value(val) for key, val in cfg.items()
              if key not in _RECORDER_KEYS and key not in _OWN_KEYS}
    params["VideoFileName"] = f"\"{video_fp.as_posix()}\""
    params["SyncFileName"] = f"\"{sync_fp.as_posix()}\""
    params["SaveVideo"] = "true"

    # the plotter shows the camera image, so the camera process opens no window of its own
    live_name = None
    if _is_true(params.get("ShowLiveVideo", "true")) and adapter.has_plotter():
        live_name = new_live_view_name()
        params["LiveViewName"] = f"\"{live_name}\""
        params["ShowLiveVideo"] = "false"

    recorder = VideoRecorder(video_fp, sync_fp, params)
    recorder.start()

    try:
        if live_name is not None:
            # the plotter process starts later, with the radar flow, and inherits it
            os.environ[LIVE_VIDEO_ENV] = json.dumps({
                "shm": live_name, "file": video_name, "codec": codec,
                "delay_ms": _par_int(cfg.get("CameraDelay_ms", 0)), "device": _par_int(cfg.get("DeviceID", 0))})

        if adapter.rec_preset_fp is not None:
            add_video_to_preset(adapter.rec_preset_fp, adapter.video_param_section, video_name, sync_name,
                                _par_int(cfg.get("CameraDelay_ms", 0)))
    except BaseException:
        # the caller does not get the recorder, so nothing else would stop the camera process
        recorder.stop()
        raise

    return recorder
