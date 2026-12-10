# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from dataclasses import dataclass, field
import numpy as np


@dataclass
class MultiRDSetup:
    fps             : int
    fft_size        : int
    range_offset    : float
    bin_length      : float

@dataclass
class MultiRDPlotData:
    multi_rd_setup: MultiRDSetup
    rd_data : np.ndarray
    timestamp : float
    seq_num   : int

@dataclass
class MultiRangeDopplerParams:
    FPS                  : float      = 1.0
    FFTSize              : int        = None
    RangeOffset          : float      = None
    BinLength            : float      = None
    NumFramesInPD        : int        = 0
    FramesBetweenPD      : int        = 0
    MaxBufferedFrames    : int        = -1
    enableDCRemoval      : bool       = False
    IsLive               : bool       = True
    GridColsPerRow       : int        = 2
    default_start_range  : float      = 0.4

    # RadarSource parameters for the info box, None if not in the flow
    PulsePeriod          : int        = None
    MframesPerPulse      : int        = None
    PulsesPerIteration   : int        = None
    TxPower              : int        = None
    IterationsPerFrame   : int        = None

    azBeamAngles         : np.ndarray = field(default_factory=lambda: np.array([]))
    RangeSlicesToPlot    : np.ndarray = field(default_factory=lambda: np.array([1.0]))
    DopplerSlicesToPlot  : np.ndarray = field(default_factory=lambda: np.array([0.0]))
    AngleSlicesToPlot    : np.ndarray = field(default_factory=lambda: np.array([0.0]))

    PowerLimVec          : np.ndarray = None
    RangeLimVec          : np.ndarray = None
    DopplerLimVec        : np.ndarray = None
    AngleLimVec          : np.ndarray = field(default_factory=lambda: np.array([-90.0, 90.0]))

    VideoFilePath        : str        = ""
    VideoSyncPath        : str        = ""
    # the CameraDelay_ms the video of a recording was recorded with, only shown
    VideoCameraDelay_ms        : int        = None

    GraphicsUpdateFreq   : int        = 25
