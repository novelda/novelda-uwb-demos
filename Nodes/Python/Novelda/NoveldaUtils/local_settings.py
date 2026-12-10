# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
Settings for this PC, read from local_settings.json in the repo root: where the SignalFlow
SDK, the BA22 firmware and the recordings are, and which IC version the X7 radar module has.
With these the presets don't need machine-specific paths.

Example local_settings.json:

    {
        "SDKDir": "C:/Novelda/X7_SDK_x64-win",
        "FirmwareDir": "C:/Novelda/X7_SDK_x64-win/firmware",
        "ICVersion": "IC004",
        "RecordingsDir": "C:/Novelda/Recordings"
    }

SDKDir is a SignalFlow SDK or install folder, with PySignalFlow in its "bin" folder on
Windows and in its "lib" folder on Linux and macOS. FirmwareDir is optional and defaults to
the "firmware" folder of SDKDir. ICVersion is only needed when FirmwareDir has firmware for
more than one IC version. RecordingsDir is where live runs record when the preset has no
RecordingDirectory. It defaults to the "DemoRecordings" folder next to the repo folder, so
recordings stay out of the repo. Relative paths are relative to the folder of
local_settings.json.

The file is optional. Without it, PySignalFlow must be importable from the user's own
environment and live presets need BA22FirmwarePath, as before. The demo launcher
(Demos/Launcher) edits the file.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

# this file is <repo>/Nodes/Python/Novelda/NoveldaUtils/local_settings.py
NOVELDA_PY_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = Path(__file__).resolve().parents[4]
SETTINGS_FILE = REPO_DIR / "local_settings.json"
# where live runs record without RecordingsDir: next to the repo, not in it
DEFAULT_RECORDINGS_DIR = REPO_DIR.parent / "DemoRecordings"


def load_local_settings() -> dict:
    """The contents of local_settings.json, or {} when there is no such file."""
    if not SETTINGS_FILE.is_file():
        return {}
    # utf-8-sig also reads a file that starts with a BOM
    with open(SETTINGS_FILE, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def save_local_settings(settings: dict):
    """Write settings to local_settings.json. Empty values are left out."""
    clean = {k: v for k, v in settings.items() if str(v).strip()}
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(clean, f, indent=4, ensure_ascii=False)
        f.write("\n")


def _settings_path(settings: dict, key: str) -> Path | None:
    """Absolute path of a path setting, None when the setting is missing or empty."""
    value = str(settings.get(key, "")).strip()
    if not value:
        return None
    return (SETTINGS_FILE.parent / Path(value).expanduser()).resolve()


def sdk_lib_dir(settings: dict | None = None) -> Path | None:
    """Folder with PySignalFlow in SDKDir ("bin" on Windows, "lib" on Linux and macOS),
    None without SDKDir. settings defaults to local_settings.json."""
    settings = load_local_settings() if settings is None else settings
    sdk_dir = _settings_path(settings, "SDKDir")
    if sdk_dir is None:
        return None
    return sdk_dir / ("bin" if sys.platform == "win32" else "lib")


def firmware_dir(settings: dict | None = None) -> Path | None:
    """FirmwareDir, or the "firmware" folder of SDKDir, None without both."""
    settings = load_local_settings() if settings is None else settings
    fw_dir = _settings_path(settings, "FirmwareDir")
    if fw_dir is None:
        sdk_dir = _settings_path(settings, "SDKDir")
        fw_dir = sdk_dir / "firmware" if sdk_dir is not None else None
    return fw_dir


def recordings_dir(settings: dict | None = None) -> Path:
    """RecordingsDir, or DEFAULT_RECORDINGS_DIR when it is not set."""
    settings = load_local_settings() if settings is None else settings
    return _settings_path(settings, "RecordingsDir") or DEFAULT_RECORDINGS_DIR


def _path_key(path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _prepend_paths(path_list: str, folders: list[Path]) -> str:
    """Put folders at the front of a PATH-style list and remove other copies of them."""
    keys = {_path_key(f) for f in folders}
    rest = [p for p in path_list.split(os.pathsep) if p and _path_key(p) not in keys]
    return os.pathsep.join([str(f) for f in folders] + rest)


def _python_folders(settings: dict | None) -> list[Path]:
    folders = [NOVELDA_PY_DIR]
    lib_dir = sdk_lib_dir(settings)
    if lib_dir is not None:
        if not lib_dir.is_dir():
            raise FileNotFoundError(
                f"SDKDir in {SETTINGS_FILE} has no '{lib_dir.name}' folder: {lib_dir.parent}")
        folders.insert(0, lib_dir)
    return folders


def sdk_environment(settings: dict | None = None, env: dict | None = None) -> dict:
    """
    Copy of env (default os.environ) for a process that imports PySignalFlow: PySignalFlow from
    SDKDir and the Python nodes in Nodes/Python/Novelda on PYTHONPATH, and on Windows the SDK on
    PATH. settings defaults to local_settings.json.
    """
    env = dict(os.environ if env is None else env)
    folders = _python_folders(settings)
    env["PYTHONPATH"] = _prepend_paths(env.get("PYTHONPATH", ""), folders)

    lib_dir = sdk_lib_dir(settings)
    if lib_dir is not None and sys.platform == "win32":
        # Windows finds the DLLs of the plugin nodes and of LibFT4222, which SignalFlow loads
        # after the import, through PATH and not through the folder of PySignalFlow.pyd.
        # Linux and macOS find them through the RUNPATH of the SDK libraries.
        env["PATH"] = _prepend_paths(env.get("PATH", ""), [lib_dir])
    return env


def setup_sdk_environment():
    """
    Make PySignalFlow (from SDKDir) and the Python nodes in Nodes/Python/Novelda importable
    in this process and in the processes it starts, which inherit PATH and PYTHONPATH but not
    sys.path. Call it before PySignalFlow is imported.
    """
    env = sdk_environment()
    for var in ("PYTHONPATH", "PATH"):
        if env.get(var) != os.environ.get(var):
            os.environ[var] = env[var]

    # after the folder of the script (sys.path[0]), where Python puts PYTHONPATH as well
    for folder in reversed(_python_folders(None)):
        if str(folder) in sys.path:
            sys.path.remove(str(folder))
        sys.path.insert(1, str(folder))


def find_ba22_firmware(app: str, settings: dict | None = None) -> str:
    """
    Path of the BA22 firmware of the application app in the firmware folder, for ICVersion. app
    is the part of the file name after the IC version, e.g. "RadarDirect" or "ULPP". When
    there are several versions of the firmware, the highest version is used. settings defaults
    to local_settings.json.
    """
    settings = load_local_settings() if settings is None else settings

    fw_dir = firmware_dir(settings)
    if fw_dir is None:
        raise FileNotFoundError(
            f"The preset has no BA22FirmwarePath, and there is no FirmwareDir or SDKDir in "
            f"{SETTINGS_FILE} to find the firmware in")
    if not fw_dir.is_dir():
        raise FileNotFoundError(f"Firmware folder not found: {fw_dir}")

    # e.g. X7_Application_BA22_IC004_RadarDirect_config_6.11.857.app
    name_re = re.compile(
        rf"X7_Application_BA22_(IC\d+)_{re.escape(app)}_config_(\d+(?:\.\d+)*)\.app")

    found = []  # (IC version, firmware version, path)
    for fp in fw_dir.iterdir():
        m = name_re.fullmatch(fp.name)
        if m:
            found.append((m[1], tuple(int(v) for v in m[2].split(".")), fp))

    ic = str(settings.get("ICVersion", "")).strip().upper()
    if ic:
        found = [f for f in found if f[0] == ic]
    else:
        ics = sorted({f[0] for f in found})
        if len(ics) > 1:
            raise ValueError(
                f"{fw_dir} has {app} firmware for {', '.join(ics)}. Set ICVersion in "
                f"{SETTINGS_FILE} to the IC version of your radar module.")

    if not found:
        raise FileNotFoundError(
            f"No firmware X7_Application_BA22_{ic or '<IC version>'}_{app}_config_<version>.app "
            f"in {fw_dir}")

    return str(max(found, key=lambda f: f[1])[2])
