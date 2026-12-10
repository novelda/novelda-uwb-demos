# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
The presets of the ULPP on host demo (Demos/ULPP/ULPPOnHost). Besides its own presets, the demo runs
the presets of the ULPP demo (Demos/ULPP/ULPP): a live run records the raw radar data and runs ULPP
on the PC with the ULPP sections of the preset. Stdlib only, so the demo launcher shows and copies
the presets with the same rules as the demo runs them.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from NoveldaUtils.preset_source import LIVE, PresetError, with_source

ULPP_DEMO_DIR = Path(__file__).resolve().parents[4] / "Demos" / "ULPP" / "ULPP"

# the start of the recording folder names of ULPP on host, those of the ULPP demo start with "ULPP_"
RECORDING_PREFIX = "ULPP_host_"
_ULPP_PREFIX = "ULPP_"

DURATION_KEY = "RecordingDuration(s)"


def is_ulpp_preset(path) -> bool:
    """The preset file is in the folder of the ULPP demo, also in its UserPresets."""
    return ULPP_DEMO_DIR.resolve() in Path(path).resolve().parents


def ulpp_onhost_preset(path, stp: dict) -> dict:
    """stp, the preset at path, as ULPP on host runs it. A preset of the ULPP demo is made for the
    ULPP firmware on the chip, so ULPP on host runs it live with the RadarDirect firmware of the
    firmware folder, always records, and its RecordingPrefix gets RECORDING_PREFIX instead of
    "ULPP_". The ULPP sections stay as they are. Any other preset is returned as it is."""
    if not is_ulpp_preset(path):
        return stp
    preset = with_source(stp, LIVE)
    preset["BA22FirmwarePath"] = ""
    preset["DoRecording"] = True
    prefix = str(stp.get("RecordingPrefix", "")).strip()
    if not prefix.startswith(RECORDING_PREFIX):
        preset["RecordingPrefix"] = RECORDING_PREFIX + prefix.removeprefix(_ULPP_PREFIX)
    return preset


def recording_seconds(stp: dict) -> float | None:
    """The length of a recording in seconds, from RecordingDuration(s) of the preset. None when it
    is missing or empty: then the recording runs until the plotter window is closed or the demo is
    stopped. Raises PresetError for a value that isn't a number of seconds above 0."""
    value = stp.get(DURATION_KEY)
    text = "" if value is None else str(value).strip()
    if not text:
        return None
    try:
        seconds = float(text)
    except ValueError:
        seconds = math.nan
    if not (math.isfinite(seconds) and seconds > 0):
        raise PresetError(f'"{DURATION_KEY}" is {json.dumps(value)}. Give the length of the recording in seconds, for '
                          f'example "30", or leave it out to record until you close the plotter window or '
                          f'stop the demo.')
    return seconds
