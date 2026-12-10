# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from __future__ import annotations

import numpy as np

import PySignalFlow as psf

from NoveldaUtils.node_params import (as_bool, as_float, as_floats, as_int, as_ints, as_pair, as_text,
                                      read_params)
from NoveldaUtils.plotter_process import PlotterNode
from NoveldaUtils.semantics import ARRAY_SEMANTIC_BBIQ_MULTIFRAME_FLOAT32, SIGNAL_SEMANTIC_RADAR_X7
from RadarDirectBeamPlot.radardirectbeam_data import RadarDirectBeamData, RadarDirectBeamParams

# the blocks of the shared memory have room for this many range bins per beam
MAX_RANGE_BINS = 192 * 4

# parameter -> how it is read into the field of RadarDirectBeamParams with the same name
PARAM_READERS = {
    "FPS": as_float,
    "RangeOffset": as_float,
    "BinLength": as_float,
    "DCEstimationSmoothCoeff": as_float,
    "BeamSectorWidthDeg": as_float,
    "MaxBufferedFrames": as_int,
    "GraphicsUpdateFreq": as_int,
    "enableDCRemoval": as_bool,
    "IsLive": as_bool,
    "azBeamAngles": as_floats,
    "ThresholdAtRanges": as_floats,
    "ThresholdValues": as_floats,
    "RangeSlicesToPlot": as_floats,
    "AngleSlicesToPlot": as_floats,
    "PowerLimVec": as_pair,
    "AngleLimVec": as_pair,
    "RangeLimVec": as_pair,
    "ColorMapRange": as_pair,
    "VideoFilePath": as_text,
    "VideoSyncPath": as_text,
    "VideoCameraDelay_ms": as_int,
    # RadarSource parameters for the info box
    "PulsePeriod": as_int,
    "MframesPerPulse": as_int,
    "PulsesPerIteration": as_int,
    "TxPower": as_int,
    "IterationsPerFrame": as_int,
    "TxChannelSequence": as_ints,
}


class RadarDirectBeamPlot(PlotterNode):
    plotter_name = "RadarDirectBeamPlotter"

    def __init__(self, *_):
        self.params = RadarDirectBeamParams()

    def set_parameters(self, context, params, sections):
        for section in sections:
            if section in params:
                read_params(self.params, params[section], PARAM_READERS)

    def buildup(self):
        # one float32 per beam and range bin, and 50 kB for the rest of the frame. 40 blocks, so a
        # playback loads fast.
        block_size = len(self.params.azBeamAngles) * MAX_RANGE_BINS * 4 + 50_000
        self.start_plotter(block_size, 40, self.params)

    def plot_data(self, frame) -> RadarDirectBeamData:
        # (beam, I and Q, range bin) of the first elevation
        iq_parts = np.asarray(frame[SIGNAL_SEMANTIC_RADAR_X7][ARRAY_SEMANTIC_BBIQ_MULTIFRAME_FLOAT32])[0]

        # 20 log10 |I + jQ|. I and Q go into one complex array without a 1j * Q temporary, the
        # rest is done in place.
        iq = np.empty((iq_parts.shape[0], iq_parts.shape[2]), dtype=np.result_type(iq_parts.dtype, np.complex64))
        iq.real = iq_parts[:, 0, :]
        iq.imag = iq_parts[:, 1, :]
        db = np.abs(iq)
        db += 1e-16
        np.log10(db, out=db)
        db *= 20

        return RadarDirectBeamData(power_beam_data=db.astype(np.float32, copy=False),
                                   timestamp=frame.timestamp, seq_num=frame.sequence_number)

    def process(self, sf):
        if self.plotter_closed():
            return None, psf.ProcessResult.EndOfData

        for i in range(len(sf)):
            frame = sf[i]
            if frame is not None and SIGNAL_SEMANTIC_RADAR_X7 in frame:
                self.send_data(self.plot_data(frame))

        return None, psf.ProcessResult.Continue
