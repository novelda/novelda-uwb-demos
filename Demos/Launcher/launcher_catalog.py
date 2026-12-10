# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
The demos the launcher shows, and what it reads from their folders: presets, recordings,
and a short summary of what a preset will do. Also the checks of the
Python environment, the SDK and the firmware.

The example presets of a demo are in its Presets folder, and the launcher doesn't change them.
The presets of the user are in its UserPresets folder, which git ignores. Subfolders of both
group presets, and the presets list shows them as folders. The "Source" of a preset is read and
changed with NoveldaUtils/preset_source.py, like the demos read it. The keys that the Source box
and the recording check boxes add come from NoveldaUtils/preset_templates.py.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from NoveldaUtils import local_settings, serial_boards
from NoveldaUtils.preset_source import (CHIP_INTERFACE_KEY, CHIP_INTERFACES, FT4222, HOST_INTERFACE_KEY,
                                        HOST_INTERFACES, LINUX_NATIVE, LIVE, OLD_KEYS, ON_LINUX, PLAYBACK,
                                        SERIAL_SECTION, SERIAL_SOURCES, SOURCE_KEY, SOURCES, ZEPHYR_UART, PresetError,
                                        chip_interface, find_source, host_interface, interface_problems,
                                        preset_source, serial_problems, with_source)
from NoveldaUtils.preset_templates import (RECORD_VIDEO, RECORDING, SOURCE_KEYS, ULPP_ONHOST_MAX_FPS,
                                         ULPP_ONHOST_MAX_MFRAMES, ULPP_ONHOST_MAX_PULSES)
from NoveldaUtils.ulpp_onhost_presets import recording_seconds, ulpp_onhost_preset

DEMOS_DIR = Path(__file__).resolve().parents[1]

NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

# The environment the launcher was started with, the demos and the PySignalFlow check start from
# it. Not from os.environ at that time: the X7 Configurator puts the SDK folder into os.environ
# when it opens, and that folder would stay in effect after the SDK folder is changed.
BASE_ENV = dict(os.environ)

VIDEO_SUFFIXES = (".mp4", ".avi", ".mkv", ".mov")

# the documentation of the X7 demos, which "Open documentation" opens in the web browser
DOCS_URL = "https://dev.novelda.com/X7"

EXAMPLES_FOLDER = "Presets"
USER_FOLDER = "UserPresets"
# a JSON file in a presets folder is a preset when it has one of these keys, see is_preset_file.
# Presets made before "Source" are listed too, so their source can be set.
PRESET_KEYS = (SOURCE_KEY, "PlaybackFile", *OLD_KEYS)
# the mode of a preset without a "Source", or with an unknown one
NO_SOURCE = "No source"
# the local_settings.json key that lets the Source box offer the dev board sources (SERIAL_SOURCES)
DEV_BOARDS_KEY = "DevBoardSources"

# the preset keys of the two recording switches of the launcher
RECORD_KEY = "DoRecording"
VIDEO_KEY = "RecordVideo"
# Where the keys that the check boxes add go: after the first of these keys that the preset has.
# The recording keys go after the keys of the source, RecordVideo after the recording keys.
RECORDING_AFTER = ("RecordingPrefix", "RecordingDirectory", RECORD_KEY, CHIP_INTERFACE_KEY, HOST_INTERFACE_KEY,
                   "BA22FirmwarePath", SERIAL_SECTION, SOURCE_KEY)
VIDEO_AFTER = ("RecordingDuration(s)", *RECORDING_AFTER)
# Where the Host interface and Chip interface boxes add their keys: HostInterface after the
# firmware, ChipInterface after HostInterface
INTERFACE_AFTER = {HOST_INTERFACE_KEY: ("BA22FirmwarePath", SOURCE_KEY),
                   CHIP_INTERFACE_KEY: (HOST_INTERFACE_KEY, "BA22FirmwarePath", SOURCE_KEY)}


@dataclass(frozen=True)
class Demo:
    key: str            # folder below Demos, also the "Demo" key of recording presets
    title: str
    family: str
    summary: str
    script: str         # run script in the demo folder, "<name>_dev.py" next to it is the dev variant
    firmware_app: str   # BA22 application of live runs, as DemoAdapter.ba22_firmware_app
    # every live run records, whatever DoRecording says, for RecordingDuration(s) of the preset or
    # until the plotter window is closed or the demo is stopped
    live_records: bool = False
    # the radar settings the X7 Configurator calculates for the presets: "RadarDirect" or "ULPP", "" for none
    radar_product: str = ""
    # playback presets use their radar settings, which are not the ones the recording was made with
    radar_in_playback: bool = False
    # the largest RadarSource values the demo uses, (key, value) pairs
    radar_limits: tuple = ()
    # the largest PulsesPerIteration x IterationsPerFrame of a radar section the demo uses, 0 for no limit
    radar_max_pulses: int = 0
    # the "Source" values the demo has flows for, as DemoAdapter.sources of its adapter
    sources: tuple = (LIVE, PLAYBACK)
    # the RecordingPrefix that "Save radar data" adds, the one of the example presets of the demo
    recording_prefix: str = RECORDING["RecordingPrefix"]
    # the demo (its key) whose example presets this demo lists instead of its own, "" for its own
    examples_from: str = ""
    # (preset file, preset) -> the preset that the run script of the demo runs, as its adapter's
    # prepare_preset makes it. None when the demo runs its presets as they are.
    run_preset: Callable[[Path, dict], dict] | None = None

    @property
    def folder(self) -> Path:
        return DEMOS_DIR / self.key

    @property
    def user_folder(self) -> Path:
        return self.folder / USER_FOLDER

    def script_path(self, dev: bool = False) -> Path:
        script = self.folder / self.script
        dev_script = script.with_name(f"{script.stem}_dev.py")
        return dev_script if dev and dev_script.is_file() else script

    def has_dev_script(self) -> bool:
        return self.script_path(True) != self.script_path(False)

    def has_generated_flows(self) -> bool:
        return any((self.folder / "Flows").glob("*.sfl"))

    @property
    def examples_folder(self) -> Path:
        return (DEMOS_DIR / self.examples_from if self.examples_from else self.folder) / EXAMPLES_FOLDER

    def example_tree(self) -> PresetFolder:
        return read_preset_folder(self.examples_folder)

    def user_tree(self) -> PresetFolder:
        return read_preset_folder(self.user_folder)

    def example_presets(self) -> list[Path]:
        return self.example_tree().all_presets()

    def user_presets(self) -> list[Path]:
        return self.user_tree().all_presets()

    def is_example(self, preset: Path) -> bool:
        return self.examples_folder.resolve() in preset.resolve().parents

    def as_run(self, preset: Path, data: dict) -> dict:
        """data, the preset at the path preset, as the run script of the demo runs it, see run_preset.
        data itself when the run doesn't change it."""
        return self.run_preset(preset, data) if self.run_preset is not None else data

    def preset_group(self, preset: Path) -> Path:
        """The subfolder of a preset below Presets or UserPresets, Path() for any other preset."""
        for base in (self.examples_folder, self.user_folder):
            try:
                return preset.resolve().parent.relative_to(base.resolve())
            except ValueError:
                pass
        return Path()


@dataclass
class PresetFolder:
    """The presets in a folder and the subfolders that have presets, sorted by name."""
    path: Path
    presets: list[Path]
    folders: list[PresetFolder]

    def all_presets(self) -> list[Path]:
        """The presets of this folder first, then the ones of the subfolders."""
        found = list(self.presets)
        for sub in self.folders:
            found += sub.all_presets()
        return found


def is_preset_file(path: Path) -> bool:
    """False for a JSON file with parameters to copy into a preset, for example a detection zone
    of Presets/DetectionZonePresets in ULPP: a JSON object without any of PRESET_KEYS. A file
    that can't be read counts as a preset, so the list shows the error."""
    data, _ = read_preset(path)
    return data is None or any(key in data for key in PRESET_KEYS)


def read_preset_folder(folder: Path) -> PresetFolder:
    presets, folders = [], []
    try:
        entries = sorted(folder.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        entries = []  # the folder doesn't exist (yet)
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            sub = read_preset_folder(entry)
            if sub.presets or sub.folders:
                folders.append(sub)
        elif entry.suffix.lower() == ".json" and is_preset_file(entry):
            presets.append(entry)
    return PresetFolder(folder, presets, folders)


DEMOS = [
    Demo("RadarDirect/X7BasebandRaw", "Baseband Raw", "RadarDirect",
         "Streams complex baseband frames from the X7 with the RadarDirect application and "
         "plots the amplitude of each raw radar channel, with optional static removal.",
         "runX7BasebandRawPlot.py", "RadarDirect", radar_product="RadarDirect",
         sources=SOURCES, recording_prefix="BB_raw_"),
    Demo("RadarDirect/X7RadarDirectBeamforming", "Beamforming", "RadarDirect",
         "Runs static removal and digital beamforming on the four raw channels of the "
         "alternating Tx, dual Rx mode, and plots one beam for each azimuth angle you choose.",
         "runX7RadarDirectBeamforming.py", "RadarDirect",
         radar_product="RadarDirect", recording_prefix="BB_beam_"),
    Demo("RadarDirect/X7RangeDopplerRaw", "Range-Doppler Raw", "RadarDirect",
         "Calculates and plots a Range-Doppler map for each active raw radar channel.",
         "runX7RangeDopplerRaw.py", "RadarDirect", radar_product="RadarDirect",
         recording_prefix="RD_raw_"),
    Demo("RadarDirect/X7RangeDopplerBeamforming", "Range-Doppler Beamforming", "RadarDirect",
         "Beamforms the four raw channels for a number of azimuth angles and calculates a "
         "Range-Doppler map for each beam.",
         "runX7RangeDopplerBeamforming.py", "RadarDirect",
         radar_product="RadarDirect", recording_prefix="RD_beam_"),
    Demo("ULPP/ULPP", "ULPP", "ULPP",
         "The ULPP presence detection runs on the X7 chip and only its output is sent to "
         "the PC. Runs live, over a serial port, or from a recording.",
         "runX7_ULPPPlot.py", "ULPP",
         radar_product="ULPP", sources=SOURCES,
         recording_prefix="ULPP_"),
    Demo("ULPP/ULPPOnHost", "ULPP on host", "ULPP",
         "Runs ULPP on the PC with the presets of the ULPP demo. It records raw radar data with the "
         "RadarDirect firmware and plays it back, so you can tune the parameters of the ULPP demo.",
         "runX7_ULPPOnHost_Plot.py", "RadarDirect", live_records=True,
         radar_product="ULPP", radar_in_playback=True,
         # ULPPOnHostAdapter.apply_params in ulpp_onhost_demo.py caps these, the recording has no more
         radar_limits=(("FPS", ULPP_ONHOST_MAX_FPS), ("MframesPerPulse", ULPP_ONHOST_MAX_MFRAMES)),
         radar_max_pulses=ULPP_ONHOST_MAX_PULSES,
         sources=SOURCES, recording_prefix="ULPP_host_",
         examples_from="ULPP/ULPP", run_preset=ulpp_onhost_preset),
]

FAMILIES = ["RadarDirect", "ULPP"]

# the BA22 applications the demos need, for the firmware check
FIRMWARE_APPS = sorted({d.firmware_app for d in DEMOS})


def demo_by_key(key: str) -> Demo | None:
    return next((d for d in DEMOS if d.key == key), None)


# path -> (modification time, size, result of read_preset). The lists read every preset and
# recording of a demo again and again, a file that has not changed is not parsed again.
_read_cache: dict[str, tuple] = {}


def read_preset(path: Path) -> tuple[dict | None, str | None]:
    """The preset as a dict, or None and the reason it can't be read. Don't change the dict,
    the next call gives the same one."""
    try:
        stat = os.stat(path)
    except OSError as e:
        return None, e.strerror or str(e)
    key = str(path)
    cached = _read_cache.get(key)
    if cached is not None and cached[:2] == (stat.st_mtime_ns, stat.st_size):
        return cached[2]
    result = _parse_preset(path)
    _read_cache[key] = (stat.st_mtime_ns, stat.st_size, result)
    return result


def _parse_preset(path: Path) -> tuple[dict | None, str | None]:
    try:
        # utf-8-sig also reads a file that starts with a BOM
        with open(path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
    except OSError as e:
        return None, e.strerror or str(e)
    except json.JSONDecodeError as e:
        return None, f"Line {e.lineno}, column {e.colno}: {e.msg}"
    except UnicodeDecodeError:
        return None, "The file is not UTF-8 text"
    if not isinstance(data, dict):
        return None, "The preset is not a JSON object"
    return data, None


def read_preset_file(path: Path) -> tuple[dict | None, str | None, str]:
    """read_preset and the mode of the preset, or "Missing" for a file that doesn't exist and
    "Invalid" for one that can't be read."""
    if not path.is_file():
        return None, None, "Missing"
    data, err = read_preset(path)
    return data, err, preset_mode(data) if data is not None else "Invalid"


def folder_preset(folder: Path) -> Path | None:
    """The preset of a recording folder: its *_preset.json, else the first .json file in it."""
    found = sorted(folder.glob("*_preset.json")) or sorted(folder.glob("*.json"))
    return found[0] if found else None


def demo_for_preset(path: Path, data: dict | None) -> Demo | None:
    """The demo of a preset: its "Demo" key, else the demo folder the preset is in."""
    demo = demo_by_key(str((data or {}).get("Demo", "")))
    if demo is not None:
        return demo
    resolved = path.resolve()
    return next((d for d in DEMOS if d.folder.resolve() in resolved.parents), None)


def preset_mode(data: dict) -> str:
    """The "Source" of the preset as spelled in SOURCES, NO_SOURCE without a known one."""
    return find_source(data.get(SOURCE_KEY, "")) or NO_SOURCE


def runs_live(mode: str | None) -> bool:
    """A preset of this mode streams live radar data, which it can record."""
    return mode == LIVE or mode in SERIAL_SOURCES


def dev_boards_enabled(settings: dict) -> bool:
    """The settings turn on the dev board sources (DEV_BOARDS_KEY) for the Source box."""
    return _is_true(settings.get(DEV_BOARDS_KEY, False))


def source_choices(demo: Demo, mode: str, settings: dict) -> list[str]:
    """The sources the Source box offers for a preset of this mode: the live sources of the demo,
    the dev board sources only when the settings turn them on or the preset has one."""
    dev_boards = dev_boards_enabled(settings)
    return [s for s in demo.sources
            if s in SOURCE_KEYS and (s not in SERIAL_SOURCES or dev_boards or s == mode)]


def host_interface_choices(current: str | None) -> list[str]:
    """The host interfaces the Host interface box offers for a live preset with the host interface
    current: LinuxNative only on Linux or when the preset already has it."""
    return [h for h in HOST_INTERFACES if h != LINUX_NATIVE or ON_LINUX or h == current]


def _is_true(value) -> bool:
    return value is True or str(value).strip().lower() == "true"


def saves_radar_data(data: dict) -> bool:
    """"DoRecording" of the preset is on."""
    return _is_true(data.get(RECORD_KEY, False))


def saves_camera_video(data: dict) -> bool:
    """The "RecordVideo" section of the preset is enabled."""
    video = data.get(VIDEO_KEY)
    return isinstance(video, dict) and _is_true(video.get("Enabled", False))


def with_flag(data: dict, key: str, on: bool, demo: Demo) -> dict:
    """A copy of preset data with a check box of the launcher switched on or off. On adds the keys
    that the check box needs and the preset doesn't have (RECORDING with the prefix of demo, or
    RECORD_VIDEO). Off only switches it off, so the other values of the preset stay."""
    new = dict(data)
    if key == RECORD_KEY:
        if on:
            for name, value in dict(RECORDING, RecordingPrefix=demo.recording_prefix).items():
                new.setdefault(name, value)
        if on or RECORD_KEY in new:
            new[RECORD_KEY] = on
    elif key == VIDEO_KEY:
        video = dict(data[VIDEO_KEY]) if isinstance(data.get(VIDEO_KEY), dict) else {}
        if on:
            for name, value in RECORD_VIDEO.items():
                video.setdefault(name, value)
        if on or video:
            new[VIDEO_KEY] = dict(video, Enabled="true" if on else "false")
    else:
        raise ValueError(f"{key} is not a check box of the launcher")
    return new


def set_preset_flag(path: Path, key: str, on: bool, demo: Demo):
    """Switch "DoRecording" (RECORD_KEY) or the "Enabled" of "RecordVideo" (VIDEO_KEY) on or off
    in a preset file, see with_flag. The text is changed in place when possible, so the file keeps its layout."""
    after, group = {RECORD_KEY: (RECORDING_AFTER, tuple(RECORDING)), VIDEO_KEY: (VIDEO_AFTER, ())}.get(key, ((), ()))
    _change_preset(path, lambda data: with_flag(data, key, on, demo), after=after, group=group, blank_line=True)


def set_preset_source(path: Path, source: str):
    """Make the preset file run from source (with_source): set "Source", add the keys of source
    and remove the keys of the other sources and the old IsLive and Serial. The text is changed
    in place when possible, so the file keeps its layout."""
    _change_preset(path, lambda data: with_source(data, source), first=(SOURCE_KEY,), after=(SOURCE_KEY,))


def set_preset_interface(path: Path, key: str, value: str):
    """Set HostInterface or ChipInterface (key) of a live preset file to value. The text is
    changed in place when possible, so the file keeps its layout."""
    _change_preset(path, lambda data: {**data, key: value}, after=INTERFACE_AFTER[key])


def _change_preset(path: Path, change, **place):
    """Write change(data) into the preset file at path, see _changed_text."""
    # read_text gives every line end as a line feed, write_text writes the line ends of the system
    text = path.read_text(encoding="utf-8-sig")
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("the preset is not a JSON object")
    new_data = change(data)
    if new_data != data:
        path.write_text(_changed_text(text, data, new_data, **place), encoding="utf-8")


def _changed_text(text: str, data: dict, new_data: dict, **place) -> str:
    """text, the JSON of data, changed to the JSON of new_data: in place when possible
    (_members_text with place), else written again with json.dumps."""
    new = _members_text(text, data, new_data, **place)
    if new is None or json.loads(new) != new_data:
        new = json.dumps(new_data, indent=4, ensure_ascii=False) + "\n"
    return new


def preset_text_as_run(demo: Demo, preset: Path, text: str) -> str:
    """text of the preset file preset, changed to the preset that the run script of demo runs
    (Demo.as_run), with the layout of the file where possible. Duplicate and the X7 Configurator save
    copies like this. text as it is when the run doesn't change it or it isn't a preset."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return text
    if not isinstance(data, dict):
        return text
    new_data = demo.as_run(preset, data)
    if new_data == data:
        return text
    return _changed_text(text, data, new_data, first=(SOURCE_KEY,), after=RECORDING_AFTER)


@dataclass
class _Member:
    """A member of the top-level object of a JSON text, which has its own lines."""
    key: str
    gap: str    # the blank lines before it
    body: str   # from the start of its line to the end of its value, without the comma
    sep: str    # between the key and the value, e.g. " : "


_SPACE = re.compile(r"\s*")


def _top_members(text: str) -> tuple[str, list[_Member], str] | None:
    """(text before the first member, the members, text after the last member) of a JSON object
    whose members each start a line and end it, with their comma. None for any other text."""
    decoder = json.JSONDecoder()
    i = _SPACE.match(text).end()
    if not text.startswith("{", i):
        return None
    i = _SPACE.match(text, i + 1).end()
    members: list[_Member] = []
    prefix, line_end = "", None
    while not text.startswith("}", i):
        try:
            key, key_end = decoder.raw_decode(text, i)
            colon = _SPACE.match(text, key_end).end()
            if not isinstance(key, str) or not text.startswith(":", colon):
                return None
            start = _SPACE.match(text, colon + 1).end()
            _, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            return None
        line_start = text.rfind("\n", 0, i) + 1
        eol = text.find("\n", end)
        eol = len(text) if eol < 0 else eol
        if text[line_start:i].strip() or text[end:eol].strip() not in ("", ","):
            return None
        if line_end is None:
            prefix, gap = text[:line_start], ""
        else:
            gap = text[line_end:line_start]
            if gap.strip():
                return None  # e.g. a comma on a line of its own
        members.append(_Member(key, gap, text[line_start:end], text[key_end:start]))
        line_end = min(eol + 1, len(text))
        i = _SPACE.match(text, end).end()
        if text.startswith(",", i):
            i = _SPACE.match(text, i + 1).end()
    if not members:
        return None
    return prefix, members, text[line_end:]


def _render(key: str, value, indent: str, sep: str) -> str:
    """The member "key" : value at indent, the keys of a section one indent deeper."""
    if isinstance(value, dict):
        value_text = json.dumps(value, indent=indent or "    ", separators=(",", sep), ensure_ascii=False)
        value_text = value_text.replace("\n", "\n" + indent)
    else:
        value_text = json.dumps(value, ensure_ascii=False)
    return f"{indent}{json.dumps(key)}{sep}{value_text}"


def _edit_member(m: _Member, old, new) -> str:
    """The text of member m with its value changed from old to new. A section that keeps its
    keys keeps its text: only the changed values change, and added keys go to its end."""
    indent = re.match(r"[ \t]*", m.body).group()
    if not (isinstance(old, dict) and isinstance(new, dict) and old and all(k in new for k in old)):
        return _render(m.key, new, indent, m.sep)
    body = m.body
    for key in old:
        if old[key] == new[key]:
            continue
        if isinstance(old[key], (dict, list)) or isinstance(new[key], (dict, list)):
            return _render(m.key, new, indent, m.sep)
        old_value = re.escape(json.dumps(old[key], ensure_ascii=False))
        new_value = json.dumps(new[key], ensure_ascii=False)
        body, n = re.subn(rf'("{re.escape(key)}"\s*:\s*){old_value}', lambda found: found.group(1) + new_value, body)
        if n != 1:
            return _render(m.key, new, indent, m.sep)
    added = [k for k in new if k not in old]
    if added:
        # with the indentation and the separator of the first key of the section
        first = re.search(r'\{[ \t]*\n([ \t]*)"[^"\n]*"([ \t]*:[ \t]*)', body)
        if first is None:
            return _render(m.key, new, indent, m.sep)
        end = len(body[:body.rindex("}")].rstrip())
        lines = "".join(f",\n{first.group(1)}{json.dumps(k)}{first.group(2)}{json.dumps(new[k], ensure_ascii=False)}"
                        for k in added)
        body = body[:end] + lines + body[end:]
    return body


def _members_text(text: str, data: dict, new_data: dict, first: tuple[str, ...] = (),
                  after: tuple[str, ...] = (), group: tuple[str, ...] = (), blank_line: bool = False) -> str | None:
    """text, the JSON of data, changed to the JSON of new_data. The members that stay keep their
    lines. The new keys of first go to the top, the other new keys go together after the first
    key of after that the preset has. With blank_line they get a blank line before them, when that
    key is not in group and the file has blank lines between its members. None when that is not
    simple."""
    parsed = _top_members(text)
    if parsed is None:
        return None
    prefix, members, suffix = parsed
    if len({m.key for m in members}) != len(members):
        return None
    indent = re.match(r"[ \t]*", members[0].body).group()
    sep = members[0].sep

    kept = []      # [gap, key, text] of the members that stay
    removed_gap = ""
    for m in members:
        if m.key not in new_data:
            # the blank lines of a removed member go to the next one, unless it has its own
            removed_gap = removed_gap or m.gap
            continue
        same = data[m.key] == new_data[m.key]
        kept.append([m.gap or removed_gap, m.key, m.body if same else _edit_member(m, data[m.key], new_data[m.key])])
        removed_gap = ""

    added = [key for key in new_data if key not in data]
    top = [key for key in first if key in added]
    for n, key in enumerate(top):
        kept.insert(n, ["", key, _render(key, new_data[key], indent, sep)])
    rest = [key for key in added if key not in top]
    if rest:
        keys = [key for _, key, _ in kept]
        anchor = next((key for key in after if key in keys), None)
        at = len(top) if anchor is None else keys.index(anchor) + 1
        gap = "\n" if blank_line and anchor not in group and any(g for g, _, _ in kept) else ""
        for n, key in enumerate(rest):
            kept.insert(at + n, [gap if n == 0 else "", key, _render(key, new_data[key], indent, sep)])
    if not kept:
        return None
    kept[0][0] = ""

    lines = [f"{gap}{text_}{',' if n < len(kept) - 1 else ''}\n" for n, (gap, _, text_) in enumerate(kept)]
    return prefix + "".join(lines) + suffix


def preset_path_value(preset: Path, value: str) -> Path:
    """A path from a preset. Relative paths are relative to the preset folder, as in
    NoveldaUtils/misc.parse_playback_path."""
    path = Path(value)
    return path.resolve() if path.is_absolute() else (preset.parent / path).resolve()


@dataclass
class Row:
    label: str
    text: str
    state: str  # "ok", "warn", "error" or "info"


def preset_rows(demo: Demo, preset: Path, data: dict, settings: dict) -> list[Row]:
    """What a run of the preset will do, and the problems that will stop it."""
    rows = []
    run_data = demo.as_run(preset, data)
    if run_data is not data:
        prefix = str(run_data.get("RecordingPrefix", "")).strip()
        rows.append(Row("Preset", f"From the {demo_by_key(demo.examples_from).title} demo. {demo.title} runs it "
                                  f"live with the {demo.firmware_app} firmware and records into a folder "
                                  f"that starts with {prefix}.", "info"))
        data = run_data
    try:
        mode = preset_source(data, demo.sources)
    except PresetError as e:
        return rows + [Row("Source", str(e), "error")]

    if mode == LIVE:
        # an unknown interface is None, interface_problems says why
        host, chip = host_interface(data, BASE_ENV), chip_interface(data)
        if host == FT4222:
            text = "Live, X7 radar module on the FT4222 USB adapter" + (f", over {chip}" if chip else "")
        elif host == LINUX_NATIVE:
            text = f"Live, X7 radar module on the {chip or 'SPI or I2C'} device and GPIO pins of this computer"
        else:
            text = "Live, X7 radar module"
        rows.append(Row("Source", text, "info"))
        rows += [Row("Interface", problem, "error") for problem in interface_problems(data, BASE_ENV)]
        fw = str(data.get("BA22FirmwarePath", "")).strip()
        if fw:
            fp = preset_path_value(preset, fw)
            rows.append(Row("Firmware", f"{fp.name}  (set in the preset)", "ok") if fp.is_file()
                        else Row("Firmware", f"Not found: {fp}", "error"))
        else:
            try:
                fp = Path(local_settings.find_ba22_firmware(demo.firmware_app, settings))
                rows.append(Row("Firmware", f"{fp.name}  (from the firmware folder)", "ok"))
            except (OSError, ValueError) as e:
                rows.append(Row("Firmware", str(e), "error"))
        if host == FT4222:
            rows += [Row("USB", problem, "error") for problem in x7_connection_problems(settings)]
    elif mode in SERIAL_SOURCES:
        link = "the debug probe" if mode == ZEPHYR_UART else "the USB connector of its MCU"
        rows.append(Row("Source", f"Live, from a board that already has the firmware, over {link}", "info"))
        rows += [Row("Serial", problem, "error") for problem in serial_problems(data)]
        rows.append(serial_port_row(data, mode))

    if mode != PLAYBACK:
        records = demo.live_records or saves_radar_data(data)
        if records:
            where = str(data.get("RecordingDirectory", "")).strip() or local_settings.recordings_dir(settings)
            length = ""
            if demo.live_records:
                try:
                    seconds = recording_seconds(data)
                    length = (" until you close the plotter window or press Stop" if seconds is None
                              else f" for {seconds:g} seconds")
                except PresetError as e:
                    rows.append(Row("Recording", str(e), "error"))
            rows.append(Row("Recording", f"On{length}, saved in {where}", "info"))
        else:
            rows.append(Row("Recording", "Off", "info"))
        if saves_camera_video(data):
            rows.append(Row("Camera", "Records the camera next to the radar data", "info") if records
                        else Row("Camera", "On, but the camera only records when the radar data is "
                                           "saved", "warn"))
    else:
        pf = str(data.get("PlaybackFile", "")).strip()
        if not pf:
            rows.append(Row("Source", "Playback, but the preset has no PlaybackFile", "error"))
        else:
            fp = preset_path_value(preset, pf)
            if fp.is_file():
                rows.append(Row("Source", f"Playback of {fp.name}", "ok"))
                rows += recording_time_rows(fp)
            else:
                rows.append(Row("Source", f"Playback file not found: {fp}", "error"))
    return rows


def serial_port_row(data: dict, mode: str) -> Row:
    """The serial port a serial run opens: the "Port" of the preset, else the one chosen in the
    serial port window when the run starts, as DemoAdapter.set_serial_params decides."""
    ports = serial_boards.serial_ports()
    port = serial_boards.preset_port(data)
    if not port:
        saved = serial_boards.saved_choice(mode)
        chosen = serial_boards.preselected_port(mode, ports, saved)
        text = "Chosen in a window when the run starts"
        if chosen is None:
            return Row("Serial port", f"{text}, with the baud rate" if mode == ZEPHYR_UART else text, "info")
        why = ("used in the last run" if chosen == serial_boards.last_port(ports, saved)
               else "the USB ID of the serial firmware")
        baud = f" at {saved.baud_rate} baud" if mode == ZEPHYR_UART and saved.baud_rate else ""
        return Row("Serial port", f"{text}, {chosen}{baud} is preselected ({why})", "ok")
    if any(serial_boards.same_port(p.name, port) for p in ports):
        return Row("Serial port", f"{port}  (set in the preset)", "ok")
    return Row("Serial port", f"{port} is set in the preset, but it is not connected. The demo "
                              f"waits until it is.", "warn")


def flow_problems(demo: Demo, dev: bool) -> list[Row]:
    """Without developer flows, a run loads the generated flows (Flows/*.sfl) of the demo. They
    are always there in the demos repo, but not in every development copy."""
    if dev or demo.has_generated_flows():
        return []
    if demo.has_dev_script():
        return [Row("Flows", "The demo folder has no generated flows (Flows/*.sfl). "
                             "Turn on developer flows to build them from MainFlows.", "error")]
    return [Row("Flows", "The demo folder has no flow files (Flows/*.sfl). "
                         "Get the demos repo again to restore them.", "error")]


def recording_time(name: str) -> datetime | None:
    """The start of a recording from the name of one of its files, <YYYYMMDDTHHMMSS>.sig or
    <YYYYMMDDTHHMMSS>_preset.json, None for a file with another name."""
    try:
        return datetime.strptime(Path(name).stem.removesuffix("_preset")[-15:], "%Y%m%dT%H%M%S")
    except ValueError:
        return None


def recording_time_rows(sig: Path) -> list[Row]:
    """Date and time of a recording, from its file name."""
    start = recording_time(sig.name)
    if start is None:
        return []
    return [Row("Date", f"{start:%Y-%m-%d}", "info"), Row("Time", f"{start:%H:%M:%S}", "info")]


@dataclass
class Recording:
    preset: Path     # the saved <name>_preset.json
    time: datetime
    sig_bytes: int
    has_video: bool

    @property
    def name(self) -> str:
        return self.preset.parent.name


def recording_folders(demo: Demo, settings: dict) -> list[Path]:
    """Folders that recordings of the demo are saved in: the recordings folder and the
    RecordingDirectory of its presets."""
    folders = [local_settings.recordings_dir(settings)]
    for preset in demo.example_presets() + demo.user_presets():
        data, _ = read_preset(preset)
        value = str((data or {}).get("RecordingDirectory", "")).strip()
        if value and Path(value).is_absolute():
            folders.append(Path(value))

    unique = {}
    for f in folders:
        unique.setdefault(os.path.normcase(str(f.resolve())), f)
    return [f for f in unique.values() if f.is_dir()]


def find_recordings(demo: Demo, settings: dict) -> list[Recording]:
    """Recordings whose saved preset says it was made by this demo, newest first."""
    found = []
    for folder in recording_folders(demo, settings):
        for preset in folder.glob("*/*_preset.json"):
            if preset.parent.name in (EXAMPLES_FOLDER, USER_FOLDER):
                continue
            data, _ = read_preset(preset)
            if data is None or data.get("Demo") != demo.key:
                continue
            files = list(preset.parent.iterdir())
            found.append(Recording(
                preset=preset,
                # from the name: the launcher writes the saved preset again when it is changed
                time=recording_time(preset.name) or datetime.fromtimestamp(preset.stat().st_mtime),
                sig_bytes=sum(f.stat().st_size for f in files if f.suffix == ".sig"),
                has_video=any(f.suffix.lower() in VIDEO_SUFFIXES for f in files)))
    return sorted(found, key=lambda r: r.time, reverse=True)


def rebase_preset_paths(data: dict, src_dir: Path, dst_dir: Path, relative: bool = False) -> dict:
    """Copy of a preset for another folder: relative paths in it are changed, so they still
    point to the same files. They stay relative with relative=True, else they become absolute."""
    if src_dir.resolve() == dst_dir.resolve():
        return data

    def rebase(value):
        text = str(value).strip().strip("\"")
        if not text or Path(text).is_absolute():
            return value
        target = (src_dir / text).resolve()
        if relative:
            try:
                return Path(os.path.relpath(target, dst_dir.resolve())).as_posix()
            except ValueError:
                pass  # on another drive
        return target.as_posix()

    data = json.loads(json.dumps(data))
    for key in ("PlaybackFile", "BA22FirmwarePath"):
        if key in data:
            data[key] = rebase(data[key])
    # video recordings, see DemoAdapter.resolve_video_paths
    for section in data.values():
        if isinstance(section, dict):
            for key in ("VideoFilePath", "VideoSyncPath"):
                if key in section:
                    new = rebase(section[key])
                    if new != section[key]:
                        section[key] = f"\"{new}\""
    return data


# ------------------------------------------------------------------ environment checks

def python_label() -> str:
    """Python version, and the name of the virtual environment if there is one."""
    version = f"Python {sys.version_info.major}.{sys.version_info.minor}"
    if sys.prefix != sys.base_prefix:
        return f"{version}  ({Path(sys.prefix).name})"
    return version


def python_version_ok() -> bool:
    return (3, 12) <= sys.version_info[:2] <= (3, 15)


def _marker_applies(marker: str) -> bool:
    """Whether an environment marker of a requirement, like python_version < '3.15', holds for
    this Python. Only python_version comparisons are evaluated, other markers count as true."""
    m = re.fullmatch(r"\s*python_version\s*(<=|>=|==|!=|<|>)\s*[\"'](\d+)\.(\d+)[\"']\s*", marker)
    if not m:
        return True
    have, wanted = sys.version_info[:2], (int(m[2]), int(m[3]))
    return {"<": have < wanted, "<=": have <= wanted, ">": have > wanted,
            ">=": have >= wanted, "==": have == wanted, "!=": have != wanted}[m[1]]


def _requirements() -> list[str]:
    """The packages the demos need: the dependencies in pyproject.toml of the repo, or
    Demos/requirements.txt without it."""
    pyproject = DEMOS_DIR.parent / "pyproject.toml"
    if pyproject.is_file():
        import tomllib
        with open(pyproject, "rb") as f:
            return tomllib.load(f).get("project", {}).get("dependencies", [])
    req_file = DEMOS_DIR / "requirements.txt"
    return req_file.read_text().splitlines() if req_file.is_file() else []


def requirement_problems() -> list[str]:
    """Packages the demos need that are not installed or have another version."""
    from importlib import metadata

    problems = []
    for line in _requirements():
        line, _, marker = line.split("#")[0].partition(";")
        line = line.strip()
        if not line or (marker.strip() and not _marker_applies(marker)):
            continue
        name, _, version = line.partition("==")
        name, version = name.strip(), version.strip()
        try:
            installed = metadata.version(name)
        except metadata.PackageNotFoundError:
            problems.append(f"{name} is not installed")
            continue
        if version and installed != version:
            problems.append(f"{name} {installed} is installed, the demos use {version}")
    return problems


def firmware_checks(settings: dict) -> list[tuple[str, str, str]]:
    """(application, state, text) for each BA22 application the demos need."""
    if local_settings.firmware_dir(settings) is None:
        return [(app, "warn", "No firmware folder set") for app in FIRMWARE_APPS]
    checks = []
    for app in FIRMWARE_APPS:
        try:
            checks.append((app, "ok", Path(local_settings.find_ba22_firmware(app, settings)).name))
        except (OSError, ValueError) as e:
            checks.append((app, "error", str(e)))
    return checks


def x7_connection_problems(settings: dict) -> list[str]:
    """Missing libraries that a live run needs to open the X7 over USB (FTDI FT4222 adapter).
    Only checked when the settings have an SDK folder."""
    lib_dir = local_settings.sdk_lib_dir(settings)
    if lib_dir is None or not lib_dir.is_dir():
        return []
    problems = []
    if os.name == "nt":
        if not (lib_dir / "LibFT4222-64.dll").is_file():
            problems.append(f"LibFT4222-64.dll is not in {lib_dir}, so a live run crashes when it "
                            f"opens the X7. Is the SDK folder a build folder? Use the install folder.")
        system32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
        if not any((d / "ftd2xx.dll").is_file() for d in (lib_dir, system32)):
            problems.append("ftd2xx.dll of the FTDI D2XX driver was not found, so a live run can't "
                            "open the X7. Windows usually installs the driver from Windows Update when "
                            "the X7 module is plugged in for the first time. If it doesn't, install the "
                            "FTDI D2XX driver.")
    elif not any(lib_dir.glob("libft4222*")):
        problems.append(f"libft4222 is not in {lib_dir}, so a live run can't open the X7.")
    return problems


# Windows exit codes of a process that crashed (NTSTATUS), with what they mean for a demo
WINDOWS_CRASHES = {
    0xC06D007E: "A DLL that SignalFlow loads while it runs was not found. In a live run this is "
                "usually LibFT4222-64.dll, which must be in the bin folder of the SDK.",
    0xC0000135: "A DLL that the demo needs at the start was not found.",
    0xC0000005: "Access violation, the demo read or wrote memory it doesn't own.",
    0xC0000374: "The heap of the demo was corrupted.",
    0xC0000409: "The demo stopped itself after a fatal error.",
    0xC000013A: "Stopped with Ctrl+C or by closing its console.",
}


def describe_exit(code) -> tuple[str, str | None]:
    """(short result, explanation or None) for the exit code of a demo."""
    if os.name == "nt" and isinstance(code, int) and (code & 0xFFFFFFFF) >= 0xC0000000:
        status = code & 0xFFFFFFFF
        return f"Crashed (0x{status:08X})", WINDOWS_CRASHES.get(status)
    return f"Exit code {code}", None


def demo_environment(settings: dict) -> dict:
    """The environment of a demo process: BASE_ENV with the SDK of settings, without the SDK
    when its folder has no PySignalFlow folder. The run then shows the import error."""
    try:
        return local_settings.sdk_environment(settings, BASE_ENV)
    except FileNotFoundError:
        return local_settings.sdk_environment({}, BASE_ENV)


_IMPORT_CHECK = "import PySignalFlow; print(PySignalFlow.__file__)"


def check_pysignalflow(settings: dict) -> tuple[bool, str]:
    """Import PySignalFlow in a new Python process with the environment a demo gets.
    Returns (ok, file of PySignalFlow or the error). Takes a second or two."""
    try:
        env = local_settings.sdk_environment(settings, BASE_ENV)
    except FileNotFoundError as e:
        return False, str(e)
    try:
        result = subprocess.run([sys.executable, "-c", _IMPORT_CHECK], env=env, capture_output=True,
                                text=True, timeout=60, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    if result.returncode == 0:
        return True, result.stdout.strip().splitlines()[-1]
    lines = result.stderr.strip().splitlines()
    return False, lines[-1] if lines else f"Python exited with code {result.returncode}"
