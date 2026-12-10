# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

import sys
import numpy as np

from x7radardirect_demo import RadarDirectCallback

def example_radar_callback(trx_vec: np.ndarray, radar_data: np.ndarray, sequence_num: int,
                           timestamp: int, range_offset: float, bin_length: float):

    chipnum, txactive, rxmask = trx_vec

    # radar_data holds only the active receivers, in order.
    # rxmask 1: Rx0 only. rxmask 2: Rx1 only. rxmask 3: Rx0 and Rx1.
    active_rx = [rx for rx in (0, 1) if rxmask & (1 << rx)]

    for data_idx, rx in enumerate(active_rx):

        this_rx_data = radar_data[data_idx]  # data for receiver Rx<rx>

        print(f"Rx{rx} data shape: {this_rx_data.shape}")


    # Return True to continue processing, False to stop the flow
    return True

if __name__ == "__main__":

    if len(sys.argv) > 1:
        setup_json = sys.argv[1]

        RadarDirectCallback().run_with_callback_preset(example_radar_callback,
            setup_json)

    else:
        print("Usage: python runX7RadarDirectCallback_example.py <path-to-setup.json>")
