# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from dataclasses import dataclass, field
import numpy as np


@dataclass
class RadarDirectBeamData:
    power_beam_data: np.ndarray
    timestamp      : float
    seq_num        : int

@dataclass
class RadarDirectBeamParams:
    FPS                    : float      = 1.0
    RangeOffset            : float      = None
    BinLength              : float      = None
    MaxBufferedFrames      : int        = -1
    enableDCRemoval        : bool       = False
    IsLive                 : bool       = True
    MframesPerPulse        : int        = 0
    DCEstimationSmoothCoeff: float      = None
    BeamSectorWidthDeg     : float      = 20.0
    default_start_range    : float      = 0.4

    # RadarSource parameters for the info box, None if not in the flow
    PulsePeriod            : int        = None
    PulsesPerIteration     : int        = None
    TxPower                : int        = None
    IterationsPerFrame     : int        = None
    TxChannelSequence      : np.ndarray = None

    azBeamAngles           : np.ndarray = field(default_factory=lambda: np.array([]))
    ThresholdAtRanges      : np.ndarray = field(default_factory=lambda: np.array([]))
    ThresholdValues        : np.ndarray = field(default_factory=lambda: np.array([]))
    RangeSlicesToPlot      : np.ndarray = field(default_factory=lambda: np.array([1.0]))
    AngleSlicesToPlot      : np.ndarray = field(default_factory=lambda: np.array([0.0]))
    ColorMapRange          : np.ndarray = field(default_factory=lambda: np.array([-60.0, 20.0]))

    RangeLimVec            : np.ndarray = None
    AngleLimVec            : np.ndarray = None
    PowerLimVec            : np.ndarray = None

    VideoFilePath          : str        = None
    VideoSyncPath          : str        = None
    # the CameraDelay_ms the video of a recording was recorded with, only shown
    VideoCameraDelay_ms          : int        = None

    GraphicsUpdateFreq     : int        = 25
