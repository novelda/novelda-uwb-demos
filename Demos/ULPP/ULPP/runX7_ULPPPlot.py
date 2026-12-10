# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from pathlib import Path
import sys

from NoveldaUtils.generic_preset_runner import run_plot_demo

from ulpp_demo import ULPPAdapter

HERE = Path(__file__).resolve().parent


def run_with_setup(setup_json: str, dev_mode: bool = False):
    run_plot_demo(ULPPAdapter, setup_json, dev_mode=dev_mode,
                  demo_dir=HERE)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python runX7_ULPPPlot.py <path-to-setup.json>")
        sys.exit(1)
    run_with_setup(str(Path(sys.argv[1]).resolve()))
