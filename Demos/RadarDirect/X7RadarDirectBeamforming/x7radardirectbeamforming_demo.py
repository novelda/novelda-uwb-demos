# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
X7 RadarDirect beamforming demo family: preset -> parameters for both the
plot variant (runX7RadarDirectBeamforming.py) and the callback variant
(runX7BeamformingCallback_example.py via RadarDirectBeamCallback).
"""

import numpy as np

from NoveldaUtils.callback_runner import ProcessCallbackRunner
from NoveldaUtils.demo_adapter import DemoAdapter, VARIANT_PLOT
from NoveldaUtils.semantics import *


class RadarDirectBeamHelper:
    def __init__(self, range_offset: float, bin_length: float, fps: float, azimuth_angles: np.ndarray):
        self.range_offset = range_offset
        self.bin_length = bin_length
        self.fps = fps
        self.azimuth_angles = np.array(azimuth_angles, copy=True)
        self.range_vector = None

        # this will be initialised on first process call
        self.range_bins = 0

        self.initialized = False

    def update(self, rd_beams_shape: np.ndarray):
        if self.initialized:
            return

        numAngles = rd_beams_shape[0]
        if numAngles != len(self.azimuth_angles):
            raise ValueError("Azimuth angles do not match number of angles in data")

        self.range_bins = rd_beams_shape[-1]

        self.range_vector = self.range_offset + np.arange(self.range_bins) * self.bin_length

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

    def get_range_vector(self) -> np.ndarray:
        """
            Returns:
                np.ndarray: The range vector in meters for each range bin.
        """
        return self.range_vector

    def get_azimuth_angles(self) -> np.ndarray:
        """
            Returns:
                np.ndarray: The azimuth angle in degrees of each beam, the first axis of the data.
         """
        return self.azimuth_angles


# the number of azBeamAngles in Parameters/BeamForming.par, used when the preset has none
PAR_NUM_AZ_BEAM_ANGLES = 13


class X7RadarDirectBeamformingAdapter(DemoAdapter):
    demo_name = "X7 RadarDirect Beamforming"

    plot_flows = {
        "live": "LiveHostPlot_RadarDirectBeamforming_Python",
        "playback": "PlaybackHostPlot_RadarDirectBeamforming_Python",
    }
    callback_flows = {
        "live": "LiveHost_RadarDirectBeamformingCallback_Python",
        "playback": "PlaybackHost_RadarDirectBeamformingCallback_Python",
    }

    # RadarDirectBeamPlot reads the video of a "RecordVideo" recording from this section
    video_param_section = "RadarDirectBeamPlottingParameters"

    def __init__(self, stp: dict, variant: str = VARIANT_PLOT):
        super().__init__(stp, variant)
        self._rd_beam_helper: RadarDirectBeamHelper = None

    @staticmethod
    def get_sharedmem_info(stp: dict) -> tuple[int, int]:
        MAX_RANGE_BINS = 192
        MAX_AGGREGATED_FRAMES = 4
        BYTES_PER_FLOAT = 4

        angles = stp.get("BeamForming", {}).get("azBeamAngles")
        num_angles = len(angles.split(",")) if angles else PAR_NUM_AZ_BEAM_ANGLES

        return num_angles*MAX_RANGE_BINS*MAX_AGGREGATED_FRAMES*BYTES_PER_FLOAT + 100_000, 40

    def apply_params(self, pm):
        stp = self.stp

        pm["RadarDirectBeamPlottingParameters"]["IsLive"] = "true" if self.islive else "false"

        # intercept azBeamAngles and sort them
        if "BeamForming" in stp:
            if "azBeamAngles" in stp["BeamForming"]:
                asstr = stp["BeamForming"]["azBeamAngles"].strip("{} ")
                az_angles = [float(a) for a in asstr.split(",")]
                az_angles = np.sort(az_angles)
                stp["BeamForming"]["azBeamAngles"] = "{" + ", ".join([f"{a:.1f}" for a in az_angles]) + "}"

        self.parse_common_params(pm)

    def extract(self, node_key, frame):
        if self._rd_beam_helper is None:
            if SIGSEM_RADAR_PARAMETERS in frame:
                param_vec = np.array(frame[SIGSEM_RADAR_PARAMETERS][ARRSEM_RD_BEAM_PARAMS])
                self._rd_beam_helper = RadarDirectBeamHelper(
                    param_vec[0], param_vec[1], param_vec[2], param_vec[3:]
                )

        seq_num = frame.sequence_number
        timestamp = frame.timestamp

        data = np.asarray(frame[SIGNAL_SEMANTIC_RADAR_X7][ARRAY_SEMANTIC_BBIQ_MULTIFRAME_FLOAT32])[0]

        self._rd_beam_helper.update(data.shape)

        return (data, seq_num, timestamp, self._rd_beam_helper)


class RadarDirectBeamCallback(ProcessCallbackRunner):
    adapter_class = X7RadarDirectBeamformingAdapter
