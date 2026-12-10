# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

from time import time_ns

from enum import IntEnum

import bisect

import PySide6.QtCore as QtCore

from NoveldaUtils.frame_time import FrameTime

class PlayState(IntEnum):
    PLAY = 0
    PAUSE = 1
    LATEST = 2

class PlaybackTimeHelper:

    def __init__(self, update_freq=25, frame_time: FrameTime = None):

        self.play_state: PlayState = PlayState.LATEST

        # the times of the frames in ms. frame_time tells whether they are the PC time or the
        # time of a board, which the plotter converted from µs when the frames arrived
        self.timestamp_list: list = None
        self.frame_time = frame_time if frame_time is not None else FrameTime()
        self.curr_drawn_inx: int = None
        self.curr_drawn_ts: int = None

        self.play_anchor_data_ts: int = None
        self.play_anchor_real_ms: int = None

        self.graphics_update_freq = update_freq
        self.playback_speed = 1.0

        self.play_timer = QtCore.QTimer(
            singleShot=False,
            interval=int(1000 / self.graphics_update_freq),
        )
        self.play_timer.timeout.connect(self.graphics_update)

        # conditional graphics callback
        self.graph_cb_funcs: list = []

        # funcs that are always called, BUT before graphics update logic decides on next frame!
        self.pre_graph_cb_funcs: list = []

    def set_playback_speed(self, new_factor: float):
        self.trigger_play()
        self.playback_speed = new_factor

    def _set_play_anchor(self):
        self.play_anchor_data_ts = self.curr_drawn_ts
        self.play_anchor_real_ms = self.get_curr_time_ms()
    
    # these funcs may trim the buffer and then call reconcile
    def call_pre_graph_funcs(self):
        for func in self.pre_graph_cb_funcs:
            if func is not None:
                func()
    
    def call_graph_funcs(self, inx, ts):
        for func in self.graph_cb_funcs:
            if func is not None:
                func(inx, ts)

    def add_graphics_callback(self, graph_cb):
        self.graph_cb_funcs.append(graph_cb)
    
    def add_pre_graph_callback(self, pre_graph_cb):
        self.pre_graph_cb_funcs.append(pre_graph_cb)

    def get_curr_time_ms(self):
        return time_ns() // 1000_000

    def set_update_freq(self, freq):
        self.graphics_update_freq = freq
        self.play_timer.setInterval(int(1000 / self.graphics_update_freq))
    
    def trigger_latest(self):
        self.play_state = PlayState.LATEST
        if not self.play_timer.isActive():
            self.play_timer.start()

    def trigger_pause(self):
        self.play_state = PlayState.PAUSE

    def _trigger_first_setup(self):
        if self.timestamp_list is None or len(self.timestamp_list) == 0:
            return False

        self.curr_drawn_inx = 0
        self.curr_drawn_ts = self.timestamp_list[0]
        self._set_play_anchor()
        self.call_graph_funcs(self.curr_drawn_inx, self.curr_drawn_ts)

        return True

    def trigger_play(self):
        self.play_state = PlayState.PLAY
        if not self.play_timer.isActive():
            self.play_timer.start()
        if self.curr_drawn_ts is not None:
            self._set_play_anchor()
        # else: _trigger_first_setup will set the anchor on the first tick

    def jump_to_inx(self, inx: int):
        self.curr_drawn_inx = inx
        self.curr_drawn_ts = self.timestamp_list[inx]
        if self.play_state is PlayState.PLAY:
            self._set_play_anchor()
        self.call_graph_funcs(self.curr_drawn_inx, self.curr_drawn_ts)
    
    def jump_to_ts(self, ts: int):
        inx = min(bisect.bisect_left(self.timestamp_list, ts), len(self.timestamp_list) - 1)
        self.jump_to_inx(inx)

    def reconcile_after_drop(self):
        """After timestamp_list has been mutated externally (e.g. old frames dropped),
        keep curr_drawn on the same timestamp if still present, else fall back to the
        oldest remaining frame. Returns the (possibly updated) (curr_drawn_inx, curr_drawn_ts).
        """
        if not self.timestamp_list:
            self.curr_drawn_inx = None
            self.curr_drawn_ts = None
            return self.curr_drawn_inx, self.curr_drawn_ts

        if self.curr_drawn_ts is None:
            return self.curr_drawn_inx, self.curr_drawn_ts

        new_inx = bisect.bisect_left(self.timestamp_list, self.curr_drawn_ts)
        if new_inx < len(self.timestamp_list) and self.timestamp_list[new_inx] == self.curr_drawn_ts:
            self.curr_drawn_inx = new_inx
        else:
            # the frame we were on got dropped; jump to the oldest remaining
            self.curr_drawn_inx = 0
            self.curr_drawn_ts = self.timestamp_list[0]
        
        if self.play_state is PlayState.PLAY:
            self._set_play_anchor()

        return self.curr_drawn_inx, self.curr_drawn_ts
    
    def graphics_update(self):

        self.call_pre_graph_funcs()

        if self.curr_drawn_inx is None:
            if not self._trigger_first_setup():
                return

        if self.play_state is PlayState.LATEST:

            next_inx = len(self.timestamp_list) - 1
            if self.curr_drawn_inx != next_inx:
                self.curr_drawn_inx = next_inx
                self.curr_drawn_ts = self.timestamp_list[self.curr_drawn_inx]
                self.call_graph_funcs(self.curr_drawn_inx, self.curr_drawn_ts)
                return

        elif self.play_state is PlayState.PLAY:

            diff_ms = self.get_curr_time_ms() - self.play_anchor_real_ms
            target_ts = self.play_anchor_data_ts + int(diff_ms * self.playback_speed)
            last_inx = len(self.timestamp_list) - 1

            if target_ts >= self.timestamp_list[last_inx]:
                next_inx = last_inx
            elif target_ts <= self.timestamp_list[0]: # due to possible negative playback speed, this can go under
                next_inx = 0
            else:
                next_inx = bisect.bisect_right(
                    self.timestamp_list, target_ts
                ) - 1

            if next_inx != self.curr_drawn_inx:
                self.curr_drawn_inx = next_inx
                self.curr_drawn_ts = self.timestamp_list[self.curr_drawn_inx]
                self.call_graph_funcs(self.curr_drawn_inx, self.curr_drawn_ts)
                return


def get_inx_from_to(lst: list[int], from_ts: int, to_ts: int):
    if not lst or from_ts > to_ts:
        return None, None

    i = bisect.bisect_left(lst, from_ts)
    k = bisect.bisect_right(lst, to_ts) - 1

    if i > k or i >= len(lst):
        return None, None

    return (i, k)
