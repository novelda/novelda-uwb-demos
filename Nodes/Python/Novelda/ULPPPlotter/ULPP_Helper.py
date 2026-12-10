# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

import numpy as np

from NoveldaUtils.frame_time import FrameTime
from ULPPPlotter.ulpp_data import (UlppDetInx, UlppZoneInx, Ulpp1DDataInx,
                                     UlppSimpleOutputInfoInx)
from NoveldaUtils.semantics import *

class ULPPHelper:
    """
    One ULPP output frame for a callback, and the parameters of the run.

    ULPP sends one of two outputs, see is_debug_output():
      - production output: ulpp_simple_output, int16 [N, 4] STATE, X, Y, CONFIDENCE (x, y in cm)
      - debug output:      ulpp_detections float [N, 6] RANGE, ANGLERAD, X, Y, SIGNALPWR, NOISEPWR (m, rad),
                           ulpp_zone_data int16 [zones, 3] ZONE, STATE, CONFIDENCE,
                           PowerPerBin float [1, bins]

    The mode is the frame tag, the radar config index: 0 for Mode0, 1 for Mode1. The parameters
    come with the first frame from ULPPParamNode (Demos/ULPP/ULPP callback). Without them the
    parameter getters raise ValueError.

    A mode with one Rx channel (1D) only runs with hand-edited parameters. The helper still reads
    such a mode right, from ulpp_1d_data, but it has no public functions for it.
    """

    def __init__(self):
        self.timestamp_0 = None
        self.timestamp = None
        # PC time in ms or board time in µs, decided by the first frame
        self.frame_time = FrameTime()
        self.sequence_number = None
        self.mode = None

        # production output
        self.simple_vector = None

        # debug output
        self.detections = None
        self.zone_data = None
        self._data_1d = None
        self.power_per_bin = None

        # parameters, index = mode
        self._mode_is_1d = None
        self._num_rx_channels = None
        self._num_tx_channels = None
        self.fps = None
        self.noise_floor = None

    # ------------------------------------------------------------- input

    def read_frame(self, frame) -> bool:
        """Reads the parameters and the ULPP output of a tapped frame.
        False if the frame has no ULPP output."""

        if SIGSEM_ULPP_PARAMETERS in frame:
            params = frame[SIGSEM_ULPP_PARAMETERS]
            self.new_parameters(
                np.array(params[ARRSEM_ULPP_MODE_IS_1D]),
                np.array(params[ARRSEM_ULPP_NUM_RX]),
                np.array(params[ARRSEM_ULPP_NUM_TX]),
                np.array(params[ARRSEM_ULPP_FPS]),
                np.array(params[ARRSEM_ULPP_NOISE_FLOOR]),
            )

        if SIGNAL_SEMANTIC_HUMAN_PRESENCE not in frame:
            return False

        sig = frame[SIGNAL_SEMANTIC_HUMAN_PRESENCE]

        sequence_number = int(frame.sequence_number)
        timestamp = int(frame.timestamp)
        # the tag is the radar config index
        mode = int(frame.tag) if frame.tag is not None else 0

        def get_array(arrsem):
            return np.array(sig[arrsem]) if arrsem in sig else None

        if ARRAY_SEMANTIC_ULPP_SIMPLE_OUT in sig:
            self.new_ulpp_simple_data(sequence_number, timestamp, mode,
                                      get_array(ARRAY_SEMANTIC_ULPP_SIMPLE_OUT))
            return True

        if ARRAY_SEMANTIC_ULPP_DETECTIONS in sig:
            self.new_ulpp_debug_data(sequence_number, timestamp, mode,
                                     get_array(ARRAY_SEMANTIC_ULPP_DETECTIONS),
                                     get_array(ARRAY_SEMANTIC_ULPP_ZONE_DATA),
                                     get_array(ARRAY_SEMANTIC_ULPP_1D_DATA),
                                     get_array(ARRAY_SEMANTIC_POWER_PER_BIN))
            return True

        return False

    def _new_frame(self, sequence_number: int, timestamp: int, mode: int):
        self.sequence_number = sequence_number
        self.timestamp = timestamp
        self.mode = mode

        if self.timestamp_0 is None:
            self.timestamp_0 = self.timestamp
            self.frame_time.detect(timestamp)

        self.simple_vector = None
        self.detections = None
        self.zone_data = None
        self._data_1d = None
        self.power_per_bin = None

    def new_ulpp_simple_data(self, sequence_number: int, timestamp: int, mode: int,
                             simple_vector: np.ndarray):
        self._new_frame(sequence_number, timestamp, mode)
        self.simple_vector = simple_vector.ravel()

    def new_ulpp_debug_data(self, sequence_number: int, timestamp: int, mode: int,
                            detections: np.ndarray, zone_data: np.ndarray = None,
                            data_1d: np.ndarray = None, power_per_bin: np.ndarray = None):
        self._new_frame(sequence_number, timestamp, mode)
        self.detections = detections.reshape(-1, UlppDetInx.COUNT)
        if zone_data is not None:
            self.zone_data = zone_data.reshape(-1, UlppZoneInx.COUNT)
        if data_1d is not None:
            self._data_1d = data_1d.reshape(-1, Ulpp1DDataInx.COUNT)
        if power_per_bin is not None:
            self.power_per_bin = power_per_bin.ravel()

    def new_parameters(self, mode_is_1d: np.ndarray, num_rx_channels: np.ndarray,
                       num_tx_channels: np.ndarray, fps: np.ndarray, noise_floor: np.ndarray):
        """One value per mode. -1 (ints) or NaN (floats) is unknown."""
        self._mode_is_1d = mode_is_1d.ravel().astype(int)
        self._num_rx_channels = num_rx_channels.ravel().astype(int)
        self._num_tx_channels = num_tx_channels.ravel().astype(int)
        self.fps = fps.ravel().astype(float)
        self.noise_floor = noise_floor.ravel().astype(float)

    # ------------------------------------------------------- frame info

    def get_sequence_number(self) -> int:
        return self.sequence_number

    def get_timestamp(self) -> int:
        return self.timestamp

    def get_time_since_start(self) -> float:
        return self.frame_time.to_ms(self.timestamp - self.timestamp_0) / 1000.0

    def get_mode(self) -> int:
        return self.mode

    def is_debug_output(self) -> bool:
        """True if the frame holds the debug output, False if it holds the production output."""
        return self.detections is not None

    # ------------------------------------------------------- parameters

    def _get_param(self, values: np.ndarray, mode_inx: int):
        if values is None:
            raise ValueError("No ULPP parameters received, they come from ULPPParamNode")
        if mode_inx < 0 or mode_inx >= len(values):
            raise ValueError(f"No ULPP parameters for mode {mode_inx}")
        return values[mode_inx]

    def get_num_modes(self) -> int:
        return 0 if self._mode_is_1d is None else len(self._mode_is_1d)

    def _is_mode_1d(self, mode_inx: int) -> bool:
        """True only for a mode with one Rx channel, which needs hand-edited parameters."""
        if self._mode_is_1d is None or mode_inx < 0 or mode_inx >= len(self._mode_is_1d):
            return False
        return bool(self._mode_is_1d[mode_inx] > 0)

    def get_fps(self, mode_inx: int) -> float:
        return float(self._get_param(self.fps, mode_inx))

    def get_noise_floor(self, mode_inx: int) -> float:
        """Linear, None if not received. ULPP sends it in the state changes of the first frame."""
        value = float(self._get_param(self.noise_floor, mode_inx))
        return None if np.isnan(value) else value

    # ----------------------------------------- presence, both outputs

    def get_presence_state(self, target_inx: int = None) -> bool:
        """
        Production output: presence of one target, or of any target if target_inx is None.
        Debug output: presence of the frame (presence in any zone of ulpp_zone_data),
        target_inx must be None.
        """
        if not self.is_debug_output():
            if target_inx is not None:
                return bool(self._get_simple_field(target_inx, UlppSimpleOutputInfoInx.STATE_IDX))

            return any(self.get_presence_state(inx) for inx in range(self.get_num_targets()))

        self._check_no_target_inx(target_inx)

        if self._is_mode_1d(self.mode):
            return self._data_1d is not None and bool(np.any(self._data_1d[:, Ulpp1DDataInx.STATE_IDX]))

        return any(self.get_zone_state(inx) for inx in range(self.get_num_zones()))

    def get_confidence(self, target_inx: int = None) -> int:
        """
        Production output: confidence of one target, or the max of all targets if target_inx is None.
        Debug output: confidence of the frame (the max of the zones), target_inx must be None.
        """
        if not self.is_debug_output():
            if target_inx is not None:
                return int(self._get_simple_field(target_inx, UlppSimpleOutputInfoInx.CONFIDENCE_IDX))

            return max((self.get_confidence(inx) for inx in range(self.get_num_targets())),
                       default=0)

        self._check_no_target_inx(target_inx)

        if self._is_mode_1d(self.mode):
            if self._data_1d is None:
                return 0
            return int(np.max(self._data_1d[:, Ulpp1DDataInx.CONFIDENCE_IDX]))

        return max((self.get_zone_confidence(inx) for inx in range(self.get_num_zones())),
                   default=0)

    @staticmethod
    def _check_no_target_inx(target_inx: int):
        if target_inx is not None:
            raise ValueError("The debug output has no presence state or confidence per target, "
                             "use get_zone_state / get_zone_confidence")

    # ----------------------------------- targets / detections, both outputs

    def get_num_targets(self) -> int:
        """Production output: targets. Debug output: detections."""
        if self.is_debug_output():
            return int(self.detections.shape[0])
        if self.simple_vector is None:
            return 0
        return int(self.simple_vector.size // UlppSimpleOutputInfoInx.COUNT)

    def _get_simple_field(self, target_inx: int, field: UlppSimpleOutputInfoInx) -> float:
        if target_inx < 0 or target_inx >= self.get_num_targets():
            return 0.0
        return float(self.simple_vector[target_inx * UlppSimpleOutputInfoInx.COUNT + field])

    def _get_detection_field(self, target_inx: int, field: UlppDetInx) -> float:
        if target_inx < 0 or target_inx >= self.get_num_targets():
            return 0.0
        return float(self.detections[target_inx, field])

    # the production output is int16 and carries x / y in cm, the debug output is float in m
    def get_x_meters(self, target_inx: int = 0) -> float:
        if self.is_debug_output():
            return self._get_detection_field(target_inx, UlppDetInx.X_IDX)
        return self._get_simple_field(target_inx, UlppSimpleOutputInfoInx.X_IDX) / 100.0

    def get_y_meters(self, target_inx: int = 0) -> float:
        if self.is_debug_output():
            return self._get_detection_field(target_inx, UlppDetInx.Y_IDX)
        return self._get_simple_field(target_inx, UlppSimpleOutputInfoInx.Y_IDX) / 100.0

    def get_range_meters(self, target_inx: int = 0) -> float:
        if self.is_debug_output():
            return self._get_detection_field(target_inx, UlppDetInx.RANGE_IDX)
        # 1D mode reports the range in x and leaves y at 0, so this holds in both modes
        return float(np.hypot(self.get_x_meters(target_inx), self.get_y_meters(target_inx)))

    def get_angle_degrees(self, target_inx: int = 0) -> float:
        if self.is_debug_output():
            return float(np.degrees(self._get_detection_field(target_inx, UlppDetInx.ANGLERAD_IDX)))
        return float(np.degrees(np.arctan2(self.get_y_meters(target_inx),
                                           self.get_x_meters(target_inx))))

    def get_target(self, target_inx: int = 0) -> dict:
        """Production output: state, confidence and position.
        Debug output: position and the powers of one detection."""
        target = {
            "x_m"        : self.get_x_meters(target_inx),
            "y_m"        : self.get_y_meters(target_inx),
            "range_m"    : self.get_range_meters(target_inx),
            "angle_deg"  : self.get_angle_degrees(target_inx),
        }

        if self.is_debug_output():
            target["signal_power"] = self.get_signal_power(target_inx)
            target["noise_power"]  = self.get_noise_power(target_inx)
            target["snr_db"]       = self.get_snr_db(target_inx)
        else:
            target["state"]      = self.get_presence_state(target_inx)
            target["confidence"] = self.get_confidence(target_inx)

        return target

    def get_targets(self) -> list[dict]:
        return [self.get_target(inx) for inx in range(self.get_num_targets())]

    # ------------------------------------- production output only

    def get_simple_output_vector(self) -> np.ndarray:
        """Flat ulpp_simple_output, None in the debug output."""
        return self.simple_vector

    # ------------------------------------------ debug output only, None in the production output

    def get_detections(self) -> np.ndarray:
        """ulpp_detections [N, 6], columns in UlppDetInx."""
        return self.detections

    def get_zone_data(self) -> np.ndarray:
        """ulpp_zone_data [zones, 3], columns in UlppZoneInx."""
        return self.zone_data

    def get_power_per_bin(self) -> np.ndarray:
        """PowerPerBin, linear, one value per range bin."""
        return self.power_per_bin

    def get_signal_power(self, target_inx: int = 0) -> float:
        """Linear."""
        if not self.is_debug_output():
            return None
        return self._get_detection_field(target_inx, UlppDetInx.SIGNALPWR_IDX)

    def get_noise_power(self, target_inx: int = 0) -> float:
        """Linear."""
        if not self.is_debug_output():
            return None
        return self._get_detection_field(target_inx, UlppDetInx.NOISEPWR_IDX)

    def get_snr_db(self, target_inx: int = 0) -> float:
        """The same dB scale as the ULPPPlotter, 5*log10."""
        if not self.is_debug_output():
            return None
        mult = 10.0 if self._is_mode_1d(self.mode) else 5.0
        return float(mult * (np.log10(self.get_signal_power(target_inx) + 1e-16)
                             - np.log10(self.get_noise_power(target_inx) + 1e-16)))

    def get_num_zones(self) -> int:
        if self.zone_data is None:
            return 0
        return int(self.zone_data.shape[0])

    def get_zone_state(self, zone_inx: int) -> bool:
        """zone_inx is the row in ulpp_zone_data."""
        if self.zone_data is None:
            return None
        return bool(self.zone_data[zone_inx, UlppZoneInx.STATE_IDX])

    def get_zone_confidence(self, zone_inx: int) -> int:
        """zone_inx is the row in ulpp_zone_data."""
        if self.zone_data is None:
            return None
        return int(self.zone_data[zone_inx, UlppZoneInx.CONFIDENCE_IDX])
