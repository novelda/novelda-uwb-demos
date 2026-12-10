# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

import json
import math
import os
import sys
import numpy as np
import psutil
from copy import deepcopy
from pathlib import Path
from datetime import datetime

from NoveldaUtils.preset_source import OLD_KEYS, PLAYBACK, SOURCE_KEY

if os.name == "nt":
    import _winapi
    import msvcrt
else:
    import select

# Range bins of a range-Doppler map at most: X7 has 16 range bins per mframe and at most
# 12 mframes, X4 has 192 with downconversion (SignalFlow X7Configuration.h, X4Configuration.h)
MAX_RD_RANGE_BINS = 192

# The plotters keep their buffered data frames in at most this part of the RAM
PLOT_BUFFER_RAM_FRACTION = 0.25

# 10 / ln(10), a Python float so float32 arrays stay float32. numpy has a SIMD log for
# float32 but no SIMD log10, so ln(x) * _DB_PER_LN is 2 to 4 times faster than 10 * log10(x).
# For float32 the dB values differ by at most 2e-5 dB (1 to 2 float32 steps).
_DB_PER_LN = 10 / math.log(10)

def format_play_time(ms: int, with_hours: bool = False) -> str:
    """Time in ms as mm:ss.mmm, or as h:mm:ss.mmm with_hours."""
    s, ms = divmod(max(int(ms), 0), 1000)
    m, s = divmod(s, 60)
    if with_hours:
        h, m = divmod(m, 60)
        return f"{h}:{m:02d}:{s:02d}.{ms:03d}"
    return f"{m:02d}:{s:02d}.{ms:03d}"

def merge_presets(base: dict, override: dict) -> dict:
    """A copy of base with override's values on top, nested sections merged key by key."""

    merged = deepcopy(base)

    for key, val in override.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_presets(merged[key], val)
        else:
            merged[key] = deepcopy(val)

    return merged

def prep_rec_dir(preset_json: dict, recdir: str, recprefix: str, ignore_keys: list[str]=[],
                 base_preset: dict=None, demo: str=None) -> tuple[str, str]:
    """
    Prepares the recording directory by ensuring it exists and updating the preset JSON file
    with the recording path. The folder is <recprefix><YYYYMMDDTHHMMSS>, and the files in it
    have only the date and time in their names: <YYYYMMDDTHHMMSS>.sig and
    <YYYYMMDDTHHMMSS>_preset.json.

    Args:
        preset_json (dict): The json file as dict
        recdir (str): Directory where recordings will be saved.
        recprefix (str): Start of the name of the recording folder.
        ignore_keys (list[str]): Keys left out of the saved preset.
        base_preset (dict): Preset the saved one is built on top of, so a barebones
            recording preset can be saved as a full playback preset. Anything also in
            preset_json is overridden by it.
        demo (str): Demo folder below Demos, e.g. "ULPP/ULPP", saved as "Demo" in the
            saved preset so the demo launcher can list the recording under its demo.

    Returns:
        tuple[str, str]: The full paths of the recording file and of the saved preset.
    """
    recdir_path = Path(recdir).resolve()
    base_name = datetime.now().strftime("%Y%m%dT%H%M%S")

    full_dir = recdir_path / (recprefix + base_name)
    try:
        os.makedirs(full_dir, exist_ok=True)
    except OSError as e:
        raise OSError(f"Can't make the recording folder {full_dir}: {e.strerror or e}. Set "
                      f"RecordingsDir in local_settings.json or RecordingDirectory in the "
                      f"preset to a folder you can write to.") from e

    recfp = full_dir / (base_name + ".sig")

    merged = merge_presets(base_preset or {}, preset_json)
    for key in [*ignore_keys, SOURCE_KEY, "PlaybackFile", *OLD_KEYS]:
        merged.pop(key, None)

    # the saved preset plays the recording back. The playback path is relative to the saved
    # preset json (they live in the same directory, so this is just the file name);
    # parse_playback_path resolves it back to an absolute path when the preset is replayed
    saved_preset = {SOURCE_KEY: PLAYBACK, "PlaybackFile": str(recfp.relative_to(full_dir)), **merged}

    if demo:
        saved_preset["Demo"] = demo

    json_preset_copy = full_dir / (base_name + "_preset.json")
    with open(json_preset_copy, "w", encoding="utf-8") as f:
        json.dump(saved_preset, f, indent=4, ensure_ascii=False)

    return str(recfp), str(json_preset_copy)

def set_windows_app_id(app_id: str):
    """Without an app ID of its own, Windows shows the windows of a Python process in the taskbar
    with the icon of python.exe or a generic icon. With one, the taskbar uses the icon of the
    window. Call it before the process opens a window."""
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
        except (AttributeError, OSError):
            pass

# Set to "1" by the demo launcher (Demos/Launcher), which stops a demo by closing its stdin
STOP_ON_STDIN_EOF_ENV = "NOVELDA_STOP_ON_STDIN_EOF"

# Set to "1" by the demo launcher, whose output view shows a "\r" like a terminal does
REWRITE_LINE_ENV = "NOVELDA_REWRITE_LINE"


def can_rewrite_line() -> bool:
    """A print that starts with "\\r" replaces the current line, so a countdown can stay on one
    line: in a terminal and in the demo launcher, not when the output goes to a file."""
    return sys.stdout.isatty() or os.environ.get(REWRITE_LINE_ENV) == "1"


def stop_requested() -> bool:
    """The demo launcher started this process and has asked it to stop."""
    return os.environ.get(STOP_ON_STDIN_EOF_ENV) == "1" and stdin_closed()


def stdin_closed() -> bool:
    """
    Cancel function for Flow.run in a process whose parent stops it by closing its stdin
    pipe: the camera recording process, and demos started by the demo launcher. True when
    the parent has closed our stdin or has died. SignalFlow calls it once per frame and
    Flow.run holds the GIL, so this is a non-blocking check and not a reader thread.
    Only for a stdin that is a pipe: a console stdin counts as closed on Windows.
    """
    if os.name == "nt":
        try:
            _winapi.PeekNamedPipe(msvcrt.get_osfhandle(sys.stdin.fileno()))
        except OSError:
            return True
        return False

    readable, _, _ = select.select([sys.stdin], [], [], 0)
    # the parent never writes, so readable means end of file
    return bool(readable) and os.read(sys.stdin.fileno(), 1) == b""

def remove_unused_rec_dir(rec_fp: str) -> bool:
    """
    Remove the recording folder prep_rec_dir made for rec_fp when the run recorded no
    radar data. fileSink creates the .sig file with the first radar frame, so a missing
    or empty .sig file means no data. Only the files of this recording are removed (their
    names start with the date and time of the recording: the saved preset, the camera
    video), and the folder only when nothing else is in it.

    Returns:
        bool: True when the folder was removed.
    """
    rec_fp = Path(rec_fp)
    rec_dir = rec_fp.parent
    base_name = rec_fp.stem

    # only the folder prep_rec_dir made, its name ends with the date and time of the recording
    if not rec_dir.name.endswith(base_name) or not rec_dir.is_dir():
        return False

    if rec_fp.is_file() and rec_fp.stat().st_size > 0:
        return False

    # anything that is not part of this recording keeps the whole folder
    files = list(rec_dir.iterdir())
    if any(not (fp.is_file() and fp.name.startswith(base_name)) for fp in files):
        return False

    try:
        for fp in files:
            fp.unlink()
        rec_dir.rmdir()
    except OSError:
        # e.g. a file is still open
        return False

    print(f"No radar data was recorded, removed {rec_dir}")
    return True

def parse_playback_path(json_path: str, playback_path: str) -> str:
    """
    Resolve a preset's PlaybackFile to an absolute path.

    If playback_path is absolute it is returned as-is (normalized); if it is
    relative it is interpreted relative to the directory of the preset json that
    referenced it. This lets a saved recording preset store its PlaybackFile as
    just the file name and still be replayable from any working directory.

    Args:
        json_path (str): Path to the preset json that contains playback_path.
        playback_path (str): The PlaybackFile value, absolute or relative to the
            preset json's directory.

    Returns:
        str: Absolute path to the playback file.
    """
    playback = Path(playback_path)
    if playback.is_absolute():
        return str(playback.resolve())

    json_dir = Path(json_path).resolve().parent
    return str((json_dir / playback).resolve())

def get_radar_statechanges_from_buff(sfbuff):
    """Exctracts bin_length, range_offset, num_bins from a SignalFlow buffer if available."""
    bin_length = None
    range_offset = None
    num_bins = None

    for i in range(len(sfbuff)):
        frame = sfbuff[i]

        if hasattr(frame, "state_changes"):
            state_changes = frame.state_changes

            if "DetectionZone" in state_changes:
                detzone = state_changes["DetectionZone"]
                if "RangeOffset" in detzone and "BinLength" in detzone and "NumberOfBins" in detzone:
                    range_offset = np.array(detzone["RangeOffset"])[0]
                    bin_length = np.array(detzone["BinLength"])[0]
                    num_bins = np.array(detzone["NumberOfBins"])[0]
                    break

    return bin_length, range_offset, num_bins

def count_max_rx_channels(rx_mask_vec: np.ndarray):
    return int(max(bin(int(mask)).count("1") for mask in rx_mask_vec))

def power_to_db(power: np.ndarray, floor: float) -> np.ndarray:
    """10*log10(power + floor) in a new array, power is not changed. float32 power gives float32."""
    db = np.add(power, floor)
    np.log(db, out=db)
    db *= _DB_PER_LN
    return db

def rd_maps_shm_block_size(num_maps: int, num_doppler_values: int) -> int:
    """
    Size in bytes of a shared memory block for num_maps float32 range-Doppler maps of
    MAX_RD_RANGE_BINS x num_doppler_values, plus 50 kB for the rest of the pickled payload.
    """
    return max(num_maps, 1) * MAX_RD_RANGE_BINS * num_doppler_values * 4 + 50_000

def plot_buffer_limits(frame_bytes: int, max_frames: int, frames_per_s: float) -> tuple[int, int]:
    """
    Limits of a plotter buffer of data frames of frame_bytes each, as (keep, trim_at). When the
    buffer has more than trim_at frames, the plotter drops the oldest until keep frames are left.
    keep is max_frames, but keep + margin frames use at most PLOT_BUFFER_RAM_FRACTION of the RAM.
    The margin is 5 s of frames, at most a quarter of the frames that fit in that RAM.
    """
    ram_bytes = int(psutil.virtual_memory().total * PLOT_BUFFER_RAM_FRACTION)
    fit_frames = max(ram_bytes // max(frame_bytes, 1), 2)

    margin = max(1, min(int(frames_per_s * 5), fit_frames // 4))
    keep = min(max_frames, fit_frames - margin)
    return keep, keep + margin
