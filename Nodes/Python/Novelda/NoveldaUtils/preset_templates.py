# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
The JSON that the demo launcher (Demos/Launcher) and the demos write into presets. Each template
is JSON text, so it reads like a preset file, and is parsed once when the module is imported:
copy a template before you change it. Stdlib only, so the launcher can import it without the
packages of the demos.
"""

from __future__ import annotations

import json

# The keys that each "Source" of NoveldaUtils/preset_source.py needs, with the values the launcher
# writes when it switches a preset to that source. The board of "ZephyrUART" sends COBS messages
# at the baud rate of its firmware. An empty "Port" is chosen in a window when the run starts, see
# NoveldaUtils/serial_boards.py. "Playback" is not here: a preset gets it from a recording
# (misc.prep_rec_dir) or from the user, and the launcher never adds or removes PlaybackFile.
SOURCE_KEYS: dict[str, dict] = json.loads(r"""
{
    "Live" : {
        "BA22FirmwarePath" : ""
    },
    "ZephyrUART" : {
        "serialBoardComs" : {
            "Port" : "",
            "BaudRate" : "460800",
            "Framing" : "\"COBS\""
        }
    },
    "ZephyrUSB" : {
        "serialBoardComs" : {
            "Port" : ""
        }
    }
}
""")

# "Save radar data" in the launcher: a live run records the radar data into the folder
# <RecordingDirectory>/<RecordingPrefix><YYYYMMDDTHHMMSS>. The launcher writes the prefix of the
# demo, and "rec_" is the prefix of a preset without one.
RECORDING: dict = json.loads(r"""
{
    "DoRecording" : true,
    "RecordingDirectory" : "",
    "RecordingPrefix" : "rec_"
}
""")

# "Save camera video" in the launcher: a camera video next to the radar data of a recording,
# see NoveldaUtils/VidRecorder/video_recorder.py
RECORD_VIDEO: dict = json.loads(r"""
{
    "Enabled" : "true",
    "ShowCameraSetup" : "true",
    "DeviceID" : "0",
    "FrameRate" : "0.0",
    "VideoCodec" : "\"mp4v\"",
    "CameraDelay_ms" : "0",
    "ShowLiveVideo" : "true"
}
""")

# The ULPP on host demo (Demos/ULPP/ULPPOnHost) records the raw radar data always with this
# radar configuration, whatever the preset has. Its playback adapter builds the data of the two
# ULPP modes from it, so the limits of the playback come from these values.
ULPP_ONHOST_RECORDING: dict = json.loads(r"""
{
    "RadarSource" : {
        "FPS" : "32.0",
        "DoRadarConfig" : "true",
        "Mode" : "\"LowPower\"_ID32",
        "MframesPerPulse" : "6",
        "PulsePeriod" : "6",
        "PulsesPerIteration" : "1540",
        "IterationsPerFrame" : "130",
        "TxPower" : "3",
        "Ilo5xMode" : "0",
        "InterleavedFrames" : "0",
        "TxChannelSequence" : "{0u16, 1u16}",
        "RxMaskSequence" : "{3u16, 3u16}",
        "SystemClockSource" : "1",
        "RxWait" : "3u32"
    }
}
""")

# The largest settings of a ULPP mode that ULPP on host can make from such a recording, as
# ULPP_Total_Playback_Adapter in SignalFlow checks them: FPS and MframesPerPulse up to those of the
# recording, and PulsesPerIteration x IterationsPerFrame up to a tenth of the recording's.
_REC_RADAR = ULPP_ONHOST_RECORDING["RadarSource"]
ULPP_ONHOST_MAX_FPS = float(_REC_RADAR["FPS"])
ULPP_ONHOST_MAX_MFRAMES = int(_REC_RADAR["MframesPerPulse"])
ULPP_ONHOST_MAX_PULSES = int(_REC_RADAR["PulsesPerIteration"]) * int(_REC_RADAR["IterationsPerFrame"]) // 10

# The ULPP sections of the playback preset that a ULPP on host recording saves, with the values of
# Demos/ULPP/ULPP/Presets/GenericPresets/DualMode_TriggerToPerformance.json. The values of the
# recording preset replace them, so a recording made with the GUI plays back with the parameters of
# the live run.
ULPP_ONHOST_PLAYBACK: dict = json.loads(r"""
{
    "public.Algorithm" : {
        "SecondsToWaitLeaveMode1" : "4.0",

        "MaxNumDetections" : "1",
        "SendOutputOnPresenceChangeOnly" : "false",
        "ToggleX7GPIOSignal" : "true",
        "EnableSignalFrameSending" : "true",
        "PowerModeScheme" : "1u8",
        "DebugOutput" : "true",

        "NumFastFramesOnSwitch" : "4",
        "FastFPSOnSwitch" : "32.0"
    },

    "public.Mode0" : {
        "DetectionZoneXYPoints" : "{0.0, 1.0}, {2.0, 1.0}, {2.0, -1.0}, {0.0, -1.0}",
        "ThresholdLevelAdjustment_Linear" : "1.0",
        "ConfidenceValues" : "{20, 80, 75, 25}",
        "WeightCoherentIntegration" : "0.6",
        "DCEstimationSmoothCoeff" : "0.2"
    },

    "public.Mode1" : {
        "DetectionZoneXYPoints" : "{0.0, 0.5}, {1.0, 0.5}, {1.0, -0.5}, {0.0, -0.5}",
        "ThresholdLevelAdjustment_Linear" : "1.0",
        "ConfidenceValues" : "{20, 80, 75, 25}",
        "WeightCoherentIntegration" : "0.6",
        "DCEstimationSmoothCoeff" : "0.2"
    },

    "RadarSource.Mode0" : {
        "FPS" : "2.0",
        "PulsePeriod" : "4",
        "MframesPerPulse" : "4",
        "PulsesPerIteration" : "6",
        "IterationsPerFrame" : "8",
        "TxPower" : "3"
    },

    "RadarSource.Mode1" : {
        "FPS" : "4.0",
        "PulsePeriod" : "4",
        "MframesPerPulse" : "4",
        "PulsesPerIteration" : "35",
        "IterationsPerFrame" : "58",
        "TxPower" : "3"
    },

    "ULPPPlottingParameters" : {
        "ShowFOVLines" : "true",
        "InvertedTopView" : "false",
        "TopViewMaxRange_m" : "6",

        "TimePlotsHistory" : "120",

        "RangeLimVec_Mode0" : "{}",
        "PowerLimVec_Mode0" : "{}",

        "RangeLimVec_Mode1" : "{}",
        "PowerLimVec_Mode1" : "{}",

        "DefaultMiddlePlot" : "Range",
        "MaxBufferedFrames" : "-1",

        "AccumulationWeight" : "0.0",
        "AccumulationStartRange" : "1.0"
    }
}
""")
