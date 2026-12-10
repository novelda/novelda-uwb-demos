# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from __future__ import annotations

import numpy as np

import PySignalFlow as psf

from NoveldaUtils.misc import get_radar_statechanges_from_buff
from NoveldaUtils.semantics import *

class MultiRDParamNode:
    def __init__(self, *_):

        self.sent_parameters = False

        self.range_offset = None
        self.bin_length = None
        self.fps = 0.0
        self.fft_size = 0
        self.az_beam_angles = np.array([], dtype=float)
        self.convert2Pwr = True

    def set_parameters(self, context, params, sections):
        for section in sections:
            if section not in params:
                continue
            curr_sec = params[section]

            if "RangeOffset" in curr_sec:
                self.range_offset = float(np.array(curr_sec["RangeOffset"])[0])
            if "BinLength" in curr_sec:
                self.bin_length = float(np.array(curr_sec["BinLength"])[0])
            if "FPS" in curr_sec:
                self.fps = float(np.array(curr_sec["FPS"])[0])
            if "FFTSize" in curr_sec:
                self.fft_size = int(np.array(curr_sec["FFTSize"])[0])
            if "azBeamAngles" in curr_sec:
                self.az_beam_angles = np.array(curr_sec["azBeamAngles"], dtype=float)
            if "Convert2Pwr" in curr_sec:
                self.convert2Pwr = bool(np.array(curr_sec["Convert2Pwr"])[0])
                
    def buildup(self):
        self.param_vec = np.concatenate(
            (np.array([self.range_offset, self.bin_length, self.fps, float(self.convert2Pwr)], dtype=np.float32),
            self.az_beam_angles.astype(np.float32))
        )

    def teardown(self):
        pass

    def process(self, sf):

        if self.range_offset is None or self.bin_length is None:
            bin_length, range_offset, num_bins = get_radar_statechanges_from_buff(sf)
            if bin_length is not None and range_offset is not None:
                self.range_offset = range_offset
                self.bin_length = bin_length
                self.buildup()
        
        for i in range(len(sf)):

            frame = sf[i]
            if frame is None or SIGNAL_SEMANTIC_RANGEDOPPLER not in frame:
                continue

            timestamp = frame.timestamp
            sequence_number = frame.sequence_number

            # decide is it X7 beamed RD or X4 RD

            if ARRAY_SEMANTIC_RANGEDOPPLERPOWER_4D in frame[SIGNAL_SEMANTIC_RANGEDOPPLER] or \
                ARRAY_SEMANTIC_RANGEDOPPLERPOWER_IQ_4D in frame[SIGNAL_SEMANTIC_RANGEDOPPLER]:

                data_arrsem = None

                if ARRAY_SEMANTIC_RANGEDOPPLERPOWER_4D in frame[SIGNAL_SEMANTIC_RANGEDOPPLER]:
                    data_arrsem = ARRAY_SEMANTIC_RANGEDOPPLERPOWER_4D
                elif ARRAY_SEMANTIC_RANGEDOPPLERPOWER_IQ_4D in frame[SIGNAL_SEMANTIC_RANGEDOPPLER]:
                    data_arrsem = ARRAY_SEMANTIC_RANGEDOPPLERPOWER_IQ_4D
                else:
                    raise RuntimeError("Wrong signal/array semantic in frame")

                # np.asarray, no copy: PySignalFlow copies the returned arrays into the
                # output frame before process returns, while the input frame still exists
                out = {
                    "timestamp": timestamp,
                    "sequence_number": sequence_number,
                    "state_changes": [],
                    "signals": {
                        SIGSEM_RADAR_PARAMETERS: {
                            ARRSEM_RD_BEAM_PARAMS : self.param_vec
                        },
                        SIGNAL_SEMANTIC_RANGEDOPPLER: {
                            data_arrsem: np.asarray(frame[SIGNAL_SEMANTIC_RANGEDOPPLER][data_arrsem])
                        }
                    }
                }

            else:
                data_arrsem = None
                if self.convert2Pwr:
                    data_arrsem = ARRAY_SEMANTIC_RANGEDOPPLER_POWER_AGGREGATED_RAWCHANNELS
                else:
                    data_arrsem = ARRAY_SEMANTIC_RANGEDOPPLER_IQ_AGGREGATED_RAWCHANNELS
                # np.asarray, no copy, as above
                out = {
                    "timestamp": timestamp,
                    "sequence_number": sequence_number,
                    "state_changes": [],
                    "signals": {
                        SIGSEM_RADAR_PARAMETERS: {
                            ARRSEM_RD_BEAM_PARAMS : self.param_vec
                        },
                        SIGNAL_SEMANTIC_RANGEDOPPLER: {
                            data_arrsem: np.asarray(frame[SIGNAL_SEMANTIC_RANGEDOPPLER][data_arrsem])
                        }
                    }
                }

            self.sent_parameters = True

            return out, psf.ProcessResult.Continue
        
        return None, psf.ProcessResult.Break