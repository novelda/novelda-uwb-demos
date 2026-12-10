# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
One adapter per demo family, shared by the plot and the callback runner.

A DemoAdapter subclass is the single place that knows how to turn a demo
preset (the setup json as a dict) into flow parameters, and which flow each
run variant uses:

  - variant "plot":     the flow with the GUI plotter node, run in-process by
                        GenericPresetRunner (NoveldaUtils/generic_preset_runner.py)
  - variant "callback": the flow with the tap/param node, run in a separate
                        process by ProcessCallbackRunner (NoveldaUtils/callback_runner.py)
                        which streams the tapped output to a user callback

Both runners construct the SAME adapter class, so parameter handling cannot
drift apart between the plotting demo and the callback demo of a family.
A demo without one of the variants simply leaves that flow table empty.
"""

from __future__ import annotations

import inspect
import json
import os
from pathlib import Path
from NoveldaUtils.local_settings import find_ba22_firmware, recordings_dir
from NoveldaUtils.misc import prep_rec_dir, parse_playback_path
from NoveldaUtils.param_maker import ParamMaker, par_string
from NoveldaUtils.preset_templates import RECORDING
from NoveldaUtils.preset_source import (CHIP_INTERFACE_KEY, HOST_INTERFACE_KEY, LIVE, PLAYBACK, SERIAL_SECTION,
                                        SERIAL_SOURCES, ZEPHYR_UART, PresetError, chip_interface, host_interface,
                                        interface_problems, preset_source, serial_problems)
from NoveldaUtils.serial_boards import choose_port, preset_baud_rate, preset_port

VARIANT_PLOT = "plot"
VARIANT_CALLBACK = "callback"

# Name of the string parameter that hands the demo's param node the shared
# memory region name in callback runs, so the node can attach a SharedMemUser
# and read the parameter dicts the user process publishes on the down-channel
# (see NoveldaUtils/sharedmem_handler.py). Placed in the section named by the
# adapter's backchannel_param_section.
BACKCHANNEL_PARAM_NAME = "ParamBackchannelShm"

# default per-frame payload size (bytes) and how many frames can be buffered
# before live mode starts dropping; adapters override get_sharedmem_info to
# size the shared-memory ring buffer for their own payloads. RangeDoppler /
# beamforming adapters compute their own (much larger) sizes; everything that
# falls back to this default streams small payloads, so 100 KB is plenty.
DEFAULT_SHM_BLOCK_SIZE = 100_000
DEFAULT_SHM_NUM_BLOCKS = 20

# Parameters that are strings in every node that has them. Their preset values are sent in
# double quotes (par_string), so "Port" : "COM5" works as well as "Port" : "\"COM5\"".
STRING_PARAMS = frozenset({"Port", "Framing", "EmbeddedFlow", "DefaultMiddlePlot", "RunMode",
                           "Path", "VideoFilePath", "VideoSyncPath"})


def find_demo_presets_file(demo_dir: Path) -> Path:
    """Walk up from the demo folder to the dir that holds DemoPresets.json."""
    for folder in [demo_dir, *demo_dir.parents]:
        candidate = folder / "DemoPresets.json"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"No DemoPresets.json found above {demo_dir}")


def load_preset(setup_json) -> tuple[dict, str]:
    """Load a setup json; returns (dict, absolute path). Raises PresetError for a file that
    can't be read or is not a JSON object."""
    stp_fp = str(Path(setup_json).resolve())
    try:
        # UTF-8 like the demo launcher writes it, utf-8-sig also reads a file that starts with a BOM
        with open(stp_fp, "r", encoding="utf-8-sig") as f:
            stp = json.load(f)
    except OSError as e:
        raise PresetError(f"Can't read {stp_fp}: {e.strerror or e}") from e
    except json.JSONDecodeError as e:
        raise PresetError(f"{stp_fp} is not valid JSON, line {e.lineno}, column {e.colno}: {e.msg}") from e
    if not isinstance(stp, dict):
        raise PresetError(f"{stp_fp} is not a preset, a preset is a JSON object")
    return stp, stp_fp


class DemoAdapter:

    demo_name = "demo"

    # preset sections that should not be forwarded to the flow as parameters
    # (and are stripped from any saved recording preset); subclasses override
    skip_sections: list[str] = ["BA22FirmwarePath",
                                HOST_INTERFACE_KEY,
                                CHIP_INTERFACE_KEY,
                                "X4FirmwarePath",
                                "DoRecording",
                                "RecordingDirectory",
                                "RecordingPrefix",
                                # written by Demos/PyX7ConfigGUI, only read by that tool
                                "UserConfig",
                                # camera recording, see NoveldaUtils/VidRecorder/video_recorder.py
                                "RecordVideo"]

    # preset sections that are forwarded to the flow but left out of a saved recording
    # preset, because playing the recording back does not use them
    rec_skip_sections: list[str] = ["serialBoardComs", "ConnectionParameters"]

    # the "Source" values of NoveldaUtils/preset_source.py this demo has flows for. The demo
    # launcher has the same list for each demo (Demo.sources in Demos/Launcher/launcher_catalog.py).
    sources: tuple[str, ...] = (LIVE, PLAYBACK)

    # the sources the callback variant has flows for, no callback demo has a serial flow
    callback_sources: tuple[str, ...] = (LIVE, PLAYBACK)

    # parameters whose preset values are strings, see STRING_PARAMS
    string_params: frozenset[str] = STRING_PARAMS

    # flow names (without the .sfl extension) per run variant, keyed by
    # flow_key(). The base keys are "live" / "playback" / "serial"; demos with
    # more axes (dc-removal, run modes, ...) extend the keys and override
    # flow_key(). An empty table means the demo has no such variant.
    plot_flows: dict[str, str] = {}
    callback_flows: dict[str, str] = {}

    # BA22 application in the firmware file name, e.g. "ULPP" in
    # X7_Application_BA22_IC004_ULPP_config_6.11.857.app. A live preset without
    # BA22FirmwarePath gets this firmware from FirmwareDir in local_settings.json.
    ba22_firmware_app: str = "RadarDirect"

    # absolute path of the preset json this adapter was built from; set by the
    # runner before apply_params so relative PlaybackFile paths can be resolved
    stp_path = None

    # some flows need a cancel func, defaults to py::cpp_function( []{ return false; } )
    cancel_func = None

    # section that receives the BACKCHANNEL_PARAM_NAME parameter in callback
    # runs, letting the user process publish parameter updates into the running
    # flow over the shared region's down-channel. None = demo has no such node.
    backchannel_param_section: str = None

    # modes whose preset sections give their parameters the mode as suffix. With
    # ("Mode0",) the preset section "RadarSource.Mode0": {"FPS": "4.0"} becomes
    # [RadarSource.Mode0] FPS_Mode0=4.0; in the flow. A name that already ends
    # with the suffix (older presets) is used as it is.
    suffixed_section_modes: tuple[str, ...] = ()

    # section the plotter node reads VideoFilePath / VideoSyncPath from. A recording
    # with "RecordVideo" saves the video paths there in its preset, and playback
    # resolves them against the preset folder. None = no video in this demo's plotter.
    video_param_section: str = None

    # radar recording file and its saved preset, set by parse_common_params when a
    # live run records (DoRecording); the video recording is saved next to them
    rec_fp = None
    rec_preset_fp = None

    @classmethod
    def prepare_preset(cls, stp: dict, stp_path: str, variant: str = VARIANT_PLOT) -> dict:
        """The preset the demo runs, made from stp, the preset loaded from stp_path. The runners call
        it with their variant before they make the adapter. By default the demo runs the preset as it is."""
        return stp

    def __init__(self, stp: dict, variant: str = VARIANT_PLOT):
        self.stp = stp
        self.variant = variant
        # raises PresetError when the preset has no "Source" of this demo
        self.source = preset_source(stp, self.callback_sources if variant == VARIANT_CALLBACK else self.sources)
        self.isserial = self.source in SERIAL_SOURCES
        # a serial board streams live data too, it already has its firmware
        self.islive = self.source != PLAYBACK

    # ------------------------------------------------------------ flow choice

    def flow_key(self) -> str:
        """Key into the flow tables; override to add demo-specific axes."""
        if self.isserial:
            return "serial"
        return "live" if self.islive else "playback"

    def flow_name(self) -> str:
        """Name of the preset/flow to run (without the .sfl extension)."""
        is_cb = self.variant == VARIANT_CALLBACK
        table = self.callback_flows if is_cb else self.plot_flows
        key = self.flow_key()
        name = table.get(key)
        if name is None:
            raise PresetError(f'{self.demo_name} has no {self.variant} flow for this preset '
                              f'("Source" : "{self.source}", flow key "{key}").')
        return name

    def has_plotter(self) -> bool:
        """The flow shows a plotter window. The camera image of a recording is shown in it."""
        return self.variant == VARIANT_PLOT

    # ------------------------------------------------------------- parameters

    def set_live_source_params(self, pm: ParamMaker):
        """
        Default is the X7 BA22 connection; override for other sensors.
        A preset without BA22FirmwarePath uses the firmware from local_settings.json. HostInterface
        and ChipInterface of the preset choose how the computer talks to the X7, without them the
        SignalFlow defaults apply.
        """
        problems = interface_problems(self.stp)
        if problems:
            raise PresetError(" ".join(problems))
        if HOST_INTERFACE_KEY in self.stp:
            pm["ConnectionParameters"]["HostInterfaceType"] = par_string(host_interface(self.stp))
        if CHIP_INTERFACE_KEY in self.stp:
            pm["ConnectionParameters"]["CommunicationInterface"] = par_string(chip_interface(self.stp))
        print(f"X7 connection: {host_interface(self.stp)}, {chip_interface(self.stp)}")

        ba22 = str(self.stp.get("BA22FirmwarePath", "")).strip()
        if ba22:
            ba22 = parse_playback_path(self.stp_path, ba22)
        else:
            try:
                ba22 = find_ba22_firmware(self.ba22_firmware_app)
            except (OSError, ValueError) as e:
                raise PresetError(str(e)) from e
            print(f"BA22 firmware: {ba22}")
        if not os.path.isfile(Path(ba22).resolve()):
            raise PresetError(f"BA22 firmware file not found: {ba22}")
        pm["ConnectionParameters"]["BA22FirmwarePath"] = f"\"{ba22}\""

    def set_playback_source_params(self, pm: ParamMaker):
        """fileSource reads the recording of PlaybackFile, a relative path is relative to the preset."""
        playback = str(self.stp.get("PlaybackFile", "")).strip()
        if not playback:
            raise PresetError(f'"Source" : "{PLAYBACK}" needs "PlaybackFile", the path of the '
                              f'recording (.sig).')
        in_fp = parse_playback_path(self.stp_path, playback)
        if not os.path.isfile(in_fp):
            raise PresetError(f"Playback file not found: {in_fp}")
        pm["fileSource"]["Path"] = f"\"{in_fp}\""
        pm["fileSink"]["Enabled"] = "false"

    def apply_params(self, pm: ParamMaker):
        """Fill the ParamMaker pm from self.stp; demos override to add their
        specific parameters and still call parse_common_params()."""
        self.parse_common_params(pm)

    def rec_base_preset(self) -> dict:
        """Preset the saved recording preset is built on top of, so a recording can be
        replayed like any other playback demo. None saves the run's preset as it is."""
        return None

    def demo_key(self) -> str:
        """The demo folder below Demos, e.g. "ULPP/ULPP". Saved as "Demo" in recording
        presets, so the demo launcher knows which demo plays a recording back."""
        folder = Path(inspect.getfile(type(self))).resolve().parent
        return f"{folder.parent.name}/{folder.name}"

    def parse_common_params(self, pm: ParamMaker):

        stp = self.stp

        # A serial board already has its firmware. Its serialBoardComs section is copied with
        # the other sections below, and set_serial_params checks it and sets the port.
        if self.source == LIVE:
            self.set_live_source_params(pm)
        elif self.source == PLAYBACK:
            self.set_playback_source_params(pm)

        for sec, dct in stp.items():
            if sec in self.skip_sections or not isinstance(dct, dict):
                continue
            suffix = self.section_param_suffix(sec)
            for param, val in dct.items():
                name = param if param.endswith(suffix) else param + suffix
                pm[sec][name] = self.par_value(sec, param.removesuffix(suffix), val)

        if self.isserial:
            self.set_serial_params(pm)

        if not self.islive and self.video_param_section:
            self.resolve_video_paths(pm)

        if self.islive and stp.get("DoRecording", False):
            # without a RecordingDirectory in the preset, RecordingsDir of local_settings.json
            rec_dir = str(stp.get("RecordingDirectory", "")).strip() or str(recordings_dir())
            self.rec_fp, self.rec_preset_fp = prep_rec_dir(
                stp, rec_dir, stp.get("RecordingPrefix", RECORDING["RecordingPrefix"]),
                ignore_keys=self.skip_sections + self.rec_skip_sections,
                base_preset=self.rec_base_preset(),
                demo=self.demo_key())
            pm["fileSink"]["Enabled"] = "true"
            pm["fileSink"]["Path"] = f"\"{self.rec_fp}\""

    def set_serial_params(self, pm: ParamMaker):
        """
        Checks the serialBoardComs section and sets the serial port of the board. A preset
        without "Port", or with "Port" : "", asks for the port in the serial port window, and
        with "ZephyrUART" also for the baud rate, see NoveldaUtils/serial_boards.py. Raises
        PortChoiceCancelled when the user cancels the run there.
        """
        problems = serial_problems(self.stp)
        if problems:
            raise PresetError(" ".join(problems))
        port = preset_port(self.stp)
        if not port:
            preset_name = Path(self.stp_path).name if self.stp_path else ""
            try:
                port, baud_rate = choose_port(self.source, preset_baud_rate(self.stp), preset_name)
            except RuntimeError as e:
                raise PresetError(f'{e} To run without the window, set "Port" in the "{SERIAL_SECTION}" '
                                  f'section of the preset.') from e
            if self.source == ZEPHYR_UART:
                pm[SERIAL_SECTION]["BaudRate"] = baud_rate
                print(f"Serial port: {port}, {baud_rate} baud")
            else:
                print(f"Serial port: {port}")
        pm[SERIAL_SECTION]["Port"] = par_string(port)

    def par_value(self, section: str, param: str, value) -> str:
        """A value of a preset section as a .par value. The values of string_params get their
        double quotes. param is the name without the mode suffix."""
        if not isinstance(value, str):
            raise PresetError(f'"{param}" : {json.dumps(value)} in "{section}" must be text in .par '
                              f'syntax, for example "4.0", "true" or "{{0u16, 1u16}}".')
        if param not in self.string_params:
            return value
        try:
            return par_string(value)
        except ValueError as e:
            raise PresetError(f'"{param}" in "{section}": {e}') from e

    def resolve_video_paths(self, pm: ParamMaker):
        """Resolve relative VideoFilePath / VideoSyncPath in video_param_section against
        the preset folder, like PlaybackFile, so a recording folder can be moved."""
        sec = self.stp.get(self.video_param_section)
        if not isinstance(sec, dict):
            return
        for key in ("VideoFilePath", "VideoSyncPath"):
            path = str(sec.get(key, "")).strip().strip("\"")
            if path:
                abs_path = Path(parse_playback_path(self.stp_path, path)).as_posix()
                pm[self.video_param_section][key] = f"\"{abs_path}\""

    def section_param_suffix(self, section: str) -> str:
        """Suffix of the parameter names of a preset section in the flow: "_Mode0"
        for "RadarSource.Mode0" if "Mode0" is in suffixed_section_modes, else ""."""
        for mode in self.suffixed_section_modes:
            if section.endswith(f".{mode}"):
                return f"_{mode}"
        return ""

    def parse_presence_sending_params(self, section: str = "public"):
        """Adjust the streaming timeouts in the given section of the setup for the
        ULPP presence demos (SendOutputOnPresenceChangeOnly / EnableSignalFrameSending).
        ULPP has them in "public.Algorithm". Call before parse_common_params()."""
        pub = self.stp.setdefault(section, {})

        if pub.get("SendOutputOnPresenceChangeOnly", "false") == "true":
            pub["StillAliveTimeToSendMs"] = "10000"
            pub["StreamingTimeout_ms "] = "12000"
            pub["BreakTimeout_ms "] = "1000"

        if not pub.get("EnableSignalFrameSending", "true") == "true":
            pub["StreamingTimeout_ms "] = "0"  # infinite
            pub["BreakTimeout_ms "] = "1000"

    # ------------------------------------------------- callback-variant hooks

    def extract(self, node_key, frame) -> tuple:
        """Turn a tapped output frame into the payload tuple passed to the user
        callback; return None for frames the callback should not see."""
        raise NotImplementedError(
            f"{type(self).__name__} does not support callback runs")

    @staticmethod
    def get_sharedmem_info(stp: dict) -> tuple[int, int]:
        """Return (block_size, num_blocks) for the shared-memory ring buffer.

        block_size is the max size in bytes of a single frame's payload;
        num_blocks is how many frames can be buffered before live mode drops.

        Adapters override this and derive the sizing from the preset (stp),
        e.g. from the configured range bins / FFT size / number of angles.
        """
        return DEFAULT_SHM_BLOCK_SIZE, DEFAULT_SHM_NUM_BLOCKS
