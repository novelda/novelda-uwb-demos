# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

# ----- from SignalFlow/Nodes/Semantics.h ------

# the below comment disables formatting on save for ruff and black formatter
# fmt: off
ARRAY_SEMANTIC_NODE_NAME                                    = "node_name"

# Radar X4 frame
SIGNAL_SEMANTIC_RADAR_X4                                    = "radar_x4"
SIGNAL_SEMANTIC_RADAR_X4_US                                 = "radar_x4_us"
ARRAY_SEMANTIC_BBIQ_XTMIN                                   = "bbiq_xtmin"
ARRAY_SEMANTIC_BBIQ_FLOAT32                                 = "bbiq_float32"
ARRAY_SEMANTIC_BBIQ_INT32                                   = "bbiq_int32"
ARRAY_SEMANTIC_POWER_INT32                                  = "power_int32"
ARRAY_SEMANTIC_BBIQ_BYTES                                   = "bbiq_bytes"
ARRAY_SEMANTIC_BBIQ_INT16                                   = "bbiq_int16"
ARRAY_SEMANTIC_RF_FLOAT32                                   = "rf_float32"
ARRAY_SEMANTIC_RF_BYTES                                     = "rf_bytes"
ARRAY_SEMANTIC_RF_INT32                                     = "rf_int32"
ARRAY_SEMANTIC_DATA_FLOAT32                                 = "data_float32"
ARRAY_SEMANTIC_BBIQ_MULTIFRAME_FLOAT32                      = "bbiq_multiframe_float32"
ARRAY_SEMANTIC_RF_MULTIFRAME_FLOAT32                        = "rf_multiframe_float32"
ARRAY_SEMANTIC_BBIQ_AGGREGATEDFRAME_FLOAT32                 = "bbiq_aggregatedframe_float32"
ARRAY_SEMANTIC_RF_AGGREGATED_FLOAT32                        = "rf_aggregated_float32"

# Radar X7 frame
SIGNAL_SEMANTIC_RADAR_X7                                    = "radar_x7"
ARRAY_SEMANTIC_RADAR_TXMASK                                 = "radar_tx_mask"
ARRAY_SEMANTIC_RADAR_RXMASK                                 = "radar_rx_mask"
ARRAY_SEMANTIC_RADAR_TRXMASK                                = "radar_trx_mask"
ARRAY_SEMANTIC_BEAMINDEX                                    = "beamindex"

# Register Programmer (Repro) frame
SIGNAL_SEMANTIC_REPRO                                       = "repro"
ARRAY_SEMANTIC_REPRO_RAW                                    = "repro_output"
ARRAY_SEMANTIC_REPRO_REGFIELDS                              = "repro_regfields"
ARRAY_SEMANTIC_REPRO_VALUES                                 = "repro_values"

# Generic Radar Frame
SIGNAL_SEMANTIC_RADAR_FRAME                                 = SIGNAL_SEMANTIC_RADAR_X4

# FSB frame
SIGNAL_SEMANTIC_FSB                                         = "fsb"
ARRAY_SEMANTIC_RANGEBIN                                     = "rangebin_int32"
ARRAY_SEMANTIC_DC_ESTIMATE                                  = "slowtime_frame_dc_estimate"

# RD frame
SIGNAL_SEMANTIC_RANGEDOPPLER                                = "rangedoppler"
ARRAY_SEMANTIC_RANGEDOPPLERPOWER_1D                         = "rangedoppler_power_1D"
ARRAY_SEMANTIC_RANGEDOPPLERPOWER_2D                         = "rangedoppler_power_2D"
ARRAY_SEMANTIC_RANGEDOPPLERPOWER_3D                         = "rangedoppler_power_3D"
ARRAY_SEMANTIC_RANGEDOPPLERPOWER_4D                         = "rangedoppler_power_4D"
ARRAY_SEMANTIC_RANGEDOPPLERPOWER_IQ_1D                      = "rangedoppler_iq_1D"
ARRAY_SEMANTIC_RANGEDOPPLERPOWER_IQ_2D                      = "rangedoppler_iq_2D"
ARRAY_SEMANTIC_RANGEDOPPLERPOWER_IQ_3D                      = "rangedoppler_iq_3D"
ARRAY_SEMANTIC_RANGEDOPPLERPOWER_IQ_4D                      = "rangedoppler_iq_4D"
ARRAY_SEMANTIC_RANGEDOPPLER_POWER_RAWCHANNELS               = "rangedoppler_power_rawchannels"
ARRAY_SEMANTIC_RANGEDOPPLER_IQ_RAWCHANNELS                  = "rangedoppler_iq_rawchannels"
ARRAY_SEMANTIC_RANGEDOPPLER_POWER_AGGREGATED_RAWCHANNELS    = "rangedoppler_power_aggregated_rawchannels"
ARRAY_SEMANTIC_RANGEDOPPLER_IQ_AGGREGATED_RAWCHANNELS       = "rangedoppler_iq_aggregated_rawchannels"

CATEGORY_SEMANTIC_RANGEDOPPLER_FAST                         = "rangedoppler.fast"
CATEGORY_SEMANTIC_RANGEDOPPLER_SLOW                         = "rangedoppler.slow"

# Noisemap frame
SIGNAL_SEMANTIC_NOISEMAP                                    = "noisemap"
ARRAY_SEMANTIC_NOISEMAP_1D                                  = "noisemap_power_1D"
ARRAY_SEMANTIC_NOISEMAP_2D                                  = "noisemap_power_2D"
ARRAY_SEMANTIC_NOISEMAP_INITIALISED                         = "noisemap_initialised"
ARRAY_SEMANTIC_NOISEMAP_DOPPLERIDX                          = "noisemap_doppleridx"
ARRAY_SEMANTIC_NOISEMAP_NOISEFLOOR                          = "noisemap_noisefloor"

# Thresholding frame
SIGNAL_SEMANTIC_THRESHOLDING_2D                             = "thresholding2D"
ARRAY_SEMANTIC_THRESHOLDING2D_PER_RANGEBIN                  = "thresholding2D_per_rangebin"

# Cluster frame
SIGNAL_SEMANTIC_CLUSTER                                     = "cluster"
ARRAY_SEMANTIC_CLUSTER_PD0                                  = "cluster_pd0"
ARRAY_SEMANTIC_CLUSTER_PD1                                  = "cluster_pd1"
ARRAY_SEMANTIC_THRESHOLDING_PD0                             = "thresholding_pd0"
ARRAY_SEMANTIC_THRESHOLDING_PD1                             = "thresholding_pd1"
ARRAY_SEMANTIC_NOISEMAPPOWER_PD0                            = "noisemap_power_pd0"
ARRAY_SEMANTIC_NOISEMAPPOWER_PD1                            = "noisemap_power_pd1"
ARRAY_SEMANTIC_RANGEDOPPLERPOWER_PD0                        = "rangedoppler_power_pd0"
ARRAY_SEMANTIC_RANGEDOPPLERPOWER_PD1                        = "rangedoppler_power_pd1"
ARRAY_SEMANTIC_DETECTION_1D                                 = "detection_1d"
ARRAY_SEMANTIC_DETECTION_2D                                 = "detection_2d"

# HeatMap node
ARRAY_SEMANTIC_HEATMAP_BASIC                                = "heatmap_basic"

# Spatial grids
SIGNAL_SEMANTIC_SPATIAL_GRID                                = "spatial_grid"
ARRAY_SEMANTIC_RANGE_AZIMUTH_POWER_2D                       = "range_azimuth_power_2d"

# Tracker frame
SIGNAL_SEMANTIC_TRACKER                                     = "tracker"
ARRAY_SEMANTIC_MATRIXDOUBLE                                 = "matrix_double"
ARRAY_SEMANTIC_TIMESTAMP_DOUBLE                             = "timestamp_double"
ARRAY_SEMANTIC_BASIC_MATRIXFLOAT                            = "basic_matrix_float"
ARRAY_SEMANTIC_DEADTRACKID_VEC                              = "dead_track_id_vec"
ARRAY_SEMANTIC_CLASSIFIER_INFO                              = "classifier_info"

# Presence3 frame
SIGNAL_SEMANTIC_PRESENCE3                                   = "presence3"
ARRAY_SEMANTIC_PRESENCESINGLE                               = "presence_single"
ARRAY_SEMANTIC_PRESENCESINGLE_TRANSMITTER                   = "presence_single_transmitter"
ARRAY_SEMANTIC_PRESENCESINGLE_TRACKID                       = "presence_single_track_id"
ARRAY_SEMANTIC_PRESENCE_CONFIDENCE                          = "presence_confidence"

# RPMIN frame
ARRAY_SEMANTIC_RPMIN_PRESENCE                               = "rpmin_presence"
ARRAY_SEMANTIC_RPMIN_STATE                                  = "RPMinState"
ARRAY_SEMANTIC_RPMIN_STATES_UINT32                          = "StatesUint32"
ARRAY_SEMANTIC_RPMIN_STATES_FLOAT                           = "StatesFloat"

# Vitalsigns
SIGNAL_SEMANTIC_VITALSIGNS                                  = "vitalsigns"
ARRAY_SEMANTIC_BREATHINGPATTERN                             = "breathing_pattern"
ARRAY_SEMANTIC_RESPIRATION                                  = "respiration"
ARRAY_SEMANTIC_VITALSIGNS_BASIC                             = "human_vitalsigns_1d_basic"

# Parameters
PARAM_NAME_SENSOR_MODULE                                    = "SensorModule"
PARAM_NAME_NUMOFBINS                                        = "NumberOfBins"
PARAM_NAME_RANGEOFFSET                                      = "RangeOffset"
PARAM_NAME_RANGE1D                                          = "TRange_m"
PARAM_NAME_THRESH1D                                         = "TPower_dB"
PARAM_NAME_BINLENGTH                                        = "BinLength"
PARAM_NAME_DECIMFACTOR                                      = "DecimationFactor"
PARAM_NAME_SYNCPOINT_TIME                                   = "Time"
PARAM_NAME_RPMIN_STATE                                      = "state_M"
PARAM_NAME_RPMIN_INSTANCEN                                  = "instanceN"
PARAM_NAME_RPMIN_FRAMEDECIMATION                            = "DecimationFactor"
PARAM_NAME_ADDITIONAL_DOWNSCALING                           = "AdditionalDownscalingFactor"
PARAM_NAME_TRANSFORM_MODE                                   = "TransformMode"
PARAM_NAME_NUM_FRAMES_TO_DECIMATE                           = "NumFramesToDecimate"
PARAM_NAME_GET_REGS                                         = "GetRegs"
PARAM_NAME_DACRANGE                                         = "DACRange"
PARAM_NAME_ITERATIONS                                       = "Iterations"
PARAM_NAME_PULSES_PER_STEP                                  = "PulsesPerStep"
PARAM_NAME_RANGE_DECIM_FACTOR                               = "RangeDecimFactor"
PARAM_NAME_REVERSE_NORMALIZATION                            = "ReverseNormalization"
PARAM_NAME_DOWNCONVERSION                                   = "DownConversion"
PARAM_NAME_BYTES_PER_COUNTER                                = "BytesPerCounter"
PARAM_NAME_FPS                                              = "FPS"
PARAM_NAME_FRAME_AREA_OFFSET                                = "FrameAreaOffset"
PARAM_NAME_FRAME_AREA                                       = "FrameArea"
PARAM_NAME_TX_POWER                                         = "TXPower"
PARAM_NAME_PRF_DIVISOR                                      = "PRFDivisor"
PARAM_NAME_CENTER_FREQ                                      = "CenterFreq"
PARAM_NAME_SAMPLEID                                         = "SampleID"
PARAM_NAME_CHIPID                                           = "ChipID"
PARAM_NAME_OTP_VERSION                                      = "OtpVersion"
PARAM_NAME_CHIPREVISIONID                                   = "ChipRevisionID"
PARAM_NAME_FIRMWARE_VERSION                                 = "BA22_firmware_version"
PARAM_NAME_FIRMWARE_HASH                                    = "BA22_firmware_hash"
PARAM_NAME_CHANNEL_CALIBRATION_RE                           = "AmpPhase_Calib_Re"
PARAM_NAME_CHANNEL_CALIBRATION_IM                           = "AmpPhase_Calib_Im"
PARAM_NAME_FRAME_VALID_STATUS                               = "Frame_Valid_Status"

# Detector1D
ARRAY_SEMANTIC_RANGEBINS_M                                  = "Rangebins_m"
ARRAY_SEMANTIC_POWER_PER_BIN                                = "PowerPerBin"
ARRAY_SEMANTIC_THRESH_PER_BIN                               = "ThreshPerBin"

# Section
SECTION_NAME_DETECTIONZONE                                  = "DetectionZone"
SECTION_NAME_SYNCPOINT                                      = "SyncPoint"
SECTION_NAME_RPMIN_PUBLISH                                  = "RPMinPublish"
SECTION_NAME_KINECT                                         = "Kinect"
SECTION_NAME_ML_CLASSIFIER_PUBLISH                          = "MLClassifierPublish"
SECTION_NAME_ML_PRESENCE_PUBLISH                            = "MLPresencePublish"
SECTION_NAME_CHIPX4                                         = "ChipX4"
SECTION_NAME_CHIPX7                                         = "ChipX7"
SECTION_NAME_DECIMATOR                                      = "Decimator"
SECTION_SEMANTIC_SENSITIVITY_LEVEL                          = "SensitivityLevel"

# Video frame
SIGNAL_SEMANTIC_RGBVIDEO                                    = "rgb_video"
ARRAY_SEMANTIC_GRAY_MATRIX                                  = "gray_matrix"
ARRAY_SEMANTIC_RGB_MATRIX                                   = "rgb_matrix"
ARRAY_SEMANTIC_JPEG_VID                                     = "jpeg_compressed"

# PeakDetector frame
SIGNAL_SEMANTIC_PEAK                                        = "peak"
ARRAY_SEMANTIC_PEAK_POWER_DB                                = "peak_power_dB"
ARRAY_SEMANTIC_SNR_DB                                       = "snr_dB"
ARRAY_SEMANTIC_PEAK_RANGE_M                                 = "detection_range_m"
ARRAY_SEMANTIC_PEAK_FREQ_HZ                                 = "detection_freq_hz"
ARRAY_SEMANTIC_PREAK_FREQ_RPM                               = "detection_freq_rpm"

# Depth video frame
SIGNAL_SEMANTIC_DEPTHVIDEO                                  = "depth_video"
ARRAY_SEMANTIC_DEPTH_MATRIX                                 = "depth_matrix"
ARRAY_SEMANTIC_DEPTH_JPEG_VID                               = "depth_jpeg_compressed"

# Kinect arrays
SIGNAL_SEMANTIC_KINECT4                                     = "kinect4"
ARRAY_SEMANTIC_KINECT4_RGB_MATRIX                           = "kinect4_rgb_matrix"
ARRAY_SEMANTIC_KINECT4_CALLIBRATION                         = "kinect4_calibration"
ARRAY_SEMANTIC_KINECT4_RGB_COMPRESSED                       = "kinect4_rgb_jpeg_compressed"
ARRAY_SEMANTIC_KINECT4_DEPTH_MATRIX                         = "kinect4_depth_matrix"
ARRAY_SEMANTIC_KINECT4_DEPTH_BACKGROUND                     = "kinect4_depth_background"
ARRAY_SEMANTIC_KINECT4_POINTCLOUD_XTABLE                    = "kinect4_pointcloud_xtable"
ARRAY_SEMANTIC_KINECT4_POINTCLOUD_YTABLE                    = "kinect4_pointcloud_ytable"
ARRAY_SEMANTIC_KINECT4_IR_MATRIX                            = "kinect4_ir_matrix"
SIGNAL_SEMANTIC_KINECT4_IMU                                 = "kinect4_imu"
ARRAY_SEMANTIC_KINECT4_IMU_DATA                             = "kinect4_imu_data"
SIGNAL_SEMANTIC_KINECT4_POSTPROC                            = "kinect4_postproc"
ARRAY_SEMANTIC_KINECT4_POSTPROC_PRESENCE                    = "kinect4_postproc_presence"
ARRAY_SEMANTIC_KINECT4_POSTPROC_DISTANCE                    = "kinect4_postproc_distance"
SIGNAL_SEMANTIC_KINECT4_BODYTRACKING                        = "kinect4_bodytracking"
SIGNAL_SEMANTIC_KINECT4_BODYTRACKING_TRANSFORMED_JOINTS     = "kinect4_bodytracking_transformed_joints"
ARRAY_SEMANTIC_KINECT4_BODYTRACKING_BODY_IDS                = "kinect4_body_ids"

# ArUcoMarker
SIGNAL_SEMANTIC_ARUCO                                       = "aruco"
SIGNAL_SEMANTIC_ARUCO_TRANSFORMED                           = "aruco_transformed"
SIGNAL_SEMANTIC_ARUCO_BOARD_TRANSFORMATION                  = "aruco_boad_transformation"
SIGNAL_SEMANTIC_KINECT4_FILTERED_IMAGES                     = "kinect4_filtered_images"
ARRAY_SEMANTIC_ARUCO_ID_CORNERS_3D                          = "id_with_corners_3d"
ARRAY_SEMANTIC_ARUCO_BOARD_ROTATION_MATRIX                  = "aruco_boad_rotation_matrix"
ARRAY_SEMANTIC_ARUCO_BOARD_TRANSLATION_VECTOR               = "aruco_boad_translation_vector"
ARRAY_SEMANTIC_FILTERED_DEPTH_IMAGE_MAT                     = "filtered_depth_image_mat"

# NeuralNet frames
SIGNAL_SEMANTIC_NN                                          = "neuralnet"
ARRAY_SEMANTIC_BUFFER_FLOAT32                               = "buffer_float32"
ARRAY_SEMANTIC_PRE_HP_FLOAT32                               = "preprocessed_highpwr_float32"
ARRAY_SEMANTIC_PRE_LP_FLOAT32                               = "preprocessed_lowpwr_float32"
ARRAY_SEMANTIC_ML_CLASS_INT32                               = "mlclassifier_output"

# Machine Learning classification
PARAM_NAME_ML_CLASSIFICATION                                = "MLClassification"
PARAM_NAME_ML_PRESENCE_STATE                                = "MLPresenceState"

# Nodelet semantics
SIGNAL_SEMANTIC_NODELET                                     = "nodelet"
ARRAY_SEMANTIC_NODELET_PAYLOAD                              = "nodelet_payload"
ARRAY_SEMANTIC_NODELET_BBIQ                                 = "nodelet_bbiq"
ARRAY_SEMANTIC_POWER_PER_BIN_UINT32                         = "power_per_bin_uint32"
PARAM_NAME_RANGE_CM                                         = "Range_cm"
PARAM_NAME_SENSITIVITY_LEVEL                                = "SensitivityLevel"
ARRAY_SEMANTIC_RANGE_LOOKUP_TABLE                           = "range_lookup_table"
ARRAY_SEMANTIC_EFFECTIVE_RANGE                              = "effective_range"

# Simple human detection algorithms
SIGNAL_SEMANTIC_HUMAN_PRESENCE                              = "human_presence"
ARRAY_SEMANTIC_HUMAN_PRESENCE                               = "human_presence_basic"
ARRAY_SEMANTIC_DISTANCE_CLUSTER                             = "distance_cluster"
ARRAY_SEMANTIC_HUMAN_PRESENCE_2D                            = "human_presence_2d_basic"
ARRAY_SEMANTIC_HUMAN_DETECTION_2D_FLOAT32                   = "human_detection_2d_float"
ARRAY_SEMANTIC_ULPP_DETECTIONS                              = "ulpp_detections"
ARRAY_SEMANTIC_ULPP_ZONE_DATA                               = "ulpp_zone_data"
ARRAY_SEMANTIC_ULPP_MODE_INFO                               = "ulpp_mode_info"
ARRAY_SEMANTIC_ULPP_1D_DATA                                 = "ulpp_1d_data"
ARRAY_SEMANTIC_ULPP_SIMPLE_OUT                              = "ulpp_simple_output"

SIGNAL_SEMANTIC_KEEP_ALIVE                                  = "keep_alive"
ARRAY_SEMANTIC_KEEP_ALIVE                                   = "keep_alive"

# Tags
TAG_SEMANTIC_FAST                                           = "fast"
TAG_SEMANTIC_SLOW                                           = "slow"
TAG_SEMANTIC_FRONT_ROW                                      = "front_row"
TAG_SEMANTIC_BACK_ROW                                       = "back_row"

# ----- python custom ------

SIGSEM_RADAR_PARAMETERS = "RadarDirectParameters"

ARRSEM_BIN_LENGTH = "BinLength"
ARRSEM_RANGE_OFFSET = "RangeOffset"
ARRSEM_RANGE_DECIMATION = "RangeDecimation"
ARRSEM_RD_BEAM_PARAMS = "RDBFParametersVec"

ALGO_VARIANT_HASH = "AlgorithmVariantHash"

SIGSEM_X4_CALLBACK = "X4CallbackData"

ARRSEM_X4CB_HASH                = "Hash"
ARRSEM_X4CB_SENSITIVITY_LEVEL   = "SensitivityLevel"
ARRSEM_X4CB_RANGE_CM            = "Range_cm"
ARRSEM_X4CB_FIRST_RANGE_ALLOWED = "FirstRangeAllowed"
ARRSEM_X4CB_FIRST_RANGE_BIN     = "FirstRangeBin"
ARRSEM_X4CB_LAST_RANGE_ALLOWED  = "LastRangeAllowed"
ARRSEM_X4CB_RANGE_BINS          = "RangeBins"
ARRSEM_X4CB_RANGE_OFFSET_M      = "RangeOffset_m"
ARRSEM_X4CB_RANGE_BIN_LENGTH_MM = "RangeBinLength_mm"
ARRSEM_X4CB_DETECTOR_THRESHOLDS = "DetectorThresholds"
ARRSEM_X4CB_THRESHOLD_ADJUST    = "ThresholdAdjust"
ARRSEM_X4CB_FPS                 = "FPS"

# ULPPPlotter/ulpp_param_node.py -> ULPP callback, index = mode (0 for Mode0, 1 for Mode1)
SIGSEM_ULPP_PARAMETERS = "ULPPParameters"

ARRSEM_ULPP_MODE_IS_1D  = "ModeIs1D"       # int32, 1 = 1D, 0 = 2D, -1 = unknown
ARRSEM_ULPP_NUM_RX      = "NumRxChannels"  # int32, -1 = unknown
ARRSEM_ULPP_NUM_TX      = "NumTxChannels"  # int32, -1 = unknown
ARRSEM_ULPP_FPS         = "ModeFPS"        # float32
ARRSEM_ULPP_NOISE_FLOOR = "NoiseFloor"     # float32, NaN = not received

