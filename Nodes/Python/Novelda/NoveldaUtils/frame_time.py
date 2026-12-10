# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
The frame timestamps of a run come in one of two forms: the PC time in ms since the Unix epoch,
or the time of a board in µs that counts from 0. The first frame of the run tells which one it is.
The plotters keep every time in ms, so FrameTime converts the timestamps when they arrive and
shows a time as a time of day of the PC or as the time since 0 of the board.
"""

from datetime import datetime

from NoveldaUtils.misc import format_play_time

# A first timestamp below this is the board time in µs. As ms since the Unix epoch it would be
# September 2001, as µs it is 11.6 days after the board time started at 0.
BOARD_TIME_LIMIT = 1_000_000_000_000


class FrameTime:
    """The form of the frame timestamps of one run."""

    def __init__(self):
        # None until the first timestamp, then True for the PC time and False for the board time
        self.is_wall_clock: bool | None = None

    def detect(self, ts):
        """Decide the form from the first timestamp of the run, later calls change nothing."""
        if self.is_wall_clock is None:
            self.is_wall_clock = bool(ts >= BOARD_TIME_LIMIT)

    def to_ms(self, ts):
        """A frame timestamp, or the difference of two, in ms. The board time becomes a float,
        so it keeps its µs."""
        self.detect(ts)
        return int(ts) if self.is_wall_clock else ts / 1000

    def text(self, ms, fmt: str = "%H:%M:%S.%f") -> str:
        """The PC time in the strftime format fmt, where a %f at the end gives the ms. The board
        time has no date: it is shown as h:mm:ss.mmm since 0, with the ms only when fmt ends with
        %f and without the seconds when fmt has no %S."""
        if self.is_wall_clock is False:
            text = format_play_time(ms, True)
            if fmt.endswith("%f"):
                return text
            return text[:-4] if "%S" in fmt else text[:-7]
        text = datetime.fromtimestamp(ms / 1000).strftime(fmt)
        return text[:-3] if fmt.endswith("%f") else text

    def date_text(self, ms) -> str | None:
        """The date of the PC time, None for the board time."""
        if self.is_wall_clock is False:
            return None
        return datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%d")
