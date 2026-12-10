# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from dataclasses import dataclass, field
import numpy as np


@dataclass
class BasebandDataFrame:
    power_data_dict: dict[(int, int, int), np.ndarray]
    db_data_dict: dict[(int, int, int), np.ndarray]
    trx_vec: np.ndarray
    timestamp: int
    seq_num: int

@dataclass
class BasebandParams:
    FPS               : float      = 1.0
    RangeOffset       : float      = None
    BinLength         : float      = None
    MaxBufferedFrames : int        = 1000
    IsLive            : bool       = True
    PlotLinearScale   : bool       = False
    DCRemoval         : bool       = False
    ModuleType        : str        = "X7"
    default_start_range: float     = 0.4

    # RadarSource parameters for the info box, None if not in the flow
    PulsePeriod       : int        = None
    MframesPerPulse   : int        = None
    PulsesPerIteration: int        = None
    TxPower           : int        = None
    IterationsPerFrame: int        = None
    TxChannelSequence : np.ndarray = None

    XLimVec           : np.ndarray = None
    YLimVec           : np.ndarray = field(default_factory=lambda: np.array([-70.0, 40.0]))

    GraphicsUpdateFreq: int = 40

    VideoFilePath     : str        = None
    VideoSyncPath     : str        = None
    # the CameraDelay_ms the video of a recording was recorded with, only shown
    VideoCameraDelay_ms     : int        = None
