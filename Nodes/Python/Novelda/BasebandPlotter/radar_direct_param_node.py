# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from __future__ import annotations

import numpy as np

import PySignalFlow as psf

from NoveldaUtils.misc import get_radar_statechanges_from_buff
from NoveldaUtils.semantics import *

class RadarDirectParamNode:
    def __init__(self, *_):

        self.sent_parameters = False
        self.range_offset = None
        self.bin_length = None
        self.range_decimation = -1

    def set_parameters(self, context, params, sections):
        for section in sections:
            if section not in params:
                continue
            curr_sec = params[section]

            if "RangeOffset" in curr_sec:
                self.range_offset = float(np.array(curr_sec["RangeOffset"])[0])
            if "BinLength" in curr_sec:
                self.bin_length = float(np.array(curr_sec["BinLength"])[0])
            if "RangeDecimation" in curr_sec:
                self.range_decimation = int(np.array(curr_sec["RangeDecimation"])[0])
                
    def buildup(self):
        pass

    def teardown(self):
        pass

    def process(self, sf):

        if self.range_offset is None or self.bin_length is None:
            bin_length, range_offset, num_bins = get_radar_statechanges_from_buff(sf)
            if bin_length is not None and range_offset is not None:
                self.range_offset = range_offset
                self.bin_length = bin_length
        
        # only the last radar frame is output, so search from the end and
        # copy the data of that frame only
        for i in range(len(sf) - 1, -1, -1):
            frame = sf[i]
            if SIGNAL_SEMANTIC_RADAR_X7 not in frame:
                continue

            timestamp = frame.timestamp
            sequence_number = frame.sequence_number

            x7_signal = frame[SIGNAL_SEMANTIC_RADAR_X7]

            data_arrsem = None

            if ARRAY_SEMANTIC_BBIQ_FLOAT32 in x7_signal:
                data_arrsem = ARRAY_SEMANTIC_BBIQ_FLOAT32
            elif ARRAY_SEMANTIC_RF_FLOAT32 in x7_signal:
                data_arrsem = ARRAY_SEMANTIC_RF_FLOAT32

            out = {
                "timestamp": timestamp,
                "sequence_number": sequence_number,
                "state_changes": [],
                "signals": {
                    SIGSEM_RADAR_PARAMETERS: {
                        ARRSEM_BIN_LENGTH: np.array([self.bin_length], dtype=np.float32),
                        ARRSEM_RANGE_OFFSET: np.array([self.range_offset], dtype=np.float32),
                        ARRSEM_RANGE_DECIMATION: np.array([self.range_decimation], dtype=np.int32),
                    },
                    SIGNAL_SEMANTIC_RADAR_X7: {
                        data_arrsem: np.array(x7_signal[data_arrsem]),
                        ARRAY_SEMANTIC_RADAR_TRXMASK: np.array(x7_signal[ARRAY_SEMANTIC_RADAR_TRXMASK]),
                    }
                }
            }

            self.sent_parameters = True
            break

        return out, psf.ProcessResult.Continue