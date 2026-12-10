# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
X7 ULPP-on-host demo family, ULPP runs on the host PC: preset -> parameters
for both the plot variant (runX7_ULPPOnHost_Plot.py) and the callback variant
(runX7_ULPPOnHost_Callback_example.py via ULPPOnHostCallback).

  - "Source" : "Live":     serviceSource -> fileSink records raw radar data, and
                           serviceSource -> ULPP_Total_Playback_Adapter -> ULPP_Total -> plotter
                           shows the ULPP output while it records
  - "Source" : "ZephyrUART" or "ZephyrUSB":
                           the same with serialBoardComs, from a dev board with the RadarDirect
                           serial firmware
  - "Source" : "Playback": fileSource -> ULPP_Total -> plotter, or fileSource -> ULPP_Total ->
                           ULPPParamNode -> callback, the recording holds raw radar data

The demo also runs the presets of the ULPP demo, see NoveldaUtils/ulpp_onhost_presets.py.

The callback gets the production or the debug output, "DebugOutput" in the
"public.Algorithm" section of the preset decides. ULPPParamNode adds the parameters to the first frame.

The radar configuration of a recording (ULPP_ONHOST_RECORDING) and the ULPP sections of the
playback preset a recording saves (ULPP_ONHOST_PLAYBACK) are in NoveldaUtils/preset_templates.py.

ULPP processing on the X7 chip is the ULPP demo (Demos/ULPP/ULPP).
"""

import math
import sys

from copy import deepcopy

from ULPPPlotter.ULPP_Helper import ULPPHelper
from NoveldaUtils.callback_runner import ProcessCallbackRunner
from NoveldaUtils.demo_adapter import DemoAdapter, VARIANT_CALLBACK, VARIANT_PLOT, DEFAULT_SHM_BLOCK_SIZE
from NoveldaUtils.fnv1a_py import fnv1a_py
from NoveldaUtils.misc import can_rewrite_line
from NoveldaUtils.param_maker import ParamMaker
from NoveldaUtils.preset_source import PLAYBACK, SOURCES, PresetError
from NoveldaUtils.preset_templates import (ULPP_ONHOST_MAX_FPS, ULPP_ONHOST_MAX_MFRAMES, ULPP_ONHOST_MAX_PULSES,
                                           ULPP_ONHOST_PLAYBACK, ULPP_ONHOST_RECORDING)
from NoveldaUtils.ulpp_onhost_presets import is_ulpp_preset, recording_seconds, ulpp_onhost_preset


# ----------- recording stuff -----------
_REC_RADAR = ULPP_ONHOST_RECORDING["RadarSource"]
REC_FPS = int(float(_REC_RADAR["FPS"]))
# each Tx channel of the sequence gives its own radar frame
REC_TXS = len(_REC_RADAR["TxChannelSequence"].strip("{}").split(","))
REC_FRAMES_PER_SEC = REC_FPS*REC_TXS


class RecordingClock:
    """The cancel function of a recording run. It ends the run after frames radar frames, or with
    frames None never, then the run ends when the plotter window is closed or the demo is stopped.
    In a terminal and in the demo launcher it shows the seconds on one line.

    flow.run calls the cancel function once before each pass through the graph (ProcessWhileData in
    SignalFlow/Core/SignalFlow.h). Each pass starts with serviceSource or serialBoardComs, which waits
    for the next radar frame (no BreakTimeout_ms is set). A node that returns Break, like the playback
    adapter and ULPP_Total for the frames they skip, only stops its own branch in that pass. So the
    number of calls is the number of recorded frames."""

    def __init__(self, frames: int | None):
        self.frames = frames
        self.count = 0
        self.rewrite = can_rewrite_line()

    def __call__(self) -> bool:
        if self.frames is not None and self.count >= self.frames:
            print("\r\033[KULPP recording finished." if self.rewrite else "ULPP recording finished.")
            return True
        if self.rewrite and self.count % REC_FRAMES_PER_SEC == 0:
            seconds = self.count // REC_FRAMES_PER_SEC
            if self.frames is None:
                text = f"Recording, seconds: {seconds}"
            else:
                text = f"Recording, seconds remaining: {math.ceil((self.frames - self.count)/REC_FRAMES_PER_SEC)}"
            print(f"\r\033[K{text}", end="", flush=True)
        self.count += 1
        return False


# PulsesPerIteration and IterationsPerFrame of each mode in Parameters/RadarSource_Mode0.par and
# RadarSource_Mode1.par, the flow uses them when the preset doesn't set them
FLOW_PULSES = {"Mode0": (6, 16), "Mode1": (154, 130)}


def limit_pulses(pm: ParamMaker, mode: str):
    """Lowers PulsesPerIteration of the mode when PulsesPerIteration x IterationsPerFrame is more
    than ULPP_ONHOST_MAX_PULSES. On the PC only the product counts, and IterationsPerFrame must stay
    an even number for the chip, so PulsesPerIteration is the one that changes."""
    ppi_name, ipf_name = f"PulsesPerIteration_{mode}", f"IterationsPerFrame_{mode}"
    try:
        ppi_values, ipf_values = pm.numbers(ppi_name), pm.numbers(ipf_name)
    except ValueError as e:
        raise PresetError(str(e)) from None

    ppi = int(max(ppi_values.values(), default=FLOW_PULSES[mode][0]))
    ipf = int(max(ipf_values.values(), default=FLOW_PULSES[mode][1]))
    if ppi*ipf <= ULPP_ONHOST_MAX_PULSES:
        return

    new_ppi = ULPP_ONHOST_MAX_PULSES // ipf
    if new_ppi < 1:
        raise PresetError(f"{mode}: IterationsPerFrame {ipf} is more than ULPP on host can run with "
                          f"({ULPP_ONHOST_MAX_PULSES}).")
    for section in ppi_values or [f"RadarSource.{mode}"]:
        pm[section][ppi_name] = str(new_ppi)

    snr_loss = 10*math.log10(ppi/new_ppi)
    print(f"ULPP on host: {mode} has PulsesPerIteration x IterationsPerFrame = {ppi} x {ipf} = {ppi*ipf}, "
          f"the recording allows at most {ULPP_ONHOST_MAX_PULSES}. It runs with PulsesPerIteration {new_ppi} "
          f"({new_ppi} x {ipf} = {new_ppi*ipf}), so the radar data has {snr_loss:.1f} dB less SNR than the "
          f"ULPP demo gets on the X7 chip with these settings.")


class ULPPOnHostAdapter(DemoAdapter):
    demo_name = "X7 ULPP on host"
    sources = SOURCES

    plot_flows = {
        "playback": "ULPPTotal_PlaybackOnHost_Plot",
    }
    # live ULPP callback (on the chip) is in Demos/ULPP/ULPP
    callback_flows = {
        "playback": "ULPPTotal_PlaybackOnHost_Callback",
    }
    callback_sources = (PLAYBACK,)

    # a live run records and runs ULPP on the live radar data, see flow_name
    recording_flows = {
        "live_record" : "ULPPTotal_LiveRecord_Plot",
        # a dev board with the RadarDirect serial firmware instead of the X7 on USB
        "serial_record" : "ULPPTotal_LiveSerialRecord_Plot"
    }

    # node key of ULPPParamNode. ULPP_Total also taps its output, the callback only gets
    # the frames of ULPPParamNode.
    _param_node_key = int(fnv1a_py("ULPPPlotter.ulpp_param_node.ULPPParamNode"))

    # ULPPParamNode publishes what the internal ProcessCallbackRunner._publish_params sends
    backchannel_param_section = "ULPPParamNode"

    # the preset has "FPS" in "RadarSource.Mode0", ULPP_Total gets FPS_Mode0
    suffixed_section_modes = ("Mode0", "Mode1")

    # ULPPPlotter reads the video of a "RecordVideo" recording from this section
    video_param_section = "ULPPPlottingParameters"

    @staticmethod
    def get_sharedmem_info(stp: dict) -> tuple[int, int]:
        # one block: the playback stalls on a full ring, so it runs at most one frame ahead of the
        # callback and a _publish_params() update shows 3 or 4 frames later (20 blocks: about 22 frames)
        return DEFAULT_SHM_BLOCK_SIZE, 1

    @classmethod
    def prepare_preset(cls, stp: dict, stp_path: str, variant: str = VARIANT_PLOT) -> dict:
        # the plot demo runs a preset of the ULPP demo live with the RadarDirect firmware and records
        if not is_ulpp_preset(stp_path):
            return stp
        if variant == VARIANT_CALLBACK:
            raise PresetError("This is a preset of the ULPP demo, and the ULPP on host callback only plays back "
                              "recordings of the ULPP on host demo. Use the _preset.json file of a recording, or "
                              "run this preset with the ULPP callback demo.")
        preset = ulpp_onhost_preset(stp_path, stp)
        print(f"ULPP on host runs this preset of the ULPP demo live with the RadarDirect firmware, and "
              f"records into a folder that starts with {preset['RecordingPrefix']}.")
        return preset

    def __init__(self, stp: dict, variant: str = VARIANT_PLOT):
        super().__init__(stp, variant)
        # a live or serial run is always a recording, ULPPOnHost has no other live processing.
        # The callback variant only plays back, the live callback is in Demos/ULPP/ULPP.
        self.isrecording = self.islive and variant == VARIANT_PLOT
        if self.isrecording:
            # parse_common_params and the camera recording only record with DoRecording
            stp["DoRecording"] = True
            self.demo_name = "ULPP_Recording"

        self.ulpp_helper = ULPPHelper()

    def flow_name(self) -> str:
        """Name of the preset/flow to run (without the .sfl extension)."""

        if self.isrecording:
            return self.recording_flows["serial_record" if self.isserial else "live_record"]

        return super().flow_name()

    def rec_base_preset(self) -> dict:
        # a recording preset without the ULPP sections still saves a full playback preset
        return deepcopy(ULPP_ONHOST_PLAYBACK)

    def apply_params(self, pm: ParamMaker):
        pm["ULPPPlottingParameters"]["IsLive"] = "true" if self.islive else "false"

        # checked before parse_common_params makes the recording folder
        seconds = recording_seconds(self.stp) if self.isrecording else None

        self.parse_common_params(pm)

        if self.isrecording:
            # a recording always runs with the same radar configuration, whatever the preset has
            for sec, values in ULPP_ONHOST_RECORDING.items():
                for param, value in values.items():
                    pm[sec][param] = value

            if seconds is None:
                print("ULPP on host records until you close the plotter window or stop the demo.")
                self.cancel_func = RecordingClock(None)
            else:
                print(f"ULPP on host records for {seconds:g} seconds.")
                self.cancel_func = RecordingClock(max(1, round(seconds*REC_FRAMES_PER_SEC)))

        # playback and the recording go through the playback adapter, which makes the data of each
        # mode from the recording, whichever section sets the values
        for mode in self.suffixed_section_modes:
            pm.check_fix_param_all_sections(f"FPS_{mode}", max_val=ULPP_ONHOST_MAX_FPS)
            pm.check_fix_param_all_sections(f"MframesPerPulse_{mode}", max_val=ULPP_ONHOST_MAX_MFRAMES)
            limit_pulses(pm, mode)

    def extract(self, node_key, frame):

        if node_key != self._param_node_key:
            return None

        if not self.ulpp_helper.read_frame(frame):
            return None

        return (self.ulpp_helper,)


class ULPPOnHostCallback(ProcessCallbackRunner):
    adapter_class = ULPPOnHostAdapter

if __name__ == "__main__":
    print("Don't run this file directly, exiting...")
    import sys
    sys.exit(1)