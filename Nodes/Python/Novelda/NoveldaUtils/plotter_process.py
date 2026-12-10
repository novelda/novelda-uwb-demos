# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
The node side of a plotter process: a plotter node starts the process, sends its objects to it
through shared memory and closes it. The process itself is NoveldaUtils/plot_proc_runner.py.

A plotter node is a PlotterNode:

    class XPlotter(PlotterNode):
        plotter_name = "XPlotter"                         # key of plot_proc_runner.PLOTTER_REGISTRY

        def buildup(self):
            self.start_plotter(block_size, num_blocks, self.params)

        def process(self, sf):
            if self.plotter_closed():
                return None, psf.ProcessResult.EndOfData
            self.send_data(XDataFrame(...))
            return None, psf.ProcessResult.Continue
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from NoveldaUtils.misc import stop_requested
from NoveldaUtils.sharedmem_handler import STOP, STOP_AND_CLOSE, SharedMemUser

# The plotter process prints these two lines on stderr: the name of its shared memory region,
# and START_MSG when its window is set up. stdout is left alone, so what the plotter prints
# shows up in the console of the demo.
SHM_NAME_PREFIX = "SHM_NAME:"
START_MSG = "PLOTTING_PROCESS_READY"

# a full ring is tried again every SEND_RETRY_S, close_plotter checks every CLOSE_POLL_S
SEND_RETRY_S = 0.001
CLOSE_POLL_S = 0.05


def make_plotter_process(block_size: int, num_blocks: int, plotter_name: str,
                         params_incoming: bool = True) -> tuple[SharedMemUser, subprocess.Popen]:
    """
    Start the plotter process and attach to its shared memory region, a ring of num_blocks blocks
    of block_size bytes. An object that is larger than a block can't be sent. plotter_name is a
    key of plot_proc_runner.PLOTTER_REGISTRY.

    With params_incoming the plotter waits for the parameters object before it reports ready:
    send it, then call wait_for_plotter_ready. A node that has no parameters yet passes False,
    otherwise the plotter waits forever.
    """
    plotting_process = subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve().parent / "plot_proc_runner.py"),
         f"{block_size}", f"{num_blocks}", plotter_name, "1" if params_incoming else "0"],
        stderr=subprocess.PIPE, text=True, bufsize=1)

    shm_name = _read_until(plotting_process, SHM_NAME_PREFIX, "sending its shared memory name")
    return SharedMemUser(block_size, num_blocks, shm_name=shm_name), plotting_process


def wait_for_plotter_ready(plotting_process: subprocess.Popen) -> None:
    """Wait until the window of the plotter is set up. Raises with the error output of the
    plotter when it ends before that, for example on a missing package."""
    _read_until(plotting_process, START_MSG, "it was ready")


def _read_until(plotting_process: subprocess.Popen, prefix: str, doing: str) -> str:
    """Read the stderr of the plotter up to the line that starts with prefix and return the rest
    of that line. The other lines, warnings of Qt for example, are printed."""
    captured = []
    for line in plotting_process.stderr:
        line = line.rstrip()
        if line.startswith(prefix):
            if captured:
                print("\n".join(captured), file=sys.stderr)
            return line[len(prefix):]
        if line:
            captured.append(line)

    # the pipe was closed without the line: the process has ended
    detail = "\n".join(captured) if captured else "(no output)"
    raise RuntimeError(f"The plotter process ended before {doing} (exit code {plotting_process.wait()}). "
                       f"Its error output:\n{detail}")


def send_timeout_s() -> float:
    """How long a plotter node waits for the plotter, SF_PLOT_SEND_TIMEOUT (env, seconds), default 2."""
    return float(os.environ.get("SF_PLOT_SEND_TIMEOUT", "2"))


def send_to_plotter(user: SharedMemUser, data, plotting_process: subprocess.Popen) -> bool:
    """
    Send data to the plotter process. While all blocks are full it waits, so a playback
    is held back instead of losing frames. Returns False when the plotter process has
    exited, the shared memory is gone or the plotter did not read for send_timeout_s().
    """
    if user.send_data(data):
        return True

    timeout_s = send_timeout_s()
    end = time.monotonic() + timeout_s
    while True:
        # the plotter window was closed, nothing to wait for
        if not user.check_buff_exists() or plotting_process.poll() is not None:
            return False
        if time.monotonic() > end:
            print(f"Warning: the plotter did not read data for {timeout_s:g} s, "
                  "no more data is sent to it")
            return False
        # a short sleep, a busy loop here keeps a CPU core at 100%
        time.sleep(SEND_RETRY_S)
        if user.send_data(data):
            return True


def close_plotter(user: SharedMemUser, plotting_process: subprocess.Popen) -> None:
    """
    Wait until the plotter has read all data, at most send_timeout_s(), then tell it that no
    more comes and release the shared memory. Does not wait when the plotter process has
    exited or the shared memory is already released. Safe to call more than once.

    The plotter window stays open with the frames it has, so a recording that was played to
    its end can still be looked at. When the demo launcher stopped the run, the window closes.
    """
    end = time.monotonic() + send_timeout_s()

    while (plotting_process.poll() is None and user.check_buff_exists()
           and not user.are_all_read()):
        if time.monotonic() > end:
            break
        time.sleep(CLOSE_POLL_S)

    user.signal_kill(STOP_AND_CLOSE if stop_requested() else STOP)
    user.cleanup()


class PlotterNode:
    """Base of the Python nodes that send their data to a plotter process. SignalFlow calls
    buildup, process and teardown of the node."""

    # key of plot_proc_runner.PLOTTER_REGISTRY
    plotter_name = ""

    sharedmem_user: SharedMemUser = None
    plotting_process: subprocess.Popen = None

    def start_plotter(self, block_size: int, num_blocks: int, params=None):
        """Start the plotter process, for buildup. params is the parameters object of the node,
        the plotter sets itself up from it. A node that does not have all its parameters yet
        leaves it out and sends it later with send_data, before its first data frame."""
        self.sharedmem_user, self.plotting_process = make_plotter_process(
            block_size, num_blocks, self.plotter_name, params_incoming=params is not None)
        if params is not None:
            self.send_data(params)
        wait_for_plotter_ready(self.plotting_process)

    def send_data(self, data):
        if not send_to_plotter(self.sharedmem_user, data, self.plotting_process):
            self.teardown()

    def plotter_closed(self) -> bool:
        """The plotter window was closed, process then returns EndOfData and the flow ends."""
        return self.plotting_process.poll() is not None or not self.sharedmem_user.check_buff_exists()

    def teardown(self):
        if self.sharedmem_user is not None:
            close_plotter(self.sharedmem_user, self.plotting_process)
