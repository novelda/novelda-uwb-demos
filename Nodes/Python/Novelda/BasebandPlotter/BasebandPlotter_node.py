# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from __future__ import annotations

import numpy as np

import PySignalFlow as psf

from BasebandPlotter.baseband_data import BasebandDataFrame, BasebandParams
from NoveldaUtils.misc import get_radar_statechanges_from_buff
from NoveldaUtils.node_params import as_bool, as_float, as_int, as_ints, as_pair, as_text, read_params
from NoveldaUtils.plotter_process import PlotterNode
from NoveldaUtils.semantics import *

# parameter -> how it is read into the field of BasebandParams with the same name
PARAM_READERS = {
    "FPS": as_float,
    "RangeOffset": as_float,
    "BinLength": as_float,
    "MaxBufferedFrames": as_int,
    "GraphicsUpdateFreq": as_int,
    "IsLive": as_bool,
    "PlotLinearScale": as_bool,
    "DCRemoval": as_bool,
    "XLimVec": as_pair,
    "YLimVec": as_pair,
    "ModuleType": as_text,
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


class BasebandPlotter(PlotterNode):
    plotter_name = "BasebandPlotter"

    def __init__(self, *_):
        self.params = BasebandParams()
        self._warned_if_data = False

    def set_parameters(self, context, params, sections):
        for section in sections:
            if section in params:
                read_params(self.params, params[section], PARAM_READERS)

    def _has_range_params(self) -> bool:
        return self.params.RangeOffset is not None and self.params.BinLength is not None

    def buildup(self):
        # 40 blocks, to keep up with a high frame rate
        self.start_plotter(100_000, 40, self.params if self._has_range_params() else None)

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
            if SIGNAL_SEMANTIC_RADAR_X7 not in frame:
                continue

            x7_signal = frame[SIGNAL_SEMANTIC_RADAR_X7]
            trx_mask = np.asarray(x7_signal[ARRAY_SEMANTIC_RADAR_TRXMASK])[0]
            # Python ints, as dict keys they pickle smaller and faster than numpy scalars
            chipnum, txactive, rxmask = trx_mask.tolist()

            amplitudes = {}
            if ARRAY_SEMANTIC_BBIQ_FLOAT32 in x7_signal:
                data = np.asarray(x7_signal[ARRAY_SEMANTIC_BBIQ_FLOAT32])
                # data has only the active receivers, in order, so its row is not the receiver
                # number when only Rx1 is active (rxmask == 2)
                active_rx = [rx for rx in (0, 1) if rxmask & (1 << rx)]
                if active_rx:
                    # |I + jQ| of all receivers in one call. The data is float32, I and Q go into
                    # a complex64 array without the 1j * Q and I + jQ temporaries.
                    iq = np.empty((data.shape[0], data.shape[-1]), dtype=np.complex64)
                    iq.real = data[:, 0, :]
                    iq.imag = data[:, 1, :]
                    amplitude = np.abs(iq)
                    for row, rx in enumerate(active_rx):
                        amplitudes[(chipnum, txactive, rx)] = amplitude[row]
            elif ARRAY_SEMANTIC_RF_FLOAT32 in x7_signal:
                if not self._warned_if_data:
                    self._warned_if_data = True
                    print("BasebandPlotter: the radar frames have IF data, which is not plotted")
                continue
            else:
                raise RuntimeError("There is no data in the radar frame.")

            self.send_data(BasebandDataFrame(
                power_data_dict=amplitudes,
                db_data_dict={},
                trx_vec=trx_mask,
                timestamp=frame.timestamp,
                seq_num=frame.sequence_number,
            ))

        return None, psf.ProcessResult.Continue
