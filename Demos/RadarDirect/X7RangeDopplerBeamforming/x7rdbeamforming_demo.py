# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
X7 RangeDoppler beamforming demo family: preset -> parameters for both the
plot variant (runX7RangeDopplerBeamforming.py) and the callback variant
(runX7RDBeamformingCallback_example.py via RDBeamformingCallback).
"""

import numpy as np

from NoveldaUtils.callback_runner import ProcessCallbackRunner
from NoveldaUtils.demo_adapter import DemoAdapter, VARIANT_PLOT
from NoveldaUtils.misc import rd_maps_shm_block_size
from NoveldaUtils.semantics import *


class RangeDopplerBeamHelper:
    def __init__(self, range_offset: float, bin_length: float, fps: float, azimuth_angles: np.ndarray, convert2pwr=False):
        self.range_offset = range_offset
        self.bin_length = bin_length
        self.fps = fps
        self.azimuth_angles = np.array(azimuth_angles, copy=True)

        # this will be initialised on first process call
        self.range_bins = 0
        self.fftSize = 0
        self.convert2pwr = convert2pwr

        self.initialized = False

    def update(self, rd_beams_shape: np.ndarray):
        if self.initialized:
            return

        numAngles = rd_beams_shape[0]
        if numAngles != len(self.azimuth_angles):
            raise ValueError("Azimuth angles do not match number of angles in data")

        self.range_bins = int(rd_beams_shape[1])
        # IQ output has the real and the imaginary part of each Doppler bin
        self.fftSize = int(rd_beams_shape[2] if self.convert2pwr else rd_beams_shape[2] // 2)

        self.range_vector = self.range_offset + np.arange(self.range_bins) * self.bin_length
        df = self.fps / self.fftSize
        self.fft_vector = (np.arange(self.fftSize) - self.fftSize // 2) * df
        self.doppler_vector = self.fft_vector

        self.initialized = True

    def get_range_offset(self) -> float:
        """
            Returns:
                float: The range in meters for the first rangebin.
        """
        return self.range_offset

    def get_bin_length(self) -> float:
        """
            Returns:
                float: The distance in meters between two rangebins.
        """
        return self.bin_length

    def get_range_bins(self) -> int:
        """
            Returns:
                int: The number of rangebins.
        """
        return self.range_bins

    def get_fft_size(self) -> int:
        """
            Returns:
                int: The fft-size corresponding to the number of doppler bins.
        """
        return self.fftSize

    def get_range_vector(self) -> np.ndarray:
        """
            Returns:
                np.ndarray: The range vector in meters for each range bin.
        """
        return self.range_vector

    def get_fft_vector(self) -> np.ndarray:
        """
             Returns:
                np.ndarray: The doppler vector in Hertz for each doppler bin.
        """
        return self.fft_vector

    def get_doppler_vector(self) -> np.ndarray:
        """
            Same as get_fft_vector

            Returns:
                np.ndarray: The doppler vectorvin Hertz for each doppler bin.
        """
        return self.get_fft_vector()

    def get_azimuth_angles(self) -> np.ndarray:
        """
            Returns:
                np.ndarray: The azimuth angle in degrees of each Range-Doppler map, the first axis of the data.
         """
        return self.azimuth_angles


# the number of azBeamAngles in Parameters/BeamForming.par, used when the preset has none
PAR_NUM_AZ_BEAM_ANGLES = 13


class X7RangeDopplerBeamformingAdapter(DemoAdapter):
    demo_name = "X7 Range-Doppler Beamforming"

    plot_flows = {
        "live": "LiveHostPlot_RangeDopplerBeamforming_Python",
        "playback": "PlaybackHostPlot_RangeDopplerBeamforming_Python",
    }
    callback_flows = {
        "live": "LiveHost_RangeDopplerBeamformingCallback_Python",
        "playback": "PlaybackHost_RangeDopplerBeamformingCallback_Python",
    }

    # MultiRangeDopplerPlotter reads the video of a "RecordVideo" recording from this section
    video_param_section = "MultiRDPlottingParameters"

    def __init__(self, stp: dict, variant: str = VARIANT_PLOT):
        super().__init__(stp, variant)
        self.rd_beam_helper: RangeDopplerBeamHelper = None

    @staticmethod
    def get_sharedmem_info(stp: dict) -> tuple[int, int]:
        # extract sends one map per azimuth angle, with Convert2Pwr false it has I and Q
        # for every doppler bin
        rd_sec = stp.get("RangeDoppler4D", {})
        angles = stp.get("BeamForming", {}).get("azBeamAngles")
        num_angles = len(angles.split(",")) if angles else PAR_NUM_AZ_BEAM_ANGLES
        fft_size = int(rd_sec.get("FFTSize", 512))
        values_per_bin = 1 if str(rd_sec.get("Convert2Pwr", "true")).strip().lower() == "true" else 2

        return rd_maps_shm_block_size(num_angles, fft_size * values_per_bin), 40

    def apply_params(self, pm):
        pm["MultiRDPlottingParameters"]["IsLive"] = "true" if self.islive else "false"

        self.parse_common_params(pm)

        if self.variant == VARIANT_PLOT:
            # the plotter wants power data; the callback variant keeps the
            # preset's Convert2Pwr so IQ output stays possible
            pm["RangeDoppler4D"]["Convert2Pwr"] = "true"

    def extract(self, node_key, frame):
        if self.rd_beam_helper is None:
            if SIGSEM_RADAR_PARAMETERS in frame:
                param_vec = np.array(frame[SIGSEM_RADAR_PARAMETERS][ARRSEM_RD_BEAM_PARAMS])
                self.rd_beam_helper = RangeDopplerBeamHelper(
                    param_vec[0], param_vec[1], param_vec[2], param_vec[4:], bool(param_vec[3])
                )

        seq_num = frame.sequence_number
        timestamp = frame.timestamp

        data: np.ndarray = None
        if ARRAY_SEMANTIC_RANGEDOPPLERPOWER_4D in frame[SIGNAL_SEMANTIC_RANGEDOPPLER]:
            data = np.asarray(frame[SIGNAL_SEMANTIC_RANGEDOPPLER][ARRAY_SEMANTIC_RANGEDOPPLERPOWER_4D])[0]
        elif ARRAY_SEMANTIC_RANGEDOPPLERPOWER_IQ_4D in frame[SIGNAL_SEMANTIC_RANGEDOPPLER]:
            data = np.asarray(frame[SIGNAL_SEMANTIC_RANGEDOPPLER][ARRAY_SEMANTIC_RANGEDOPPLERPOWER_IQ_4D])[0]
        else:
            raise RuntimeError("There is no data in the RD frame.")

        self.rd_beam_helper.update(data.shape)

        return (data, seq_num, timestamp, self.rd_beam_helper)


class RDBeamformingCallback(ProcessCallbackRunner):
    adapter_class = X7RangeDopplerBeamformingAdapter
