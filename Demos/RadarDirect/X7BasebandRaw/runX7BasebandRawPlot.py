# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from pathlib import Path
import sys

from NoveldaUtils.generic_preset_runner import run_plot_demo

from x7radardirect_demo import X7RadarDirectAdapter

HERE = Path(__file__).resolve().parent


def run_with_setup(setup_json: str, dev_mode: bool = False):
    run_plot_demo(X7RadarDirectAdapter, setup_json, dev_mode=dev_mode,
                  demo_dir=HERE)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        run_with_setup(str(Path(sys.argv[1]).resolve()))
    else:
        print("Usage: python runX7BasebandRawPlot.py <path-to-setup.json>")
