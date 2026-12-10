# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
X7 RadarDirect (baseband raw) demo family: preset -> parameters for both the
plot variant (runX7BasebandRawPlot.py) and the callback variant
(runX7RadarDirectCallback_example.py via RadarDirectCallback).
"""

import numpy as np

from NoveldaUtils.callback_runner import ProcessCallbackRunner
from NoveldaUtils.demo_adapter import DemoAdapter, VARIANT_PLOT
from NoveldaUtils.preset_source import SOURCES
from NoveldaUtils.semantics import *


class X7RadarDirectAdapter(DemoAdapter):
    demo_name = "X7 RadarDirect BasebandRaw"
    sources = SOURCES

    plot_flows = {
        "live": "LiveHostPlot_Baseband_Python",
        "playback": "PlaybackHostPlot_Baseband_Python",
        "live_dcremoval": "LiveHostPlot_Baseband_DCRemoval_Python",
        "playback_dcremoval": "PlaybackHostPlot_Baseband_DCRemoval_Python",
        "serial": "LiveSerialPlot_Baseband_Python",
    }
    callback_flows = {
        "live": "LiveHost_RadarDirect_Python",
        "playback": "PlaybackHost_RadarDirect_Python",
        "live_dcremoval": "LiveHost_RadarDirect_DCRemoval_Python",
        "playback_dcremoval": "PlaybackHost_RadarDirect_DCRemoval_Python",
    }

    # BasebandPlotter reads the video of a "RecordVideo" recording from this section
    video_param_section = "BBPlottingParameters"

    def __init__(self, stp: dict, variant: str = VARIANT_PLOT):
        super().__init__(stp, variant)
        self.dc_removal = stp.get("DCRemoval", False)
        self._range_offset = -1.0
        self._bin_length = -1.0

    def flow_key(self):
        if self.isserial:
            return "serial"
        key = "live" if self.islive else "playback"
        if self.dc_removal:
            key += "_dcremoval"
        return key

    def apply_params(self, pm):
        pm["BBPlottingParameters"]["IsLive"] = "true" if self.islive else "false"
        pm["BBPlottingParameters"]["DCRemoval"] = "true" if self.dc_removal else "false"

        self.parse_common_params(pm)

    def extract(self, node_key, frame):
        if SIGSEM_RADAR_PARAMETERS in frame:
            self._range_offset = np.asarray(frame[SIGSEM_RADAR_PARAMETERS][ARRSEM_RANGE_OFFSET])[0]
            self._bin_length = np.asarray(frame[SIGSEM_RADAR_PARAMETERS][ARRSEM_BIN_LENGTH])[0]

        seq_num = frame.sequence_number
        timestamp = frame.timestamp

        trx_mask = np.asarray(frame[SIGNAL_SEMANTIC_RADAR_X7][ARRAY_SEMANTIC_RADAR_TRXMASK])[0]

        data = None
        if ARRAY_SEMANTIC_BBIQ_FLOAT32 in frame[SIGNAL_SEMANTIC_RADAR_X7]:
            data = np.asarray(frame[SIGNAL_SEMANTIC_RADAR_X7][ARRAY_SEMANTIC_BBIQ_FLOAT32])
        elif ARRAY_SEMANTIC_RF_FLOAT32 in frame[SIGNAL_SEMANTIC_RADAR_X7]:
            data = np.asarray(frame[SIGNAL_SEMANTIC_RADAR_X7][ARRAY_SEMANTIC_RF_FLOAT32])
        else:
            raise RuntimeError("There is no data in the radar frame.")

        return (trx_mask, data, seq_num, timestamp, self._range_offset, self._bin_length)


class RadarDirectCallback(ProcessCallbackRunner):
    adapter_class = X7RadarDirectAdapter
