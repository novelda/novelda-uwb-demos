# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
Generic flow-process entry point for the callback demos.

Runs the PySignalFlow flow in its own process and streams the tapped output to
the user's process over shared memory, so a slow user callback can never stall
the flow (and with it the radar readout). The demo-specific part is the
family's DemoAdapter subclass imported from the demo's folder - the same class
the plot runner uses.

Launched by NoveldaUtils/callback_runner.py - not meant to be run by hand.
argv: <shm_name> <block_size> <num_blocks> <demo_dir> <adapter_module>
      <adapter_class> <preset_json_path> <dev_mode 0|1> <parent_pid>
"""

from pathlib import Path
import importlib
import signal
import sys
import time

import psutil

from NoveldaUtils.callback_runner import PRESET_ERROR_EXIT
from NoveldaUtils.demo_adapter import (BACKCHANNEL_PARAM_NAME, VARIANT_CALLBACK,
                                find_demo_presets_file, load_preset)
from NoveldaUtils.misc import remove_unused_rec_dir
from NoveldaUtils.preset_source import PresetError
from NoveldaUtils.serial_boards import PortChoiceCancelled
from NoveldaUtils.sharedmem_handler import SharedMemUser

PARENT_POLL_PERIOD = 1.0  # seconds between parent-liveness checks


class CallbackFlowProc:

    def __init__(self, adapter_class, sharedmem_user: SharedMemUser,
                 parent_pid: int):
        self.adapter_class = adapter_class
        self.adapter = None  # built in run() once the preset dict is loaded
        self.sharedmem_user = sharedmem_user
        self.parent_pid = parent_pid
        self.islive = True
        self._last_parent_check = time.time()
        # the user's process stopped reading: it asked for the stop, or it ended
        self.reader_gone = False

    def _parent_alive(self):
        # throttled so we don't do a pid lookup on every frame
        now = time.time()
        if now - self._last_parent_check < PARENT_POLL_PERIOD:
            return True
        self._last_parent_check = now
        alive = psutil.pid_exists(self.parent_pid)
        if not alive:
            self.reader_gone = True
        return alive

    def _stop_requested(self) -> bool:
        """True when the user's process asked for the stop or has ended."""
        if self.sharedmem_user.check_kill_signal():
            self.reader_gone = True
        return self.reader_gone or not self._parent_alive()

    def run(self, demo_dir: Path, preset_json_path: str, dev_mode: bool):
        from NoveldaUtils.param_maker import ParamMaker

        stp, stp_fp = load_preset(preset_json_path)
        stp = self.adapter_class.prepare_preset(stp, stp_fp, VARIANT_CALLBACK)

        self.adapter = self.adapter_class(stp, VARIANT_CALLBACK)
        self.adapter.stp_path = stp_fp
        self.islive = self.adapter.islive

        pm = ParamMaker()
        try:
            self.adapter.apply_params(pm)
        except PortChoiceCancelled as e:
            # teardown() tells the user's process that the flow is done
            print(e)
            return

        # hand the param node the shared region's name so it can read the
        # parameter updates the user process publishes on the down-channel
        bc_section = self.adapter.backchannel_param_section
        if bc_section:
            pm[bc_section][BACKCHANNEL_PARAM_NAME] = f"\"{self.sharedmem_user.name}\""

        print(f"Running {self.adapter.demo_name} with preset: ", preset_json_path)

        if dev_mode:
            from NoveldaUtils.JSONPresetRunner import JSONPresetRunner
            runner = JSONPresetRunner(str(find_demo_presets_file(demo_dir)))
            runner.run_preset_with_set_params(
                self.adapter.flow_name(),
                set_params_list=pm.get_as_list_of_strings(),
                callback=self._tapout_func,
                cancel_func=self._cancel_requested
            )
        else:
            import PySignalFlow as psf
            flow = psf.Flow()
            flow_fp = demo_dir / "Flows" / f"{self.adapter.flow_name()}.sfl"
            flow.load(str(flow_fp))
            flow.set_output_tap(self._tapout_func)
            # in short strings, as the dev flows: the X7 doesn't answer a long parameter set
            for par_str in pm.get_as_list_of_strings():
                flow.set_parameters(parameter_string=par_str)
            flow.run(cancel_func=self._cancel_requested)

    # Value _cancel_requested() returns to abort the flow. The C API enumerates
    # SF_RUNSTATE_RUN = 0 / SF_RUNSTATE_CANCEL = 1, so True should mean cancel.
    # If a run aborts immediately instead of streaming, the Python binding uses
    # the opposite convention - then set CANCEL_RETURNS = False.
    CANCEL_RETURNS = True

    def _cancel_requested(self) -> bool:
        """Polled by SignalFlow itself between processing rounds, at most
        BreakTimeout_ms apart. This is the only stop path for flows that set
        "DisableTapOutput": their tap never fires, so _tapout_func below never
        gets to see the kill signal.
        """
        return self.CANCEL_RETURNS if self._stop_requested() else not self.CANCEL_RETURNS

    def _tapout_func(self, node_key, frame):

        if self._stop_requested():
            return False

        payload = self.adapter.extract(node_key, frame)

        if payload is None:
            return True

        if self.islive:
            # never stall live data: if the user callback can't keep up and all
            # blocks are full, drop the frame (and say so)
            self.sharedmem_user.send_data(payload, on_not_available="print")
        else:
            # playback: stall fileSource instead of losing frames
            while not self.sharedmem_user.send_data(payload):
                if self._stop_requested():
                    return False
                time.sleep(0.001)

        return True

    def teardown(self):
        # the flow ended by itself: let the user's process read what is still buffered, then
        # tell it the flow is done. After a stop nobody reads the rest.
        max_wait = 5
        now = time.time()
        while not self.sharedmem_user.are_all_read() and not self._stop_requested():
            time.sleep(0.01)
            if time.time() - now > max_wait:
                break

        self.sharedmem_user.signal_kill()
        self.sharedmem_user.cleanup()


def main():
    shm_name = sys.argv[1]
    block_size = int(sys.argv[2])
    num_blocks = int(sys.argv[3])
    demo_dir = Path(sys.argv[4])
    adapter_module = sys.argv[5]
    adapter_class = sys.argv[6]
    preset_json_path = sys.argv[7]
    dev_mode = sys.argv[8] == "1"
    parent_pid = int(sys.argv[9])

    # Ctrl+C in the console reaches this process too. The user's process stops the flow
    # through the shared memory, so this process doesn't stop in the middle of a node.
    signal.signal(signal.SIGINT, signal.SIG_IGN)

    sys.path.insert(0, str(demo_dir))
    adapter_cls = getattr(importlib.import_module(adapter_module), adapter_class)

    sharedmem_user = SharedMemUser(block_size, num_blocks, shm_name=shm_name)

    flowproc = CallbackFlowProc(adapter_cls, sharedmem_user, parent_pid)
    exit_code = 0
    try:
        flowproc.run(demo_dir, preset_json_path, dev_mode)
    except PresetError as e:
        print(f"Can't run the preset {Path(preset_json_path).name}: {e}", file=sys.stderr, flush=True)
        exit_code = PRESET_ERROR_EXIT
    finally:
        flowproc.teardown()

        # a run that recorded no radar data, e.g. it stopped with an error before the
        # first radar frame, leaves no recording folder behind
        if flowproc.adapter is not None and flowproc.adapter.rec_fp is not None:
            remove_unused_rec_dir(flowproc.adapter.rec_fp)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
