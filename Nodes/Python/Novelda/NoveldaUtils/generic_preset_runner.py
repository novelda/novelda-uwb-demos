# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
In-process runner for the plot variant of a demo.

Loads the setup json, builds the parameters through the family's DemoAdapter
(see NoveldaUtils/demo_adapter.py) and runs the plot flow either through
DemoPresets.json (dev_mode=True) or directly from the demo's local Flows dir
(dev_mode=False). The callback variant of the same adapter is run by
NoveldaUtils/callback_runner.py instead.

A "RecordVideo" section in the setup json records the camera in a child process
next to a live run, see NoveldaUtils/VidRecorder/video_recorder.py.
"""

import json
import os
import sys
from pathlib import Path

from NoveldaUtils.demo_adapter import (DemoAdapter, VARIANT_PLOT,
                                find_demo_presets_file, load_preset)
from NoveldaUtils.local_settings import setup_sdk_environment
from NoveldaUtils.misc import STOP_ON_STDIN_EOF_ENV, remove_unused_rec_dir, stdin_closed
from NoveldaUtils.preset_source import PresetError
from NoveldaUtils.serial_boards import PortChoiceCancelled
from NoveldaUtils.VidRecorder.video_recorder import RecordingCancelled, start_video_recording

# read by the plotter window, see NoveldaUtils/plotui/base.py, it imports Qt so it is not imported here
PLOT_INFO_ENV = "NOVELDA_PLOT_INFO"


def _cancel_func(adapter: DemoAdapter):
    """The adapter's cancel function, combined with a stdin check when the demo launcher
    started this process. None when there is nothing to check."""
    own = adapter.cancel_func
    if os.environ.get(STOP_ON_STDIN_EOF_ENV) != "1":
        return own
    if own is None:
        return stdin_closed
    return lambda: stdin_closed() or own()


def _set_plot_info(adapter: DemoAdapter, stp_fp: str):
    """The window header of the plotter shows the preset and the recording folder. The plotter
    process inherits the environment of this process, so they go to it through PLOT_INFO_ENV.
    A saved recording preset is named after its recording folder, which says more."""
    preset = Path(stp_fp)
    name = preset.stem
    if name.endswith("_preset") and preset.parent.name.endswith(name[:-len("_preset")]):
        name = preset.parent.name
    rec = Path(adapter.rec_fp).parent.name if adapter.rec_fp else ""
    os.environ[PLOT_INFO_ENV] = json.dumps({"demo": adapter.demo_name, "preset": name,
                                            "preset_path": str(preset), "recording": rec})


class GenericPresetRunner:

    def __init__(self, adapter_class: type[DemoAdapter], dev_mode: bool = False,
                 demo_dir: Path = None, output_dot_folder: str = ""):
        self.adapter_class = adapter_class
        self.dev_mode = dev_mode
        self.demo_dir = Path(demo_dir) if demo_dir is not None else None
        self.output_dot_folder = output_dot_folder

    def _resolve_demo_dir(self) -> Path:
        if self.demo_dir is not None:
            return self.demo_dir
        # default: the folder of the module that defines the adapter
        import inspect
        return Path(inspect.getfile(self.adapter_class)).resolve().parent

    def run_with_setup(self, setup_json: str):
        from NoveldaUtils.param_maker import ParamMaker

        # PySignalFlow, the plotter and the camera recording process find the SDK through this
        setup_sdk_environment()

        stp, stp_fp = load_preset(setup_json)
        stp = self.adapter_class.prepare_preset(stp, stp_fp, VARIANT_PLOT)

        adapter = self.adapter_class(stp, VARIANT_PLOT)
        adapter.stp_path = stp_fp

        pm = ParamMaker()
        video = None

        try:
            # a live run with DoRecording makes the recording folder here, and a serial run
            # without a port asks for it in a window first
            try:
                adapter.apply_params(pm)
            except PortChoiceCancelled as e:
                print(e)
                return

            print(f"Running {adapter.demo_name} with preset: ", setup_json)
            _set_plot_info(adapter, stp_fp)

            demo_dir = self._resolve_demo_dir()

            # camera recording from the preset's "RecordVideo" section, None without one
            # or when its "Enabled" is not "true".
            # It starts before the radar flow and is stopped however the flow ends.
            try:
                video = start_video_recording(adapter)
            except RecordingCancelled as e:
                print(e)
                return

            # after apply_params, some adapters set their cancel function there
            cancel_func = _cancel_func(adapter)

            if self.dev_mode:
                from NoveldaUtils.JSONPresetRunner import JSONPresetRunner
                runner = JSONPresetRunner(str(find_demo_presets_file(demo_dir)))
                runner.run_preset_with_set_params(
                    adapter.flow_name(),
                    set_params_list=pm.get_as_list_of_strings(),
                    outputDotFolder=self.output_dot_folder,
                    cancel_func=cancel_func
                )
            else:
                import PySignalFlow as psf
                flow = psf.Flow()
                flow_fp = demo_dir / "Flows" / f"{adapter.flow_name()}.sfl"
                flow.load(str(flow_fp))
                # in short strings, as the dev flows: the X7 doesn't answer a long parameter set
                for par_str in pm.get_as_list_of_strings():
                    flow.set_parameters(parameter_string=par_str)

                if cancel_func is None:
                    flow.run()
                else:
                    flow.run(cancel_func=cancel_func)
        finally:
            if video is not None:
                video.stop()

            # a run that recorded no radar data, e.g. it stopped with an error or was
            # cancelled before the first radar frame, leaves no recording folder behind
            if adapter.rec_fp is not None:
                remove_unused_rec_dir(adapter.rec_fp)


def run_plot_demo(adapter_class: type[DemoAdapter], setup_json: str,
                  dev_mode: bool = False, demo_dir: Path = None,
                  output_dot_folder: str = ""):
    """Convenience one-liner used by the demo run scripts. A preset the demo can't run ends the
    script with exit code 1 and a message about the preset, without a traceback."""
    try:
        GenericPresetRunner(adapter_class, dev_mode=dev_mode, demo_dir=demo_dir,
                            output_dot_folder=output_dot_folder).run_with_setup(setup_json)
    except PresetError as e:
        sys.exit(f"Can't run the preset {Path(setup_json).name}: {e}")
