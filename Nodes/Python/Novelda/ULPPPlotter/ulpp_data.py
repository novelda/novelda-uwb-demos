# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

import bisect
from dataclasses import dataclass, field
from enum import IntEnum

import numpy as np

from NoveldaUtils.misc import count_max_rx_channels

# ulpp_detections, ARRAY_SEMANTIC_ULPP_DETECTIONS, type = float
class UlppDetInx(IntEnum):
    RANGE_IDX = 0
    ANGLERAD_IDX = 1
    X_IDX = 2
    Y_IDX = 3
    SIGNALPWR_IDX = 4
    NOISEPWR_IDX = 5
    COUNT = 6

# ulpp_zone_data, ARRAY_SEMANTIC_ULPP_ZONE_DATA, type = int16_t
class UlppZoneInx(IntEnum):
    ZONE_IDX = 0
    STATE_IDX = 1
    CONFIDENCE_IDX = 2
    COUNT = 3

class Ulpp1DDataInx(IntEnum):
    STATE_IDX = 0
    CONFIDENCE_IDX = 1
    COUNT = 2

# ulpp_zone_data, ARRAY_SEMANTIC_ULPP_ZONE_DATA, type = int16_t
class UlppModeInfoInx(IntEnum):
    MODE_IDX = 0
    IS_1D = 1
    MAX_ABS_NOISE = 2
    COUNT = 3


class UlppSimpleOutputInfoInx(IntEnum): # type is int16, x / y in cm (the detections above are float in m)
    STATE_IDX = 0               # 1/0 presence/no presence
    X_IDX = 1                   # we will use x as range in 1D mode,
    Y_IDX = 2                   # Y is unused in 1D, set to 0
    CONFIDENCE_IDX = 3
    COUNT = 4


# pickleable data struct for sending from node -> plotter
@dataclass
class ULPPDataFrame:
    sequence_number         : int
    timestamp               : int
    power_per_bin_lin       : np.ndarray | None
    tag                     : int = None
    max_abs_noise           : float = None
    ulpp_detections         : np.ndarray | None = None
    ulpp_zone_data          : np.ndarray | None = None
    ulpp_1d_data            : np.ndarray | None = None
    ulpp_simple_data        : np.ndarray | None = None

# per number-of-detections data, useful for plotting
class ULPPDetectionData:
    def __init__(self):
        self.valid_timestamps   : list[int]      = []  # useful timestamps, kept sorted; bisect maps sf_ts -> valid index
        self.ranges             : list[float]    = []  # from range_vec[bin_at_det]
        self.angles             : list[float]    = []  # angle in degrees, for plotting not for calculating x,y
        self.xs                 : list[float]    = []
        self.ys                 : list[float]    = []
        self.signal_powers      : list[float]    = []  # signal power at detection, perhaps unused
        self.noise_powers       : list[float]    = []  # noise power at detection, perhaps unused
        self.sig_noise_ratios   : list[float]    = []  # snr, probably the only plottet thing, we will see

    def get_inx_from_sf_ts(self, sf_ts):
        i = bisect.bisect_left(self.valid_timestamps, sf_ts)
        if i < len(self.valid_timestamps) and self.valid_timestamps[i] == sf_ts:
            return i
        return None

    def get_frame_from_sf_ts(self, sf_ts):
        """
        return None, or (self.ranges[inx], self.angles[inx], self.xs[inx], self.ys[inx], self.signal_powers[inx], self.noise_powers[inx], self.sig_noise_ratios[inx])
        """
        inx = self.get_inx_from_sf_ts(sf_ts)
        if inx is not None:
            return (self.ranges[inx], self.angles[inx], self.xs[inx], self.ys[inx], self.signal_powers[inx], self.noise_powers[inx], self.sig_noise_ratios[inx])
        else:
            return None

    def drop_old_frames(self, new_oldest_sf_ts: int):
        num_to_drop = bisect.bisect_left(self.valid_timestamps, new_oldest_sf_ts)
        if num_to_drop == 0:
            return

        del self.valid_timestamps[:num_to_drop]
        del self.ranges[:num_to_drop]
        del self.xs[:num_to_drop]
        del self.ys[:num_to_drop]
        del self.angles[:num_to_drop]
        del self.signal_powers[:num_to_drop]
        del self.noise_powers[:num_to_drop]
        del self.sig_noise_ratios[:num_to_drop]

class ULPPZoneData:
    def __init__(self, inx: int):
        self.zone_inx           = inx
        self.valid_timestamps   : list[int]      = []  # useful timestamps, kept sorted; bisect maps sf_ts -> valid index
        self.states             : list[int]      = [] # 1 / 0
        self.confidences        : list[int]      = []  

    def get_inx_from_sf_ts(self, sf_ts):
        i = bisect.bisect_left(self.valid_timestamps, sf_ts)
        if i < len(self.valid_timestamps) and self.valid_timestamps[i] == sf_ts:
            return i
        return None

    def get_frame_from_sf_ts(self, sf_ts):
        """
        return None, or (self.states[inx], self.confidences[inx])
        """
        inx = self.get_inx_from_sf_ts(sf_ts)
        if inx is not None:
            return (self.states[inx], self.confidences[inx])
        else:
            return None

    def drop_old_frames(self, new_oldest_sf_ts: int):
        num_to_drop = bisect.bisect_left(self.valid_timestamps, new_oldest_sf_ts)
        if num_to_drop == 0:
            return

        del self.valid_timestamps[:num_to_drop]
        del self.states[:num_to_drop]
        del self.confidences[:num_to_drop]

class PowerPerBinStorage:
    def __init__(self):

        # timestamp come from signalframe timestamps, stored in Pres2DPlotterStorage
        # in case this needs to be used elsewhere, heres a dummy timestamp list, can always make it reference an actual ts list and be useful
        self.timestamp = []

        # comes from the node, sent as 5*log10(...)
        self.db_ppb: list[np.ndarray] = []

        # accumulation value, new_acc_vec = acc_value*last_acc_vec + (1.0-acc_value)*incoming_ppb
        self.acc_value = 0.0
        self.acc_start_bin = 0

        # the accumulated ppb
        self.acc_db_ppb: list[np.ndarray] = []

        # (the accumulated ppb).mean()
        self.acc_db_mean: list[float] = []

        # mode of the last accumulated frame
        self.acc_mode: int = None

        # TODO: accu dets per bin !!!!!
        # self.acc_dets_per_bin: dict[int, ]

    def add_new_ppb_vec(self, incoming_ppb: np.ndarray, mode: int):
        # lets calculate the accumulated ppb instantly, probably for the best

        self.db_ppb.append(incoming_ppb)

        if self.acc_value == 0.0:
            return

        # every mode change starts a new accumulation: the modes have their own radar
        # config and 1D / 2D power scale, also when they have the same number of bins
        if not self.acc_db_ppb or mode != self.acc_mode or incoming_ppb.size != self.acc_db_ppb[-1].size:
            self.acc_db_ppb.append(incoming_ppb)
        else:
            new_acc_vec = self.acc_value * self.acc_db_ppb[-1] + (1.0 - self.acc_value) * incoming_ppb
            self.acc_db_ppb.append(new_acc_vec)

        self.acc_mode = mode
        self.acc_db_mean.append(np.mean(self.acc_db_ppb[-1][self.acc_start_bin:]))

    def drop_old_frames(self, num_to_keep: int):
        if num_to_keep >= len(self.db_ppb):
            return

        del self.db_ppb[:-num_to_keep]
        del self.acc_db_ppb[:-num_to_keep]
        del self.acc_db_mean[:-num_to_keep]

class ULPPPlotterStorage:

    def __init__(self):
        # num_zones is known at start, zone_inx starts at zero

        self.timestamps: list[int] = [] # main timestamp list, used for deciding the timeline
        self.sequence_numbers: list[int] = []
        self.ulpp_per_num_dets: list[ULPPDetectionData] = []
        self.ulpp_per_num_zones: list[ULPPZoneData]     = []
        self.is_1d: list[bool] = []
        self.modes: list[int]  = []
        # first frame of every run of constant mode, the presence plot colors these runs
        self.mode_change_timestamps: list[int] = []
        # first frame of every run of constant 1D / 2D, the top view history starts there
        self.is_1d_change_timestamps: list[int] = []
        self.max_abs_noise: list[float] = []
        self.confidences: list[float] = []
        self.algo_states: list[bool] = []

        self.ppb_storage = PowerPerBinStorage()
        self.ppb_storage.timestamp = self.timestamps
        self.received_counter = 0
        self.dropped_counter = 0
        self.first_timestamp = None

        self.drop_thresh_to_cut = 0
        self.drop_to_keep = 0

        self.mult_1d = 10
        self.mult_2d = 5

        self.mode_is_1d: dict[int, bool] = {}

    def drop_old_frames(self):

        old_len = len(self.timestamps)
        if self.drop_thresh_to_cut >= old_len:
            return 0

        del self.is_1d[:-self.drop_to_keep]
        del self.timestamps[:-self.drop_to_keep]
        del self.sequence_numbers[:-self.drop_to_keep]
        del self.modes[:-self.drop_to_keep]
        del self.max_abs_noise[:-self.drop_to_keep]
        del self.confidences[:-self.drop_to_keep]
        del self.algo_states[:-self.drop_to_keep]

        num_dropped = old_len - len(self.timestamps)
        self.dropped_counter += num_dropped

        new_oldest_sf_ts = self.timestamps[0]

        del self.mode_change_timestamps[:bisect.bisect_left(self.mode_change_timestamps, new_oldest_sf_ts)]
        del self.is_1d_change_timestamps[:bisect.bisect_left(self.is_1d_change_timestamps, new_oldest_sf_ts)]

        for per_zone in self.ulpp_per_num_zones:
            per_zone.drop_old_frames(new_oldest_sf_ts)

        for dets in self.ulpp_per_num_dets:
            dets.drop_old_frames(new_oldest_sf_ts)

        self.ppb_storage.drop_old_frames(self.drop_to_keep)

        return num_dropped

    def add_mode_changes(self, ts: int, mode: int, is_1d: bool):
        """
        Called before the frame is appended. Two 2D modes switch the mode but not 1D / 2D,
        so the two lists are kept apart.
        """

        if not self.modes or self.modes[-1] != mode:
            self.mode_change_timestamps.append(ts)

        if not self.is_1d or self.is_1d[-1] != is_1d:
            self.is_1d_change_timestamps.append(ts)

    def init_per_zone_data(self, num_zones):
        """assumes zone indices are 0, 1 ... (num_zones-1)"""
        self.ulpp_per_num_zones = [ULPPZoneData(i) for i in range(num_zones)]  # zone_inx -> data

    def add_from_ulpp_simple_output(self, data: ULPPDataFrame):

        # the tag is the radar config index, nothing else in this output points at 1D / 2D
        mode = int(data.tag) if data.tag is not None else 0
        is_1d = self.mode_is_1d[mode]

        # read before the first append, see add_from_ulpp_output
        simple_data = data.ulpp_simple_data.ravel()
        num_items = int(simple_data.size / UlppSimpleOutputInfoInx.COUNT)

        self.add_mode_changes(data.timestamp, mode, is_1d)

        self.is_1d.append(is_1d)
        self.max_abs_noise.append(0.0)  # not in the simple output
        self.timestamps.append(data.timestamp)
        self.modes.append(mode)
        self.sequence_numbers.append(data.sequence_number)
        self.received_counter += 1

        if self.first_timestamp is None:
            self.first_timestamp = data.timestamp

        while len(self.ulpp_per_num_dets) < num_items:
            self.ulpp_per_num_dets.append(ULPPDetectionData())

        # state / confidence are per frame, if several items come in then presence in any
        # of them is presence in the frame
        state      = 0.0
        confidence = 0.0

        for item_inx in range(num_items):
            offset = item_inx * UlppSimpleOutputInfoInx.COUNT

            item_state = simple_data[offset + UlppSimpleOutputInfoInx.STATE_IDX]
            if item_state:
                state = 1.0

            confidence = max(confidence, float(simple_data[offset + UlppSimpleOutputInfoInx.CONFIDENCE_IDX]))

            x = simple_data[offset + UlppSimpleOutputInfoInx.X_IDX]/100.0
            y = simple_data[offset + UlppSimpleOutputInfoInx.Y_IDX]/100.0

            # no presence and no position means there is nothing to plot for this item,
            # appending it would leave a point sitting at the origin
            if not item_state and x == 0.0 and y == 0.0:
                continue

            this_det = self.ulpp_per_num_dets[item_inx]

            this_det.valid_timestamps.append(data.timestamp)
            # 1D sends the range as x with y = 0, so both modes work out the same way
            this_det.ranges.append(float(np.hypot(x, y)))
            this_det.angles.append(float(np.degrees(np.arctan2(y, x))))
            this_det.xs.append(x)
            this_det.ys.append(y)
            # no powers in the simple output, kept at zero so the lists stay in step
            this_det.signal_powers.append(0.0)
            this_det.noise_powers.append(0.0)
            this_det.sig_noise_ratios.append(0.0)

        self.confidences.append(confidence)
        self.algo_states.append(state)

        # no per zone data either, so every drawn zone follows the state of the frame
        for this_zone in self.ulpp_per_num_zones:
            this_zone.valid_timestamps.append(data.timestamp)
            this_zone.states.append(state)
            this_zone.confidences.append(confidence)

    def add_from_ulpp_output(self, data: ULPPDataFrame):

        mode = int(data.tag)

        is_1d = self.mode_is_1d[mode]

        # everything is read and checked before the first append, a frame that raises
        # here leaves the per frame lists as they were, all with the same length
        if data.ulpp_detections is None or data.ulpp_zone_data is None or data.power_per_bin_lin is None:
            raise ValueError("ULPP plotter: frame without detections, zone data or power per bin")

        ulpp_data = data.ulpp_detections.ravel()
        num_thresh2d_items = int(ulpp_data.size / UlppDetInx.COUNT)

        zones_data = data.ulpp_zone_data.ravel()
        num_zones = int(zones_data.size / UlppZoneInx.COUNT)

        if num_zones > len(self.ulpp_per_num_zones):
            raise ValueError("ULPP plotter: frame with more zones than were set up")

        self.add_mode_changes(data.timestamp, mode, is_1d)

        self.is_1d.append(is_1d)
        self.max_abs_noise.append(data.max_abs_noise)
        self.timestamps.append(data.timestamp)
        self.modes.append(mode)
        self.sequence_numbers.append(data.sequence_number)
        self.received_counter += 1

        if self.first_timestamp is None:
            self.first_timestamp = data.timestamp

        # zone data and 1d data are kept apart, the plotted state / confidence is the
        # one of the mode we are actually in
        zone_state      = False
        zone_confidence = 0
        state_1d        = False
        confidence_1d   = 0

        # thresh2d / detection2d data
        while len(self.ulpp_per_num_dets) < num_thresh2d_items:
            self.ulpp_per_num_dets.append(ULPPDetectionData())

        mult = self.mult_1d if is_1d else self.mult_2d

        for det_num in range(num_thresh2d_items):
            offset = det_num * UlppDetInx.COUNT

            this_det = self.ulpp_per_num_dets[det_num]

            this_det.valid_timestamps.append(data.timestamp)
            this_det.ranges.append(ulpp_data[offset + UlppDetInx.RANGE_IDX])
            this_det.angles.append(np.degrees(ulpp_data[offset + UlppDetInx.ANGLERAD_IDX]))
            this_det.signal_powers.append(mult*np.log10(ulpp_data[offset + UlppDetInx.SIGNALPWR_IDX] + 1e-16))
            this_det.noise_powers.append(mult*np.log10(ulpp_data[offset + UlppDetInx.NOISEPWR_IDX]))
            this_det.xs.append(ulpp_data[offset + UlppDetInx.X_IDX])
            this_det.ys.append(ulpp_data[offset + UlppDetInx.Y_IDX])
            this_det.sig_noise_ratios.append(
                this_det.signal_powers[-1] - this_det.noise_powers[-1]
            )

        for inx in range(num_zones):
            offset = inx*UlppZoneInx.COUNT
            this_zone = self.ulpp_per_num_zones[inx]

            state = zones_data[offset + UlppZoneInx.STATE_IDX]
            if state:
                zone_state = 1.0

            this_zone.valid_timestamps.append(data.timestamp)
            this_zone.states.append(state)
            zone_confidence = zones_data[offset + UlppZoneInx.CONFIDENCE_IDX]
            this_zone.confidences.append(zone_confidence)

        # not every frame carries 1d data
        if data.ulpp_1d_data is not None:

            data_1d = data.ulpp_1d_data.ravel()
            num_1ds = int(data_1d.size / Ulpp1DDataInx.COUNT)

            for inx in range(num_1ds):
                offset = inx*Ulpp1DDataInx.COUNT

                confidence_1d = data_1d[offset + Ulpp1DDataInx.CONFIDENCE_IDX]
                if data_1d[offset + Ulpp1DDataInx.STATE_IDX]:
                    state_1d = 1.0

        self.confidences.append(confidence_1d if is_1d else zone_confidence)
        self.algo_states.append(state_1d if is_1d else zone_state)

        # power per bin data
        self.ppb_storage.add_new_ppb_vec((mult*np.log10(data.power_per_bin_lin.ravel() + 1e-16)).astype(np.float32), mode)


@dataclass
class RadarSourceParams:
    FPS                : float = 4.0
    PulsePeriod        : int   = 19
    MframesPerPulse    : int   = 12
    PulsesPerIteration : int   = 154
    IterationsPerFrame : int   = 130  # Needs to be an even number
    TxPower            : int   = 3

    TxChannelSequence : list[int] = None
    RxMaskSequence    : list[int] = None

    ThresholdLevelAdjustment_Linear: float      = 1.0

    ConfidenceValues : np.ndarray = None

    # ULPP_Total uses the trigger range if this mode is 1D and the zones if it's 2D
    TriggerRange1D             : float      = 3.0
    DetectionZoneXYPoints      : np.ndarray = None  # flat {x0, y0, x1, y1, ...}
    DetectionZoneXYIndexBuffer : np.ndarray = None  # start point of every zone

    # plotting fields
    max_abs_noise          : int        = None  # we get it on first frame of a specific config
    max_abs_noise_plotting : np.ndarray = None
    num_rx_channels        : int        = None  # from the RxMaskSequence
    is_1d                  : bool       = None
    mult                   : int        = None
    thresh_snr_plotting    : np.ndarray = None
    range_vec              : np.ndarray = None
    range_is_bins          : bool       = False  # no range per bin in the parameters, range_vec is bin numbers
    RangeLimVec          : list[float]= None
    PowerLimVec          : list[float]= None


    def calc_is_1d_from_rx_masks(self):

        if self.RxMaskSequence is None or not len(self.RxMaskSequence):
            return

        self.num_rx_channels = count_max_rx_channels(self.RxMaskSequence)
        self.is_1d = self.num_rx_channels == 1


@dataclass
class ULPPNodeParams:

      # algo params ----------
    ThrRangeVecBin                 : np.ndarray = None
    # threshold per range bin of a 1D mode and of a 2D mode, ULPP_Total uses the one of the mode's type
    ThrSNR_Power_1D                : np.ndarray = None
    ThrSNR_Power_2D                : np.ndarray = None
    Mode                           : int        = 268636066  # "LowPower"
    PowerModeScheme                : int        = 0  # 0 single, 1 dual
    ModeStartingSet                : int        = 0  # the mode single mode runs, the first one in dual mode
    SendOutputOnPresenceChangeOnly : bool       = True
    SecondsToWaitLeaveMode1        : float      = 2.0
    # -------------- algo params, the per mode ones are in the radar configs below

    AccumulationWeight    : float        = 0.0
    AccumulationStartRange: float       = None

    IsLive: bool = True

    TimePlotsHistory  : int  = 120

    TopViewMaxRange_m : float  = 6
    InvertedTopView   : bool   = False
    TopView_History_s : int    = 10
    TopView_FOVdeg    : float  = 180.0
    TopView_dFOVdeg   : float  = 180/6  # six lines in the topView plot showing angles
    TopView_dRange_m  : float  = 1      # semi circle every TopView_dRange_m meters showing range

    GraphicsUpdateFreq : int = 25       # graphics update freq
    MaxBufferedFrames  : int = -1       # -1 means a lot
    DefaultMiddlePlot  : str = "Range"
    # count where the detections are over the whole run, see detection_stats.py
    DetectionStatistics: bool = False

    VideoFilePath: str = None
    VideoSyncPath: str = None
    # the CameraDelay_ms the video of a recording was recorded with, only shown
    VideoCameraDelay_ms: int = None

    mode0_radar_config : RadarSourceParams = field(default_factory=RadarSourceParams)
    mode1_radar_config : RadarSourceParams = field(default_factory=RadarSourceParams)