# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
ULPPParamNode: the node the ULPP callback demos tap. In Demos/ULPP/ULPP (ULPP on the chip)
serviceSource or fileSource sends the ULPP output to this node. In Demos/ULPP/ULPPOnHost
the ULPP_Total node on the host does.

  - Forwards the ULPP output (signal human_presence, production or debug arrays) with the
    sequence number, timestamp and tag. The tag is the mode: 0 for Mode0, 1 for Mode1.
  - Adds the signal ULPPParameters to the first output frame. Per mode: 1D / 2D, number of
    Rx and Tx channels, FPS (sections RadarSource.Mode0 and RadarSource.Mode1) and the noise floor.
  - The noise floor comes in the state changes of the first frame. A later frame with new noise
    floors gets ULPPParameters again.
  - Publishes the parameter dicts the user process sends with the internal
    ProcessCallbackRunner._publish_params into the flow. Only on the host, serviceSource does not forward published parameters to the X7.
"""

from __future__ import annotations

import numpy as np

import PySignalFlow as psf

from ULPPPlotter.ulpp_data import RadarSourceParams
from NoveldaUtils.demo_adapter import BACKCHANNEL_PARAM_NAME
from NoveldaUtils.semantics import *
from NoveldaUtils.sharedmem_handler import SharedMemUser

# index = mode
MODE_SUFFIXES = ("_Mode0", "_Mode1")

NOISE_FLOOR_SECTION = "PlotHumanPresence2D"

# arrays of the human_presence signal that are forwarded
FORWARDED_ARRAYS = (
    ARRAY_SEMANTIC_ULPP_SIMPLE_OUT,
    ARRAY_SEMANTIC_ULPP_DETECTIONS,
    ARRAY_SEMANTIC_ULPP_ZONE_DATA,
    ARRAY_SEMANTIC_ULPP_1D_DATA,
    ARRAY_SEMANTIC_POWER_PER_BIN,
)

class ULPPParamNode:
    def __init__(self, *_):

        self.sent_parameters = False
        self.configs = [RadarSourceParams() for _ in MODE_SUFFIXES]
        self.noise_floors = np.full(len(MODE_SUFFIXES), np.nan, dtype=np.float32)

        # user-process parameter backchannel, attached in process() once the
        # ParamBackchannelShm parameter has arrived
        self._backchannel_name = None
        self._backchannel: SharedMemUser = None

    def set_parameters(self, context, params, sections):
        for section in sections:
            if section not in params:
                continue
            curr_sec = params[section]

            if BACKCHANNEL_PARAM_NAME in curr_sec:
                self._backchannel_name = str(curr_sec[BACKCHANNEL_PARAM_NAME].values[0])

            for cfg, suffix in zip(self.configs, MODE_SUFFIXES):

                if f"FPS{suffix}" in curr_sec:
                    cfg.FPS = float(np.array(curr_sec[f"FPS{suffix}"]).ravel()[0])
                if f"TxChannelSequence{suffix}" in curr_sec:
                    cfg.TxChannelSequence = np.array(curr_sec[f"TxChannelSequence{suffix}"]).ravel().astype(int).tolist()
                if f"RxMaskSequence{suffix}" in curr_sec:
                    cfg.RxMaskSequence = np.array(curr_sec[f"RxMaskSequence{suffix}"]).ravel().astype(int).tolist()

                # 1D if the RxMaskSequence uses one Rx channel, the same rule as the ULPPPlotter
                cfg.calc_is_1d_from_rx_masks()

    def buildup(self):
        pass

    def teardown(self):
        if self._backchannel is not None:
            self._backchannel.cleanup()
            self._backchannel = None

    def publish_backchannel_params(self):
        """Publish the parameter dicts the user process queued with ProcessCallbackRunner._publish_params."""
        if self._backchannel is None:
            if not self._backchannel_name:
                return
            try:
                # the parameter dicts are in the fixed size down-channel, the name is enough
                self._backchannel = SharedMemUser(shm_name=self._backchannel_name)
            except Exception as e:
                print(f"ULPPParamNode: could not attach param backchannel: {e}")
                self._backchannel_name = None
                return

        while self._backchannel.check_data_ready():
            self.publish_parameters(self._backchannel.read_objdata())

    def parameter_arrays(self) -> dict:

        def num_tx(cfg: RadarSourceParams) -> int:
            if not cfg.TxChannelSequence:
                return -1
            return len(set(cfg.TxChannelSequence))

        return {
            ARRSEM_ULPP_MODE_IS_1D: np.array([-1 if cfg.is_1d is None else int(cfg.is_1d) for cfg in self.configs], dtype=np.int32),
            ARRSEM_ULPP_NUM_RX: np.array([-1 if cfg.num_rx_channels is None else cfg.num_rx_channels for cfg in self.configs], dtype=np.int32),
            ARRSEM_ULPP_NUM_TX: np.array([num_tx(cfg) for cfg in self.configs], dtype=np.int32),
            ARRSEM_ULPP_FPS: np.array([cfg.FPS for cfg in self.configs], dtype=np.float32),
            ARRSEM_ULPP_NOISE_FLOOR: self.noise_floors.copy(),
        }

    def read_noise_floors(self, frame) -> bool:
        """True if the frame brings noise floors that differ from the ones we have."""

        state_changes = getattr(frame, "state_changes", None)
        if not state_changes or NOISE_FLOOR_SECTION not in state_changes:
            return False

        noise_params = state_changes[NOISE_FLOOR_SECTION]
        changed = False

        for mode in range(len(MODE_SUFFIXES)):
            name = f"NoiseFloorMode{mode}"
            if name not in noise_params:
                continue
            value = np.float32(np.array(noise_params[name]).ravel()[0])
            if value != self.noise_floors[mode]:
                self.noise_floors[mode] = value
                changed = True

        return changed

    def process(self, sf):

        self.publish_backchannel_params()

        out = None
        send_parameters = not self.sent_parameters

        for i in range(len(sf)):
            frame = sf[i]

            if "flow" in frame and "profiling_stats" in frame:
                continue

            if self.read_noise_floors(frame):
                send_parameters = True

            if SIGNAL_SEMANTIC_HUMAN_PRESENCE not in frame:
                continue

            sig = frame[SIGNAL_SEMANTIC_HUMAN_PRESENCE]

            out = {
                "timestamp": int(frame.timestamp),
                "sequence_number": int(frame.sequence_number),
                "tag": int(frame.tag) if frame.tag is not None else 0,
                "state_changes": [],
                "signals": {
                    SIGNAL_SEMANTIC_HUMAN_PRESENCE: {
                        arrsem: np.ascontiguousarray(np.array(sig[arrsem]))
                        for arrsem in FORWARDED_ARRAYS if arrsem in sig
                    }
                }
            }

        if out is None:
            return None, psf.ProcessResult.Continue

        if send_parameters:
            out["signals"][SIGSEM_ULPP_PARAMETERS] = self.parameter_arrays()
            self.sent_parameters = True

        return out, psf.ProcessResult.Continue
