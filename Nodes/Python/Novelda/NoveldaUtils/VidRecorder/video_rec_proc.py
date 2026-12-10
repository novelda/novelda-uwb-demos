# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
Child process that records the camera video next to a live demo run.

Runs CameraSource.sfw (one CameraSource Python node, CameraSource/CameraSource_node.py)
with PySignalFlow until the parent closes this process's stdin. The pipe also breaks
when the parent dies, so the recording never outlives the demo. A cancelled flow still
calls teardown() on CameraSource, which finalizes the video file.

Started by NoveldaUtils/VidRecorder/video_recorder.py, not meant to be run by hand.
argv: --param KEY=VALUE (repeated), values in .par syntax for [cameraSource]
"""

import argparse
import sys
from pathlib import Path

from NoveldaUtils.misc import set_windows_app_id, stdin_closed
from NoveldaUtils.param_maker import ParamMaker

HERE = Path(__file__).resolve().parent
CAMERA_FLOW = HERE / "CameraSource.sfw"
CAMERA_SECTION = "cameraSource"


def run_camera_flow(params: list[str]):
    import PySignalFlow as psf

    pm = ParamMaker()
    for kv in params:
        key, val = kv.split("=", 1)
        pm[CAMERA_SECTION][key] = val

    flow = psf.Flow()
    flow.load(str(CAMERA_FLOW))
    for par_str in pm.get_as_list_of_strings():
        flow.set_parameters(parameter_string=par_str)

    # True from the cancel function stops the flow
    flow.run(cancel_func=stdin_closed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Camera recording of a demo run, started by video_recorder.py")
    parser.add_argument("--param", action="append", default=[], metavar="KEY=VALUE",
                        help="cameraSource parameter in .par syntax, can be repeated")
    args = parser.parse_args()
    # for the camera window, which the node opens when the run has no plotter
    set_windows_app_id("Novelda.X7Demos.Camera")

    try:
        run_camera_flow(args.param)
    except Exception as e:
        # a node exception is raised after TearDown(), the files are already closed
        print(f"Video recording stopped with an error: {e}", file=sys.stderr)
        sys.exit(1)
