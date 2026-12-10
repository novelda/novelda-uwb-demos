# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
X7 ULPP demo family, ULPP runs on the X7 chip: preset -> parameters for
both the plot variant (runX7_ULPPPlot.py) and the callback variant
(runX7_ULPP_Callback_example.py via ULPPCallback).

  - "Source" : "Live":     serviceSource -> plotter, or serviceSource -> ULPPParamNode -> callback
  - "Source" : "ZephyrUART" or "ZephyrUSB":
                           serialBoardComs -> plotter (no callback variant)
  - "Source" : "Playback": fileSource -> plotter, or fileSource -> ULPPParamNode -> callback,
                           replays a recording of the ULPP output

The callback gets the production or the debug output, "DebugOutput" in the
"public.Algorithm" section of the preset decides. ULPPParamNode adds the parameters to the first frame.

ULPP processing on the host PC is the ULPPOnHost demo (Demos/ULPP/ULPPOnHost).
"""

from ULPPPlotter.ULPP_Helper import ULPPHelper
from NoveldaUtils.callback_runner import ProcessCallbackRunner
from NoveldaUtils.demo_adapter import DemoAdapter, VARIANT_PLOT, VARIANT_CALLBACK
from NoveldaUtils.fnv1a_py import fnv1a_py
from NoveldaUtils.preset_source import SOURCES


class ULPPAdapter(DemoAdapter):
    demo_name = "X7 ULPP"
    ba22_firmware_app = "ULPP"
    sources = SOURCES

    plot_flows = {
        "live": "ULPPTotal_LiveBA22Plot_Python",
        "serial": "ULPPTotal_LiveSerialPlot_Python",
        "playback": "ULPPTotal_PlaybackBA22Plot_Python",
    }
    callback_flows = {
        "live": "ULPPTotal_Live_Callback",
        "playback": "ULPPTotal_Playback_Callback",
    }

    # node key of ULPPParamNode. serviceSource also taps its output in the live flow, the
    # callback only gets the frames of ULPPParamNode.
    _param_node_key = int(fnv1a_py("ULPPPlotter.ulpp_param_node.ULPPParamNode"))

    # the preset has "FPS" in "RadarSource.Mode0", ULPP_Total gets FPS_Mode0
    suffixed_section_modes = ("Mode0", "Mode1")

    # ULPPPlotter reads the video of a "RecordVideo" recording from this section
    video_param_section = "ULPPPlottingParameters"

    def __init__(self, stp: dict, variant: str = VARIANT_PLOT):
        super().__init__(stp, variant)
        self.ulpp_helper = ULPPHelper()

    def apply_params(self, pm):
        pm["ULPPPlottingParameters"]["IsLive"] = "true" if self.islive else "false"

        if self.islive:
            self.parse_presence_sending_params("public.Algorithm")

        self.parse_common_params(pm)

        MF_MAX = 6

        pm.check_fix_param_all_sections("MframesPerPulse_Mode0", max_val=MF_MAX)
        pm.check_fix_param_all_sections("MframesPerPulse_Mode1", max_val=MF_MAX)

        # the chip sends the ULPP output
        if self.variant == VARIANT_CALLBACK and self.islive:
            pm["FlowControl"]["EnableTapOutput"] = "\"ULPP_Total\"_ID32"

    def extract(self, node_key, frame):

        if node_key != self._param_node_key:
            return None

        if not self.ulpp_helper.read_frame(frame):
            return None

        return (self.ulpp_helper,)


class ULPPCallback(ProcessCallbackRunner):
    adapter_class = ULPPAdapter

if __name__ == "__main__":
    print("Don't run this file directly, exiting...")
    import sys
    sys.exit(1)
