# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
Generic two-process runner for the callback variant of a demo.

The PySignalFlow flow runs in a separate process (callback_flowproc.py) and
streams the tapped output to the user's process over shared memory. A reader
thread in the user's process picks the data up and calls the user callback.
If the callback falls behind in live mode, frames are dropped at
the shared-memory ring buffer instead (the flow process prints when that
happens); in playback mode fileSource is stalled so no frames are lost.

The demo-specific part is the family's DemoAdapter (NoveldaUtils/demo_adapter.py) -
the same class the plot runner uses, so parameters are built identically.
"""

from __future__ import annotations

import inspect
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from NoveldaUtils.demo_adapter import VARIANT_CALLBACK, DemoAdapter, load_preset
from NoveldaUtils.local_settings import setup_sdk_environment
from NoveldaUtils.preset_source import PresetError
from NoveldaUtils.sharedmem_handler import SharedMemOwner

FLOWPROC_SCRIPT = Path(__file__).resolve().parent / "callback_flowproc.py"

# exit code of the flow process when it can't run the preset, it has printed why
PRESET_ERROR_EXIT = 64


class FlowProcessPresetError(PresetError):
    """The flow process could not run the preset, for example a missing playback file or
    firmware. The flow process has printed the reason."""


class ProcessCallbackRunner:
    """
    User-process side. Bind a demo either by subclassing with adapter_class
    set (the demo families do this) or by passing the adapter class to the
    constructor.

    Pass dev_mode=True to run_with_callback_preset()/start() to run via
    Demos/DemoPresets.json (JSONPresetRunner) instead of loading the .sfl from
    the demo's local Flows dir.
    """

    adapter_class: type[DemoAdapter] = None

    def __init__(self, adapter_class: type[DemoAdapter] = None):
        if adapter_class is not None:
            self.adapter_class = adapter_class
        if self.adapter_class is None:
            raise ValueError("ProcessCallbackRunner needs an adapter class")

        self._callback_func = None
        self._json_preset = None
        self._stp: dict = None  # preset dict, loaded in start()

        # ring-buffer sizing, set per-run in start() from the adapter
        self._shm_block_size = 0
        self._shm_num_blocks = 0

        self._sharedmem_owner: SharedMemOwner = None
        self._flow_process: subprocess.Popen = None

        self._reader_thread: threading.Thread = None
        self._stop_requested = threading.Event()
        self._reader_done = threading.Event()
        self._callback_error = None

    def run_with_callback_preset(self, callback_func, preset_json_path, dev_mode=False):
        """Start the flow process and block until the flow finishes, the
        callback returns False, or Ctrl+C. A preset the demo can't run ends the
        program with the reason, as in the plot demos."""
        try:
            self.start(callback_func, preset_json_path, dev_mode)
        except PresetError as e:
            sys.exit(f"Can't run the preset {Path(preset_json_path).name}: {e}")
        try:
            self.wait()
        except KeyboardInterrupt:
            self.stop()
        except FlowProcessPresetError:
            # the flow process has printed the reason
            sys.exit(1)

    def start(self, callback_func, preset_json_path, dev_mode=False):
        """Start the flow process and the callback reader thread, then return.
        The callback is invoked from the reader thread on every new output."""

        adapter_file = Path(inspect.getfile(self.adapter_class)).resolve()

        module_name = self.adapter_class.__module__
        if module_name == "__main__":
            raise RuntimeError(
                "The adapter class must be defined in an importable module, "
                "not in the script being run")

        self._callback_func = callback_func
        self._json_preset = preset_json_path
        self._stop_requested.clear()
        self._reader_done.clear()
        self._callback_error = None

        self._stp, preset_fp = load_preset(preset_json_path)
        self._stp = self.adapter_class.prepare_preset(self._stp, preset_fp, VARIANT_CALLBACK)
        # a preset without a source the demo has a callback flow for raises PresetError here,
        # before the flow process starts
        self.adapter_class(dict(self._stp), VARIANT_CALLBACK).flow_name()
        self._shm_block_size, self._shm_num_blocks = \
            self.adapter_class.get_sharedmem_info(self._stp)

        self._sharedmem_owner = SharedMemOwner(self._shm_block_size, self._shm_num_blocks)

        # the flow process imports PySignalFlow and inherits PATH and PYTHONPATH from this
        setup_sdk_environment()

        # stdout/stderr inherited so the flow process prints into this console
        self._flow_process = subprocess.Popen([
            sys.executable,
            str(FLOWPROC_SCRIPT),
            self._sharedmem_owner.name,
            f"{self._shm_block_size}",
            f"{self._shm_num_blocks}",
            str(adapter_file.parent),
            module_name,
            self.adapter_class.__name__,
            preset_fp,
            "1" if dev_mode else "0",
            f"{os.getpid()}",
        ])

        self._reader_thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._reader_thread.start()

    def _publish_params(self, params: dict) -> bool:
        """Internal, not part of the demo API. Queues a parameter update for the running flow
        of a demo whose adapter sets backchannel_param_section. Returns False if the update
        could not be queued."""
        if self._sharedmem_owner is None:
            return False
        return self._sharedmem_owner.send_data(params)

    def is_running(self) -> bool:
        """True while the flow is still streaming.

        Turns False once the reader loop has ended - because the flow
        finished, the callback returned False, the flow process died, or
        stop() was called. Lets a caller poll for its own stop condition
        (a keypress, a timer, a GUI event) instead of blocking in wait().
        """
        return self._flow_process is not None and not self._reader_done.is_set()

    def wait(self):
        """Block until the flow has finished and everything is cleaned up."""
        self._reader_done.wait()

        try:
            returncode = self._flow_process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self._flow_process.kill()
            returncode = None

        self._cleanup()

        if self._callback_error is not None:
            raise self._callback_error
        if returncode == PRESET_ERROR_EXIT:
            raise FlowProcessPresetError("The flow process could not run the preset, see its message above.")
        if returncode not in (0, None) and not self._stop_requested.is_set():
            # Windows crash codes are easier to look up in hex, e.g. 0xC0000409
            code = f"{returncode} (0x{returncode:08X})" if returncode > 255 else f"{returncode}"
            raise RuntimeError(f"Flow process exited with code {code}")

    def stop(self):
        """Ask the flow process to stop, then wait for shutdown."""
        self._stop_requested.set()
        if self._sharedmem_owner is not None:
            self._sharedmem_owner.signal_kill()
        self.wait()

    def _reader_loop(self):
        try:
            self._reader_loop_inner()
        finally:
            self._reader_done.set()

    def _reader_loop_inner(self):
        owner = self._sharedmem_owner

        while not self._stop_requested.is_set():
            if owner.check_data_ready():
                payload = owner.read_objdata()
                try:
                    keep_going = self._callback_func(*payload)
                except Exception as e:
                    self._callback_error = e
                    owner.signal_kill()
                    break
                if keep_going is False:
                    owner.signal_kill()
                    break
            elif owner.check_kill_signal():
                # flow process is done (end of data / playback finished)
                break
            elif self._flow_process.poll() is not None:
                # flow process died without signalling
                break
            else:
                time.sleep(0.001)

    def _cleanup(self):
        if self._sharedmem_owner is not None:
            self._sharedmem_owner.cleanup()
            self._sharedmem_owner = None
