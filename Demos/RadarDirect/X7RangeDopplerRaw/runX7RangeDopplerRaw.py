# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from pathlib import Path
import sys

from NoveldaUtils.demo_adapter import DemoAdapter
from NoveldaUtils.generic_preset_runner import run_plot_demo
from NoveldaUtils.misc import rd_maps_shm_block_size

HERE = Path(__file__).resolve().parent


class X7RangeDopplerRawAdapter(DemoAdapter):
    demo_name = "X7 Range-Doppler Raw"

    plot_flows = {
        "live": "LiveHostPlot_X7RangeDopplerRaw_Python",
        "playback": "PlaybackHostPlot_X7RangeDopplerRaw_Python",
    }

    # RangeDopplerPlotter reads the video of a "RecordVideo" recording from this section
    video_param_section = "RDPlottingParameters"

    def apply_params(self, pm):
        pm["RDPlottingParameters"]["IsLive"] = "true" if self.islive else "false"

        self.parse_common_params(pm)

    @staticmethod
    def get_sharedmem_info(stp: dict) -> tuple[int, int]:
        # the blocks of the RangeDopplerPlotter node: one map per TX entry and RX channel,
        # 2 RX channels (the X7 maximum) as the masks aren't parsed here
        fft_size = int(stp.get("RangeDopplerRawChannels", {}).get("FFTSize", 512))
        tx_seq = stp.get("RadarSource", {}).get("TxChannelSequence", "{0, 1}")
        num_tx_entries = len([tx for tx in tx_seq.strip("{} ").split(",") if tx.strip()])

        return rd_maps_shm_block_size(num_tx_entries * 2, fft_size), 30


def run_with_setup(setup_json: str, dev_mode: bool = False):
    run_plot_demo(X7RangeDopplerRawAdapter, setup_json, dev_mode=dev_mode,
                  demo_dir=HERE)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python runX7RangeDopplerRaw.py <path-to-setup.json>")
        sys.exit(1)
    run_with_setup(str(Path(sys.argv[1]).resolve()))
