# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from __future__ import annotations

import numpy as np

import PySignalFlow as psf

from NoveldaUtils.node_params import (as_array, as_bool, as_float, as_floats, as_int, as_ints, as_pair,
                                      as_text, read_params)
from NoveldaUtils.plotter_process import PlotterNode
from NoveldaUtils.semantics import *
from ULPPPlotter.ulpp_data import ULPPNodeParams, ULPPDataFrame


def _int_list(value) -> list[int]:
    return as_ints(value).tolist()


def _pair_list(value) -> list[float] | None:
    pair = as_pair(value)
    return None if pair is None else pair.tolist()


def _array(signal, semantic) -> np.ndarray | None:
    """A copy of an array of the signal, None when the signal does not have it."""
    return np.array(signal[semantic]) if semantic in signal else None


# parameter -> how it is read into the field of ULPPNodeParams with the same name
PARAM_READERS = {
    "IsLive": as_bool,
    # float64: float32 values in pyqtgraph ranges overflow against its +-1E307 limits (NumPy 2)
    "ThrRangeVecBin": as_floats,
    "ThrSNR_Power_1D": as_array,
    "ThrSNR_Power_2D": as_array,
    "AccumulationWeight": as_float,
    "AccumulationStartRange": as_float,
    "TimePlotsHistory": as_int,
    "TopViewMaxRange_m": as_float,
    "InvertedTopView": as_bool,
    "TopView_History_s": as_int,
    "TopView_FOVdeg": as_float,
    "TopView_dFOVdeg": as_float,
    "TopView_dRange_m": as_float,
    "GraphicsUpdateFreq": as_int,
    "MaxBufferedFrames": as_int,
    "DefaultMiddlePlot": as_text,
    "DetectionStatistics": as_bool,
    "PowerModeScheme": as_int,
    "ModeStartingSet": as_int,
    "SendOutputOnPresenceChangeOnly": as_bool,
    "SecondsToWaitLeaveMode1": as_float,
    "VideoFilePath": as_text,
    "VideoSyncPath": as_text,
    "VideoCameraDelay_ms": as_int,
}

# The parameters of a mode, read into RadarSourceParams. In the flow their names end with the
# mode, FPS_Mode0 and FPS_Mode1.
MODE_PARAM_READERS = {
    "FPS": as_float,
    "PulsePeriod": as_int,
    "MframesPerPulse": as_int,
    "PulsesPerIteration": as_int,
    "IterationsPerFrame": as_int,
    "TxPower": as_int,
    "TxChannelSequence": _int_list,
    "RxMaskSequence": _int_list,
    "ThresholdLevelAdjustment_Linear": as_float,
    "ConfidenceValues": as_array,
    "TriggerRange1D": as_float,
    "DetectionZoneXYPoints": as_array,
    "DetectionZoneXYIndexBuffer": as_array,
    "RangeLimVec": _pair_list,
    "PowerLimVec": _pair_list,
}

# the section the ULPP_Total node publishes the noise floor of each mode in
NOISE_FLOOR_SECTION = "PlotHumanPresence2D"


class ULPPPlotter(PlotterNode):
    plotter_name = "ULPPPlotter"

    def __init__(self, *_):
        self.params = ULPPNodeParams()
        # the noise floor of Mode0 and Mode1, published by ULPP_Total with its first frames
        self.noise_floors = [None, None]

    def set_parameters(self, context, sf_params, sections):
        params = self.params
        for section in sections:
            if section not in sf_params:
                continue
            sec = sf_params[section]
            read_params(params, sec, PARAM_READERS)
            for cfg, suffix in ((params.mode0_radar_config, "_Mode0"), (params.mode1_radar_config, "_Mode1")):
                read_params(cfg, sec, MODE_PARAM_READERS, suffix)
                cfg.calc_is_1d_from_rx_masks()

    def buildup(self):
        # 20 blocks, to keep up with a high frame rate
        self.start_plotter(100_000, 20, self.params)

    def process(self, sf):
        if self.plotter_closed():
            return None, psf.ProcessResult.EndOfData

        for i in range(len(sf)):
            frame = sf[i]

            if "flow" in frame and "profiling_stats" in frame:
                continue

            if hasattr(frame, "state_changes"):
                state_changes = frame.state_changes
                if NOISE_FLOOR_SECTION in state_changes:
                    noise = state_changes[NOISE_FLOOR_SECTION]
                    self.noise_floors = [np.array(noise[f"NoiseFloorMode{mode}"]).ravel()[0] for mode in (0, 1)]

            if SIGNAL_SEMANTIC_HUMAN_PRESENCE not in frame:
                continue
            sig = frame[SIGNAL_SEMANTIC_HUMAN_PRESENCE]

            # the tag is the mode of the frame, 0 for the Mode0 config and 1 for the Mode1 config
            tag = frame.tag
            data = ULPPDataFrame(sequence_number=int(frame.sequence_number), timestamp=int(frame.timestamp),
                                      tag=tag, power_per_bin_lin=None)

            if ARRAY_SEMANTIC_ULPP_SIMPLE_OUT in sig:
                # the production output: one array and nothing else
                data.ulpp_simple_data = _array(sig, ARRAY_SEMANTIC_ULPP_SIMPLE_OUT)
            elif ARRAY_SEMANTIC_ULPP_DETECTIONS in sig:
                # the debug output
                data.ulpp_detections = _array(sig, ARRAY_SEMANTIC_ULPP_DETECTIONS)
                data.ulpp_zone_data = _array(sig, ARRAY_SEMANTIC_ULPP_ZONE_DATA)
                data.ulpp_1d_data = _array(sig, ARRAY_SEMANTIC_ULPP_1D_DATA)
                data.power_per_bin_lin = _array(sig, ARRAY_SEMANTIC_POWER_PER_BIN)
                data.max_abs_noise = self.noise_floors[0 if tag == 0 else 1]
            else:
                continue

            self.send_data(data)

        return None, psf.ProcessResult.Continue
