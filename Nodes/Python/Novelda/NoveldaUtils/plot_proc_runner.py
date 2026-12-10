# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
The plotter process of a plotting demo. A plotter node starts it with
NoveldaUtils.plotter_process.make_plotter_process:

    python plot_proc_runner.py <block size> <number of blocks> <plotter name> <1 or 0>

The last argument is 1 when the node sends its parameters before the first data frame. This
process creates the shared memory region and prints its name for the node, makes the plotter
window, and then gives every object the node sends to the plotter.
"""

from __future__ import annotations

import importlib
import os
import sys
import time
import traceback

import NoveldaUtils.qt_misc  # the Qt library of pyqtgraph and the Qt log rules, before pyqtgraph is imported

from pyqtgraph.Qt import QtCore

from NoveldaUtils.misc import set_windows_app_id
from NoveldaUtils.sharedmem_handler import STOP_AND_CLOSE, SharedMemOwner
from NoveldaUtils.plotter_process import START_MSG, SHM_NAME_PREFIX

# plotter name (argv[3]) -> (module, class)
PLOTTER_REGISTRY: dict[str, tuple[str, str]] = {
    "BasebandPlotter":          ("BasebandPlotter.BasebandPlotter_plotter",         "BasebandPlotter"),
    "RangeDopplerPlotter":      ("RangeDopplerPlotter.RangeDopplerPlotter_plotter", "RangeDopplerPlotter"),
    "ULPPPlotter":              ("ULPPPlotter.ULPPPlotter_plotter",                 "ULPPPlotter"),
    "MultiRangeDopplerPlotter": ("MultiRangeDopplerPlotter.BeamedRD_plotter",       "MultiRangeDopplerPlotter"),
    "RadarDirectBeamPlotter":   ("RadarDirectBeamPlot.RadarDirectBeamPlot_plotter", "RadarDirectBeamPlotter"),
    "OccupancyPlotter":         ("X4.OccupancyPlotter.OccupancyPlotter_plotter",    "OccupancyPlotter"),
}

# how often the plotter looks for data while little or none comes in
IDLE_POLL_MS = 25
# the plotter reads for at most this long, then the window handles its events and draws
READ_BUDGET_S = 0.012


class DataReader:
    """Gives the objects the node sends to the plotter. The faster the data comes, the sooner it
    looks again, so a playback loads as fast as the plotter can read it. The node waits when
    the ring is full, and a fixed 25 ms between two looks would limit a playback to one ring of
    frames per look."""

    def __init__(self, sharedmem: SharedMemOwner, plotter):
        self.sharedmem = sharedmem
        self.plotter = plotter
        self.last_read = time.perf_counter()
        self.wait_ms = IDLE_POLL_MS
        self.timer = QtCore.QTimer(plotter.mainwin)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.read)
        self.timer.start(IDLE_POLL_MS)

    def read(self):
        wait_ms = IDLE_POLL_MS
        try:
            wait_ms = self._read()
        finally:
            # also after an error in the plotter, which Qt prints: the next objects are still read
            if wait_ms is not None:
                self.wait_ms = wait_ms
                self.timer.start(wait_ms)

    def _read(self) -> int | None:
        """Read what is there. Returns the time to the next look in ms, None when no more comes."""
        shm = self.sharedmem
        # the window was closed, the plotter has released the region
        if not shm.check_buff_exists():
            return None

        start = time.perf_counter()
        since_last = start - self.last_read
        self.last_read = start
        num = 0
        while shm.check_data_ready():
            self.plotter.receive_data(shm.read_objdata())
            num += 1
            if time.perf_counter() - start > READ_BUDGET_S:
                return 0

        # The node sets the stop flag after its last object, when the flow has ended. The window
        # stays open with the frames it has, unless the demo launcher stopped the run.
        flag = shm.check_kill_signal()
        if flag:
            shm.cleanup()
            flow_ended = getattr(self.plotter, "flow_ended", None)
            if flag == STOP_AND_CLOSE:
                self.plotter.mainwin.close()
            elif flow_ended is not None:
                flow_ended()
            return None

        if num == 0:
            # nothing came: the next look later and later. Not at once after IDLE_POLL_MS, a node
            # that waited for room in the ring needs about a ms to write again.
            return min(IDLE_POLL_MS, max(1, 2 * self.wait_ms))
        # at the rate of this look, a quarter of the ring is full after this time
        return min(IDLE_POLL_MS, int(since_last * 1000 / num * shm.num_blocks / 4))


def wait_for_params(sharedmem: SharedMemOwner, plotter) -> bool:
    """Wait for the parameters of the node and give them to the plotter. False when the node
    stops before it sends them."""
    while not sharedmem.check_data_ready():
        if not sharedmem.check_buff_exists() or sharedmem.check_kill_signal():
            return False
        time.sleep(0.005)
    plotter.receive_data(sharedmem.read_objdata())
    return True


def start_plotter(plotter_name: str, block_size: int, num_blocks: int, params_incoming: bool):
    """Everything up to START_MSG. The node reads stderr until then, so it shows an error
    raised here."""
    if plotter_name not in PLOTTER_REGISTRY:
        raise ValueError(f"Unknown plotter '{plotter_name}'. Available: {list(PLOTTER_REGISTRY)}")
    module_path, class_name = PLOTTER_REGISTRY[plotter_name]
    plotter_class = getattr(importlib.import_module(module_path), class_name)

    # this process owns the region, the node attaches to it by the name printed here
    sharedmem = SharedMemOwner(block_size, num_blocks)
    print(f"{SHM_NAME_PREFIX}{sharedmem.name}", file=sys.stderr, flush=True)

    plotter = plotter_class(shm_on_exit=sharedmem.cleanup, sharedmem_owner=sharedmem)
    set_windows_app_id("Novelda.X7Demos.Plotter")
    plotter.init_window()

    # the plotter is set up from the parameters before the first data frame comes
    if params_incoming and not wait_for_params(sharedmem, plotter):
        sharedmem.cleanup()
        sys.exit(0)

    print(START_MSG, file=sys.stderr, flush=True)
    return sharedmem, plotter


if __name__ == "__main__":
    try:
        sharedmem, plotter = start_plotter(sys.argv[3], int(sys.argv[1]), int(sys.argv[2]),
                                           len(sys.argv) > 4 and sys.argv[4] == "1")
    except SystemExit:
        raise
    except BaseException:
        traceback.print_exc(file=sys.stderr)
        sys.stderr.flush()
        raise SystemExit(1)

    # The node no longer reads the stderr pipe, and a full pipe would block this process. From
    # here on stderr goes where stdout goes, the console of the demo.
    sys.stderr.flush()
    os.dup2(1, 2)

    reader = DataReader(sharedmem, plotter)
    plotter.start_event_loop()
