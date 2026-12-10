# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
Shared memory between two processes of a demo: the plotter node and the plotter process, or the
flow process and the user's process of a callback demo.

The owner creates the region and removes it at the end, the user attaches to it by name. The
region has two channels. Each channel is a ring of blocks of a fixed size that one side writes
and the other side reads:

    [ down channel: owner writes, user reads ][ up channel: user writes, owner reads ]

The up channel carries the data frames, and its block size and number of blocks are chosen by
the caller. The down channel is small and has a fixed size, it carries parameter dicts back into
the flow. It comes first, so a process that only reads it can attach with the region name alone.

A block holds one pickled object. The memory of numpy arrays is not copied into the pickle, it
is written straight into the block. For a range-Doppler frame of 1.5 MB this takes 0.08 ms
instead of 1 ms.
"""

from __future__ import annotations

import json
import os
import pickle
import struct
import tempfile
from contextlib import contextmanager
from multiprocessing import resource_tracker, shared_memory
from pathlib import Path

# protocol 5 hands the memory of numpy arrays to buffer_callback instead of copying it
PICKLE_PROTOCOL = 5

# A channel is [stop flag, 1 byte][block 0][block 1]...
# A block is   [state, 1 byte][pickle size, uint32][number of buffers, uint32]
#              [size of each buffer, uint32][pickle][buffers]
FREE = 0  # the writer may fill the block
FULL = 1  # the reader may read the block
_BLOCK_HEAD = struct.Struct("<II")

# values of the stop flag: no more data comes, and for STOP_AND_CLOSE the reader also closes
STOP = 1
STOP_AND_CLOSE = 2

# the down channel only carries small parameter dicts
DOWN_BLOCK_SIZE = 50_000
DOWN_NUM_BLOCKS = 2


# ----------------------------------------------------------------------------- lost regions
#
# Windows removes a region when its last handle is closed. Linux and macOS keep it until it is
# unlinked, so a process that is killed leaves its regions behind. Every owner writes the names
# of its regions with its process ID to a file, and the next owner removes the regions of the
# processes that are gone.

_IS_POSIX = os.name != "nt"


@contextmanager
def _registry():
    """The dict of region name -> process ID of its owner, written back at the end. One process
    at a time. Every user has a file of their own, like their regions."""
    import fcntl

    reg_file = Path(tempfile.gettempdir()) / f"novelda_sharedmem_regions_{os.getuid()}.json"
    with open(reg_file, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        try:
            reg = json.load(f)
        except ValueError:
            reg = {}
        before = dict(reg)
        yield reg
        if reg != before:
            f.seek(0)
            f.truncate()
            json.dump(reg, f)


def _process_exists(pid) -> bool:
    try:
        os.kill(int(pid), 0)
    except (ProcessLookupError, ValueError, TypeError):
        return False
    except OSError:
        return True  # it exists, but belongs to another user
    return True


def register_owned(name: str):
    """Remember that this process owns the region name. Call it after the region is created."""
    if _IS_POSIX:
        with _registry() as reg:
            reg[name] = os.getpid()


def unregister_owned(name: str):
    """Call it after the region name is unlinked."""
    if _IS_POSIX:
        with _registry() as reg:
            reg.pop(name, None)


def cleanup_stale():
    """Remove the regions of owners that no longer run. Call it before a region is created."""
    if not _IS_POSIX:
        return
    with _registry() as reg:
        for name, pid in list(reg.items()):
            if _process_exists(pid):
                continue
            try:
                shm = shared_memory.SharedMemory(name=name)
                shm.close()
                shm.unlink()
            except FileNotFoundError:
                pass
            del reg[name]


def attach(name: str) -> shared_memory.SharedMemory:
    """Open the region name that another process owns."""
    shm = shared_memory.SharedMemory(name=name)
    if _IS_POSIX:
        # Python registers a region it only attaches to with its resource tracker, which then
        # unlinks the region when this process ends. track=False would prevent that, but it
        # needs Python 3.13.
        resource_tracker.unregister(f"/{shm.name}", "shared_memory")
    return shm


# ----------------------------------------------------------------------------------- channel

class Channel:
    """One direction of a region: a stop flag and a ring of blocks. The writer fills the blocks
    in order and the reader reads them in the same order, so each side only keeps the number of
    its next block. The writer sets the stop flag to tell the reader that no more data comes."""

    def __init__(self, sharedmem: shared_memory.SharedMemory, base_inx: int, block_size: int, num_blocks: int):
        self.sharedmem = sharedmem
        self.stop_inx = base_inx
        self.blocks_base = base_inx + 1
        self.block_size = block_size
        self.num_blocks = num_blocks
        self.block_inx = 0
        self.total_data_dropped = 0

    @staticmethod
    def size(block_size: int, num_blocks: int) -> int:
        return 1 + block_size * num_blocks

    def reset(self):
        """For a new region: no stop flag, all blocks free."""
        buf = self.sharedmem.buf
        buf[self.stop_inx] = 0
        for i in range(self.num_blocks):
            buf[self.blocks_base + i * self.block_size] = FREE
        self.block_inx = 0

    def _block_pos(self) -> int:
        return self.blocks_base + self.block_inx * self.block_size

    def _advance(self):
        self.block_inx = (self.block_inx + 1) % self.num_blocks

    # --- stop flag

    def signal_kill(self, flag: int = STOP):
        self.sharedmem.buf[self.stop_inx] = flag

    def check_kill_signal(self) -> int:
        """STOP or STOP_AND_CLOSE when the writer has set the stop flag, else 0. The flag is cleared."""
        buf = self.sharedmem.buf
        flag = buf[self.stop_inx]
        if flag:
            buf[self.stop_inx] = 0
        return flag

    # --- writer

    def write_obj(self, obj, on_not_available: str = "") -> bool:
        """Pickle obj into the next block. False when the reader has not read that block yet, so
        the ring is full. on_not_available "print" also prints that, "throw" raises."""
        if not self.num_blocks:
            return False
        buf = self.sharedmem.buf
        pos = self._block_pos()
        if buf[pos] != FREE:
            self.total_data_dropped += 1
            action = on_not_available.lower()
            if action == "throw":
                raise MemoryError("Previous data wasn't read, dropping data")
            if action == "print":
                print(f"Previous data wasn't read, dropping data, total: {self.total_data_dropped}")
            return False

        buffers = []
        meta = pickle.dumps(obj, protocol=PICKLE_PROTOCOL, buffer_callback=buffers.append)
        parts = [buffer.raw() for buffer in buffers]
        sizes = [part.nbytes for part in parts]
        head = _BLOCK_HEAD.pack(len(meta), len(sizes)) + struct.pack(f"<{len(sizes)}I", *sizes)
        total = 1 + len(head) + len(meta) + sum(sizes)
        if total > self.block_size:
            raise MemoryError(f"Data won't fit in block: it has {total} bytes and the block {self.block_size}, "
                              f"increase the block size")

        at = pos + 1
        for part in (head, meta, *parts):
            end = at + len(part)
            buf[at:end] = part
            at = end
        buf[pos] = FULL
        self._advance()
        return True

    def are_all_read(self) -> bool:
        buf = self.sharedmem.buf
        return all(buf[self.blocks_base + i * self.block_size] == FREE for i in range(self.num_blocks))

    # --- reader

    def check_data_ready(self) -> bool:
        return bool(self.num_blocks) and self.sharedmem.buf[self._block_pos()] == FULL

    def read_obj(self):
        """The object of the next block. The arrays in it own their memory."""
        buf = self.sharedmem.buf
        pos = self._block_pos()
        if buf[pos] != FULL:
            raise RuntimeError("Data not ready for reading, always check first")
        try:
            meta_size, num_buffers = _BLOCK_HEAD.unpack_from(buf, pos + 1)
            at = pos + 1 + _BLOCK_HEAD.size
            sizes = struct.unpack_from(f"<{num_buffers}I", buf, at)
            meta_at = at + 4 * num_buffers
            at = meta_at + meta_size
            buffers = []
            for size in sizes:
                buffers.append(bytearray(buf[at:at + size]))
                at += size
            # released at the end of the with block, a region with a view left can't be closed
            with buf[meta_at:meta_at + meta_size] as meta:
                return pickle.loads(meta, buffers=buffers)
        finally:
            # also after an error: a block that can't be read is skipped, not read again
            buf[pos] = FREE
            self._advance()


# --------------------------------------------------------------------------------- endpoints

class _SharedMemEndpoint:
    """One side of a region. Its methods return False or None after cleanup."""

    def __init__(self, block_size: int, num_blocks: int):
        self.block_size = int(block_size)
        self.num_blocks = int(num_blocks)
        self.sharedmem: shared_memory.SharedMemory = None
        self.write_channel: Channel = None
        self.read_channel: Channel = None

    def _make_channels(self) -> tuple[Channel, Channel]:
        down = Channel(self.sharedmem, 0, DOWN_BLOCK_SIZE, DOWN_NUM_BLOCKS)
        up = Channel(self.sharedmem, Channel.size(DOWN_BLOCK_SIZE, DOWN_NUM_BLOCKS), self.block_size, self.num_blocks)
        return down, up

    @property
    def name(self) -> str:
        return self.sharedmem.name

    def check_buff_exists(self) -> bool:
        """False after cleanup."""
        return self.sharedmem is not None and self.sharedmem.buf is not None

    # --- to the other side

    def send_data(self, pickleable_data, on_not_available: str = "") -> bool:
        """False when the ring is full, see Channel.write_obj."""
        if not self.check_buff_exists():
            return False
        return self.write_channel.write_obj(pickleable_data, on_not_available)

    def are_all_read(self) -> bool:
        """The other side has read everything that was sent."""
        return self.check_buff_exists() and self.write_channel.are_all_read()

    def signal_kill(self, flag: int = STOP):
        """Tell the other side that no more data comes. With STOP_AND_CLOSE it also closes, a
        plotter its window."""
        if self.check_buff_exists():
            self.write_channel.signal_kill(flag)

    # --- from the other side

    def check_data_ready(self) -> bool:
        return self.check_buff_exists() and self.read_channel.check_data_ready()

    def read_objdata(self):
        if not self.check_buff_exists():
            return None
        return self.read_channel.read_obj()

    def check_kill_signal(self) -> int:
        """The flag of signal_kill of the other side, once. 0 when it was not called."""
        return self.read_channel.check_kill_signal() if self.check_buff_exists() else 0

    @property
    def total_data_dropped(self) -> int:
        return self.write_channel.total_data_dropped if self.write_channel else 0


class SharedMemOwner(_SharedMemEndpoint):
    """Creates the region and removes it in cleanup. Reads the data frames and writes the down
    channel."""

    def __init__(self, block_size: int, num_blocks: int):
        super().__init__(block_size, num_blocks)
        size = Channel.size(DOWN_BLOCK_SIZE, DOWN_NUM_BLOCKS) + Channel.size(self.block_size, self.num_blocks)
        cleanup_stale()
        self.sharedmem = shared_memory.SharedMemory(create=True, size=size)
        register_owned(self.sharedmem.name)
        self.write_channel, self.read_channel = self._make_channels()
        self.write_channel.reset()
        self.read_channel.reset()

    def cleanup(self):
        """Close and remove the region. Safe to call more than once."""
        if not self.check_buff_exists():
            return
        name = self.sharedmem.name
        self.sharedmem.close()
        self.sharedmem.unlink()
        unregister_owned(name)


class SharedMemUser(_SharedMemEndpoint):
    """Attaches to the region of a SharedMemOwner. Writes the data frames and reads the down
    channel. block_size and num_blocks must be the ones of the owner. A process that only reads
    the down channel leaves them out, and its send_data returns False."""

    def __init__(self, block_size: int = 0, num_blocks: int = 0, shm_name: str = ""):
        if not shm_name:
            raise ValueError("SharedMemUser needs the owner's shm_name")
        super().__init__(block_size, num_blocks)
        self.sharedmem = attach(shm_name)
        self.read_channel, self.write_channel = self._make_channels()

    def cleanup(self):
        """Close the region, the owner removes it. Safe to call more than once."""
        if self.check_buff_exists():
            self.sharedmem.close()
