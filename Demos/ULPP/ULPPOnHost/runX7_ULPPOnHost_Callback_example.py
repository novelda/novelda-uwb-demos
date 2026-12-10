# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

import sys
from ULPPPlotter.ULPP_Helper import ULPPHelper

from ulpp_onhost_demo import ULPPOnHostCallback

class ExampleULPPCallback:

    def __init__(self):
        self.printed_parameters = False

    def print_parameters(self, ulpp_helper: ULPPHelper):

        for mode in range(ulpp_helper.get_num_modes()):
            print(f"Mode {mode}: "
                  f"FPS: {ulpp_helper.get_fps(mode)}, "
                  f"Noise floor: {ulpp_helper.get_noise_floor(mode)}")

    def __call__(self, ulpp_helper: ULPPHelper):

        # the parameters come with the first frame
        if not self.printed_parameters:
            self.print_parameters(ulpp_helper)
            self.printed_parameters = True

        # the mode is the radar config of the frame, 0 for Mode0 and 1 for Mode1
        mode = ulpp_helper.get_mode()

        print("Seq.Num: ", ulpp_helper.get_sequence_number())
        print("Time since start: ", ulpp_helper.get_time_since_start())
        print("Mode: ", mode)

        if ulpp_helper.is_debug_output():
            # presence per detection zone, position and powers per detection
            print("Debug output")
            print("Presence State: ", ulpp_helper.get_presence_state())
            for zone_inx in range(ulpp_helper.get_num_zones()):
                print(f"Zone {zone_inx}: state {ulpp_helper.get_zone_state(zone_inx)}, "
                      f"confidence {ulpp_helper.get_zone_confidence(zone_inx)}")
            for inx in range(ulpp_helper.get_num_targets()):
                print(f"Detection {inx}: x {ulpp_helper.get_x_meters(inx):.2f} m, "
                      f"y {ulpp_helper.get_y_meters(inx):.2f} m, "
                      f"angle {ulpp_helper.get_angle_degrees(inx):.1f} deg, "
                      f"SNR {ulpp_helper.get_snr_db(inx):.1f} dB")

        else:
            # production output, presence, confidence and position per target
            print("Production output")
            print("Presence State: ", ulpp_helper.get_presence_state())
            print("Confidence: ", ulpp_helper.get_confidence())
            for inx in range(ulpp_helper.get_num_targets()):
                print(f"Target {inx}: state {ulpp_helper.get_presence_state(inx)}, "
                      f"confidence {ulpp_helper.get_confidence(inx)}, "
                      f"x {ulpp_helper.get_x_meters(inx):.2f} m, "
                      f"y {ulpp_helper.get_y_meters(inx):.2f} m")

        print(" -------------- ")

        # Return True to continue processing, False to stop the flow
        return True

if __name__ == "__main__":

    if len(sys.argv) > 1:
        setup_json = sys.argv[1]

        ULPPOnHostCallback().run_with_callback_preset(ExampleULPPCallback(),
            setup_json)

    else:
        print("Usage: python runX7_ULPPOnHost_Callback_example.py <path-to-setup.json>")
