# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from __future__ import annotations

import numpy as np

import PySignalFlow as psf

from NoveldaUtils.misc import (count_max_rx_channels, get_radar_statechanges_from_buff, power_to_db,
                               rd_maps_shm_block_size)
from NoveldaUtils.node_params import as_bool, as_float, as_int, as_pair, as_text, read_params
from NoveldaUtils.plotter_process import PlotterNode
from NoveldaUtils.semantics import (ARRAY_SEMANTIC_RADAR_TRXMASK, ARRAY_SEMANTIC_RANGEDOPPLER_POWER_AGGREGATED_RAWCHANNELS,
                                    SIGNAL_SEMANTIC_RANGEDOPPLER)
from RangeDopplerPlotter.rangedoppler_data import RDRawPlotData, RDRawSetup, RangeDopplerParams

# parameter -> how it is read into the field of RangeDopplerParams with the same name
PARAM_READERS = {
    "FPS": as_float,
    "FFTSize": as_int,
    "RangeOffset": as_float,
    "BinLength": as_float,
    "NumFramesInPD": as_int,
    "FramesBetweenPD": as_int,
    "MaxBufferedFrames": as_int,
    "GraphicsUpdateFreq": as_int,
    "enableDCRemoval": as_bool,
    "IsLive": as_bool,
    "XLimVec": as_pair,
    "YLimVec": as_pair,
    "ZLimVec": as_pair,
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
}


class RangeDopplerPlotter(PlotterNode):
    plotter_name = "RangeDopplerPlotter"

    def __init__(self, *_):
        self.params = RangeDopplerParams()
        # TX entries and RX channels per aggregated frame, they size the shm blocks. The
        # defaults (2 x 2) are for flows without them in RadarSource, for example X4.
        self.num_tx_entries = 2
        self.num_rx_channels_max = 2

    def set_parameters(self, context, params, sections):
        for section in sections:
            if section not in params:
                continue
            sec = params[section]
            read_params(self.params, sec, PARAM_READERS)
            if "TxChannelSequence" in sec:
                self.num_tx_entries = np.array(sec["TxChannelSequence"]).size
            if "RxMaskSequence" in sec:
                self.num_rx_channels_max = count_max_rx_channels(np.array(sec["RxMaskSequence"]).ravel())

    def _has_range_params(self) -> bool:
        return self.params.RangeOffset is not None and self.params.BinLength is not None

    def buildup(self):
        # one power map of range x FFTSize per TX entry and RX channel. 30 blocks, so a
        # playback loads fast.
        block_size = rd_maps_shm_block_size(self.num_tx_entries * self.num_rx_channels_max, self.params.FFTSize)
        self.start_plotter(block_size, 30, self.params if self._has_range_params() else None)

    def plot_data(self, frame) -> RDRawPlotData:
        signal = frame[SIGNAL_SEMANTIC_RANGEDOPPLER]
        # (TX entry, RX channel, range, Doppler)
        power = np.asarray(signal[ARRAY_SEMANTIC_RANGEDOPPLER_POWER_AGGREGATED_RAWCHANNELS])
        trx_mask = np.asarray(signal[ARRAY_SEMANTIC_RADAR_TRXMASK])
        num_tx, num_rx, num_range, num_doppler = power.shape

        # dB of all maps in one new float32 array, the frame of the flow is not changed.
        # 1e-16 keeps log(0) out.
        db = power_to_db(power, 1e-16).astype(np.float32, copy=False)
        # the maps by (TX number, RX channel), column 1 of the mask is the TX number
        maps = {(int(trx_mask[tx, 1]), rx): db[tx, rx] for tx in range(num_tx) for rx in range(num_rx)}

        p = self.params
        setup = RDRawSetup(
            num_tx_channels=num_tx,
            num_rx_channels=num_rx,
            num_bins_range=num_range,
            num_bins_doppler=num_doppler,
            fps=p.FPS,
            fft_size=p.FFTSize,
            range_offset=p.RangeOffset,
            bin_length=p.BinLength,
            zlim_vec=p.ZLimVec,
            convert2pwr=True,
        )
        return RDRawPlotData(RDRawSetup=setup, rd_dict_data=maps, trx_mask=trx_mask,
                             timestamp=frame.timestamp, seq_num=frame.sequence_number)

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
