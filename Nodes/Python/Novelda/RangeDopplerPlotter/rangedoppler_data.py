# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from dataclasses import dataclass, field
import numpy as np


@dataclass
class RDRawSetup:
    num_tx_channels : int
    num_rx_channels : int
    num_bins_range  : int
    num_bins_doppler: int
    fps             : int
    fft_size        : int
    range_offset    : float
    bin_length      : float
    zlim_vec        : np.ndarray[float, 2]
    convert2pwr     : bool

@dataclass
class RDRawPlotData:
    RDRawSetup: RDRawSetup
    rd_dict_data   : dict[tuple[int, int], np.ndarray] # for tx0rx0, (0,0) : dataArray
    trx_mask  : np.ndarray
    timestamp : float
    seq_num   : int

@dataclass
class RangeDopplerParams:
    FPS               : float      = 1.0
    FFTSize           : int        = None
    RangeOffset       : float      = None
    BinLength         : float      = None
    Convert2Pwr       : bool       = True
    NumFramesInPD     : int        = 0
    FramesBetweenPD   : int        = 0
    MaxBufferedFrames : int        = -1
    enableDCRemoval   : bool       = False
    IsLive            : bool       = True
    ModuleType        : str        = "X7"
    default_start_range: float     = 0.4

    # RadarSource parameters for the info box, None if not in the flow
    PulsePeriod       : int        = None
    MframesPerPulse   : int        = None
    PulsesPerIteration: int        = None
    TxPower           : int        = None
    IterationsPerFrame: int        = None

    ZLimVec           : np.ndarray = field(default_factory=lambda: np.array([-70.0, 10.0]))
    XLimVec           : np.ndarray = None
    YLimVec           : np.ndarray = None

    VideoFilePath     : str        = ""
    VideoSyncPath     : str        = ""
    # the CameraDelay_ms the video of a recording was recorded with, only shown
    VideoCameraDelay_ms     : int        = None

    GraphicsUpdateFreq: int        = 25
