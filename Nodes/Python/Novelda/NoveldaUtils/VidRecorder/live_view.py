# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
The live camera image of a recording, from the camera process to the plotter.

The CameraSource node copies every frame it saves into a shared memory region (LiveFrameWriter),
and the plotter shows the newest one (LiveFrameReader). The camera never waits for the plotter:
a slow plotter only skips frames on the screen, the recording is not affected.

Layout of the region, all numbers int64:
    header: seq of the newest frame, width, height, frame rate of the video in mHz
    SLOTS slots: seq, time in ms, frame number in the video, then the BGR pixels
The writer fills a slot and sets its seq last, and the reader checks the seq before and after
it copies the pixels, so it never shows a frame that was overwritten while it copied it.
"""

from __future__ import annotations

import os
import time
from multiprocessing import shared_memory

import numpy as np

from NoveldaUtils.sharedmem_handler import attach, cleanup_stale, register_owned, unregister_owned

# set by video_recorder.py in the demo process, the plotter process inherits it: json with
# "shm" (region name), "file" (video file name), "codec", "delay_ms" and "device"
LIVE_VIDEO_ENV = "NOVELDA_LIVE_VIDEO"

SLOTS = 3
_HEADER_LEN = 4
_SLOT_HEADER_LEN = 3
_INT = np.dtype(np.int64).itemsize


def new_live_view_name() -> str:
    """A region name for the live view of one recording. Short, macOS allows 30 characters."""
    return f"nvcam_{os.getpid()}_{int(time.time()) % 100000}"


def _slot_bytes(width: int, height: int) -> int:
    """The size of a slot, a multiple of 8 so the numbers of every slot are aligned."""
    return _SLOT_HEADER_LEN * _INT + -(-width * height * 3 // _INT) * _INT


def _views(buf, width: int, height: int):
    header = np.ndarray((_HEADER_LEN,), np.int64, buf, 0)
    slot_bytes = _slot_bytes(width, height)
    slots = []
    for i in range(SLOTS):
        offset = _HEADER_LEN * _INT + i * slot_bytes
        slots.append((np.ndarray((_SLOT_HEADER_LEN,), np.int64, buf, offset),
                      np.ndarray((height, width, 3), np.uint8, buf, offset + _SLOT_HEADER_LEN * _INT)))
    return header, slots


class LiveFrameWriter:
    """Creates the region and copies frames into it. Used by the CameraSource node."""

    def __init__(self, name: str, width: int, height: int, fps: float):
        cleanup_stale()
        size = _HEADER_LEN * _INT + SLOTS * _slot_bytes(width, height)
        self.shm = shared_memory.SharedMemory(name=name, create=True, size=size)
        register_owned(name)
        self._header, self._slots = _views(self.shm.buf, width, height)
        self._header[:] = (0, width, height, round(fps * 1000))
        self._seq = 0

    def write(self, frame: np.ndarray, timestamp_ms: int, frame_number: int):
        self._seq += 1
        meta, pixels = self._slots[self._seq % SLOTS]
        meta[0] = 0
        np.copyto(pixels, frame)
        meta[1] = timestamp_ms
        meta[2] = frame_number
        meta[0] = self._seq
        self._header[0] = self._seq

    def close(self):
        if self.shm is None:
            return
        name = self.shm.name
        # the numpy views must go before the region can be closed
        self._header = self._slots = None
        self.shm.close()
        self.shm.unlink()
        unregister_owned(name)
        self.shm = None


class LiveFrameReader:
    """Attaches to the region of a LiveFrameWriter and reads the newest frame. Used by the plotter."""

    def __init__(self, name: str):
        self.shm = attach(name)
        header = np.ndarray((_HEADER_LEN,), np.int64, self.shm.buf, 0)
        self.width, self.height = int(header[1]), int(header[2])
        self.fps = int(header[3]) / 1000
        del header
        self._header, self._slots = _views(self.shm.buf, self.width, self.height)
        # the frame given to the caller, read() copies into it
        self.frame = np.zeros((self.height, self.width, 3), np.uint8)
        self._last_seq = 0

    def read(self) -> tuple[int, int] | None:
        """Copy the newest frame into self.frame. Returns its (time in ms, frame number), or
        None when there is no newer frame than the last one read."""
        # a slot that the writer fills again during the copy is read again, from the newest frame
        for _ in range(3):
            seq = int(self._header[0])
            if seq == self._last_seq:
                return None
            meta, pixels = self._slots[seq % SLOTS]
            if meta[0] != seq:
                continue
            np.copyto(self.frame, pixels)
            timestamp_ms, frame_number = int(meta[1]), int(meta[2])
            if meta[0] == seq:
                self._last_seq = seq
                return timestamp_ms, frame_number
        return None

    def close(self):
        if self.shm is None:
            return
        self._header = self._slots = None
        self.shm.close()
        self.shm = None
