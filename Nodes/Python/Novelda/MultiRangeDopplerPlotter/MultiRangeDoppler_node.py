# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from __future__ import annotations

import numpy as np

import PySignalFlow as psf

from MultiRangeDopplerPlotter.multirangedoppler_data import MultiRDPlotData, MultiRDSetup, MultiRangeDopplerParams
from NoveldaUtils.misc import get_radar_statechanges_from_buff, power_to_db, rd_maps_shm_block_size
from NoveldaUtils.node_params import as_bool, as_float, as_floats, as_int, as_pair, as_text, read_params
from NoveldaUtils.plotter_process import PlotterNode
from NoveldaUtils.semantics import ARRAY_SEMANTIC_RANGEDOPPLERPOWER_4D, SIGNAL_SEMANTIC_RANGEDOPPLER

# parameter -> how it is read into the field of MultiRangeDopplerParams with the same name
PARAM_READERS = {
    "FPS": as_float,
    "FFTSize": as_int,
    "RangeOffset": as_float,
    "BinLength": as_float,
    "NumFramesInPD": as_int,
    "FramesBetweenPD": as_int,
    "MaxBufferedFrames": as_int,
    "GraphicsUpdateFreq": as_int,
    "GridColsPerRow": as_int,
    "enableDCRemoval": as_bool,
    "IsLive": as_bool,
    "azBeamAngles": as_floats,
    "RangeSlicesToPlot": as_floats,
    "DopplerSlicesToPlot": as_floats,
    "AngleSlicesToPlot": as_floats,
    "PowerLimVec": as_pair,
    "RangeLimVec": as_pair,
    "DopplerLimVec": as_pair,
    "AngleLimVec": as_pair,
    "VideoFilePath": as_text,
    "VideoSyncPath": as_text,
    "VideoCameraDelay_ms": as_int,
    # RadarSource parameters for the info box
    "PulsePeriod": as_int,
    "MframesPerPulse": as_int,
    "PulsesPerIteration": as_int,
    "TxPower": as_int,
    "IterationsPerFrame": as_int,
}


class MultiRangeDopplerPlotter(PlotterNode):
    plotter_name = "MultiRangeDopplerPlotter"

    def __init__(self, *_):
        self.params = MultiRangeDopplerParams()

    def set_parameters(self, context, params, sections):
        for section in sections:
            if section in params:
                read_params(self.params, params[section], PARAM_READERS)

    def _has_range_params(self) -> bool:
        return self.params.RangeOffset is not None and self.params.BinLength is not None

    def buildup(self):
        # one power map of range x FFTSize per azimuth angle. 40 blocks, so a playback loads fast.
        block_size = rd_maps_shm_block_size(len(self.params.azBeamAngles), self.params.FFTSize)
        self.start_plotter(block_size, 40, self.params if self._has_range_params() else None)

    def plot_data(self, frame) -> MultiRDPlotData:
        # (angle, range, Doppler) of the first elevation
        power = np.asarray(frame[SIGNAL_SEMANTIC_RANGEDOPPLER][ARRAY_SEMANTIC_RANGEDOPPLERPOWER_4D])[0]
        p = self.params
        return MultiRDPlotData(
            multi_rd_setup=MultiRDSetup(fps=p.FPS, fft_size=p.FFTSize, range_offset=p.RangeOffset,
                                        bin_length=p.BinLength),
            # dB in a new float32 array, the frame of the flow is not changed
            rd_data=power_to_db(power, 1e-12).astype(np.float32, copy=False),
            timestamp=frame.timestamp,
            seq_num=frame.sequence_number,
        )

    def process(self, sf):
        if self.plotter_closed():
            return None, psf.ProcessResult.EndOfData

        # without RangeOffset and BinLength in the parameters, the radar source publishes them
        if not self._has_range_params():
            bin_length, range_offset, _ = get_radar_statechanges_from_buff(sf)
            if bin_length is not None and range_offset is not None:
                self.params.RangeOffset = range_offset
                self.params.BinLength = bin_length
                self.send_data(self.params)

        for i in range(len(sf)):
            frame = sf[i]
            if frame is not None and SIGNAL_SEMANTIC_RANGEDOPPLER in frame:
                self.send_data(self.plot_data(frame))

        return None, psf.ProcessResult.Continue
