# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
Detection statistics of ULPP for the plotter: where the detections are (range bin, x and y),
how long the presence lasts and how far the detections are above the threshold.

The statistics count every frame the plotter receives since the start or the last reset, also the
frames the plot buffer has dropped, so MaxBufferedFrames doesn't limit them. The counts have a
fixed size. Only the timeline (one row per second) and the list of single detections grow with the
run, and the list stops at MAX_LISTED_DETECTIONS. No Qt in this module, the window is in
detection_stats_window.py.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np

from NoveldaUtils.frame_time import FrameTime
from ULPPPlotter.ulpp_data import RadarSourceParams, ULPPNodeParams, ULPPPlotterStorage

MODES = (0, 1)

# the list of single detections that Save writes holds at most this many, about 60 bytes each.
# The counts go on after that
MAX_LISTED_DETECTIONS = 1_000_000
_CHUNK = 65_536

# cell size of the x, y map in m, larger when the map would get more cells than this on a side
MAP_CELL_M = 0.05
MAP_MAX_CELLS = 400
SNR_STEP_DB = 1.0
SNR_MAX_DB = 100.0
# the margin of a detection is its SNR minus the threshold of its range bin
MARGIN_STEP_DB = 0.5
MARGIN_MIN_DB = -10.0
MARGIN_MAX_DB = 60.0
CLOSE_TO_THRESHOLD_DB = 3.0
ANGLE_STEP_DEG = 2.0
# upper limits of the presence durations in s, and the names of the groups
DURATION_EDGES_S = (5, 10, 30, 60, 120, 300, 600, 1800, 3600)
DURATION_LABELS = ("<5 s", "5-10 s", "10-30 s", "0.5-1 min", "1-2 min", "2-5 min", "5-10 min",
                   "10-30 min", "0.5-1 h", ">1 h")
# frames with more detections are counted with this many
MAX_PER_FRAME = 16
# the time to the next frame counts for the state of a frame, but not a gap longer than this
MAX_HOLD_MS = 24 * 3600 * 1000
MAX_TIMELINE_S = 14 * 24 * 3600

# the columns of the timeline, one row per second
TL_COVERED, TL_PRESENCE, TL_MODE0, TL_MODE1, TL_FRAMES, TL_DETS0, TL_DETS1 = range(7)
TL_COLUMNS = ("covered_ms", "presence_ms", "mode0_ms", "mode1_ms", "frames", "detections_mode0",
              "detections_mode1")

DETECTION_DTYPE = np.dtype([
    ("timestamp_ms", "i8"), ("sequence_number", "i8"), ("mode", "i1"), ("index", "i1"),
    ("range_bin", "i2"), ("range_m", "f4"), ("angle_deg", "f4"), ("x_m", "f4"), ("y_m", "f4"),
    ("signal_db", "f4"), ("noise_db", "f4"), ("snr_db", "f4"), ("margin_db", "f4"), ("zone", "i1"),
    ("presence", "?"), ("confidence", "f4"),
])
_CSV_FORMATS = ("%d", "%d", "%d", "%d", "%d", "%.4f", "%.2f", "%.4f", "%.4f", "%.2f", "%.2f", "%.2f",
                "%.2f", "%d", "%d", "%.1f")


def zone_polygons(config: RadarSourceParams) -> list[tuple[np.ndarray, np.ndarray]]:
    """The detection zones of a mode as (x, y) point arrays, in the coordinates of the detections.
    DetectionZoneXYPoints is a flat {x0, y0, x1, y1, ...}, DetectionZoneXYIndexBuffer the first
    point of every zone, as ULPP_Total reads them."""
    points = config.DetectionZoneXYPoints
    if points is None or not len(points):
        return []
    points = np.ravel(points).astype(float)
    starts = config.DetectionZoneXYIndexBuffer
    starts = np.zeros(1, dtype=int) if starts is None or not len(starts) else np.ravel(starts).astype(int)
    flat = np.append(starts * 2, len(points))
    return [(points[a:b:2], points[a + 1:b:2]) for a, b in zip(flat[:-1], flat[1:]) if b - a >= 6]


def inside_polygon(x: float, y: float, poly: tuple[np.ndarray, np.ndarray]) -> bool:
    xs, ys = poly
    inside = False
    j = len(xs) - 1
    for i in range(len(xs)):
        if (ys[i] > y) != (ys[j] > y) and x < (xs[j] - xs[i]) * (y - ys[i]) / (ys[j] - ys[i]) + xs[i]:
            inside = not inside
        j = i
    return inside


def fmt_duration(ms: float) -> str:
    s = max(float(ms), 0.0) / 1000
    if s < 60:
        return f"{s:.1f} s"
    if s < 3600:
        return f"{int(s // 60)} min {int(s % 60):02d} s"
    return f"{int(s // 3600)} h {int(s % 3600 // 60):02d} min"


def fmt_pct(part: float, whole: float) -> str:
    if not whole:
        return "-"
    value = 100.0 * part / whole
    return f"{value:.1f} %" if value < 10 else f"{value:.0f} %"


def fmt_time(ts: int, frame_time: FrameTime) -> str:
    return frame_time.text(ts, "%Y-%m-%d %H:%M:%S")


def weighted_median(values: np.ndarray, counts: np.ndarray) -> float | None:
    total = counts.sum()
    if total <= 0:
        return None
    return float(values[int(np.searchsorted(np.cumsum(counts), total / 2))])


class ModeStats:
    """The counts of one radar mode."""

    def __init__(self, mode: int, config: RadarSourceParams, params: ULPPNodeParams, stats: DetectionStatistics):
        self.mode = mode
        self.config = config
        self.is_1d = bool(config.is_1d)
        num_bins = stats.range_m.size
        mframes = int(config.MframesPerPulse or 0)
        # ULPP_Total has MframesPerPulse * 16 range bins in a mode
        self.num_bins = min(mframes * 16, num_bins) if mframes else num_bins
        self.mult = 10 if self.is_1d else 5
        # the threshold as an SNR in dB: ULPP_Total scales ThrSNR_Power with the adjustment and the
        # noise floor, and the noise power of a detection is that noise floor
        self.threshold_db = np.full(num_bins, np.nan)
        thr = params.ThrSNR_Power_1D if self.is_1d else params.ThrSNR_Power_2D
        if thr is not None and len(thr):
            n = min(len(thr), num_bins)
            adjust = config.ThresholdLevelAdjustment_Linear or 1.0
            with np.errstate(divide="ignore", invalid="ignore"):
                self.threshold_db[:n] = self.mult * np.log10(np.ravel(thr)[:n].astype(float) * adjust)
        self.zones = [] if self.is_1d else zone_polygons(config)
        self.margin_db = stats.margin_db

        self.frames = 0
        self.detections = 0
        self.time_ms = 0
        self.presence_ms = 0
        self.range_counts = np.zeros(num_bins, np.int64)
        self.map_counts = np.zeros((stats.map_x_m.size, stats.map_y_m.size), np.int64)
        self.angle_counts = np.zeros(stats.angle_deg.size, np.int64)
        self.snr_counts = np.zeros((num_bins, stats.snr_db.size), np.int64)
        self.margin_counts = np.zeros(stats.margin_db.size, np.int64)
        self.zone_detections = np.zeros(len(self.zones), np.int64)
        self.outside_zones = 0
        self.zone_presence_ms = np.zeros(len(self.zones), np.int64)
        self.zone_entries = np.zeros(len(self.zones), np.int64)

    def margin_summary(self) -> tuple[float, float, int] | None:
        """The median margin above the threshold in dB, the part of the detections that are less
        than CLOSE_TO_THRESHOLD_DB above it and the number below it, None without SNRs. Below
        the threshold means the threshold of the plotter is not the one ULPP_Total used."""
        total = self.margin_counts.sum()
        if not total:
            return None
        close = self.margin_counts[:int(round((CLOSE_TO_THRESHOLD_DB - MARGIN_MIN_DB) / MARGIN_STEP_DB))].sum()
        below = int(self.margin_counts[:int(round(-MARGIN_MIN_DB / MARGIN_STEP_DB))].sum())
        return weighted_median(self.margin_db, self.margin_counts), close / total, below

    def snr_median(self, snr_db: np.ndarray) -> float | None:
        return weighted_median(snr_db, self.snr_counts.sum(axis=0))

    def within_trigger_range(self, range_m: np.ndarray) -> int:
        return int(self.range_counts[range_m <= self.config.TriggerRange1D].sum())


class DetectionStatistics:
    """The statistics of one run. add_frame takes the newest frame of the plotter storage, the
    window reads the counts and summary_sections."""

    def __init__(self, params: ULPPNodeParams, frame_time: FrameTime = None):
        self.params = params
        # the times here are in ms, of the PC time or of the board time
        self.frame_time = frame_time if frame_time is not None else FrameTime()
        rv =np.ravel(params.ThrRangeVecBin).astype(float) if params.ThrRangeVecBin is not None else np.zeros(0)
        # ThrRangeVecBin has the range of every bin, without it the ranges go in 5 cm bins
        self.range_from_params = rv.size >= 2
        self.range_m = rv if self.range_from_params else np.arange(0.0, 15.0, 0.05)
        self._range_edges = (self.range_m[1:] + self.range_m[:-1]) / 2

        reach = max(float(params.TopViewMaxRange_m), float(self.range_m.max()))
        cell = max(MAP_CELL_M, 2 * reach / MAP_MAX_CELLS)
        num_y = 2 * int(np.ceil(reach / cell))
        self.map_cell_m = cell
        self.map_y0 = -num_y / 2 * cell
        self.map_x0 = -cell * int(np.ceil(0.25 / cell))
        num_x = int(np.ceil((reach - self.map_x0) / cell))
        self.map_x_m = self.map_x0 + (np.arange(num_x) + 0.5) * cell
        self.map_y_m = self.map_y0 + (np.arange(num_y) + 0.5) * cell

        self.snr_db = (np.arange(int(SNR_MAX_DB / SNR_STEP_DB)) + 0.5) * SNR_STEP_DB
        self.margin_db = MARGIN_MIN_DB + (np.arange(int((MARGIN_MAX_DB - MARGIN_MIN_DB) / MARGIN_STEP_DB)) + 0.5) * MARGIN_STEP_DB
        self.angle_deg = -90.0 + (np.arange(int(180 / ANGLE_STEP_DEG)) + 0.5) * ANGLE_STEP_DEG

        # None until the first frame, True for the production output, which has no SNR
        self.simple_output: bool = None
        # goes up with every change, the window redraws when it changed
        self.version = 0
        self.reset()

    def reset(self):
        """Start again, the counts so far are dropped."""
        configs = {0: self.params.mode0_radar_config, 1: self.params.mode1_radar_config}
        self.modes = {mode: ModeStats(mode, configs[mode], self.params, self) for mode in MODES}
        self.first_ts: int = None
        self.last_ts: int = None
        self.frames = 0
        self.frames_with_detections = 0
        self.detections = 0
        self.per_frame = np.zeros(MAX_PER_FRAME + 1, np.int64)
        self.covered_ms = 0
        self.presence_ms = 0
        self.mode_switches = 0
        self.outside_map = 0
        # [start ts, end ts or None while it lasts, mode at the start]
        self.events: list[list] = []
        # (ts, mode, presence, zone states) of the newest frame
        self._last: tuple = None
        self._zone_state: dict[tuple[int, int], int] = {}
        self._tl = np.zeros((0, len(TL_COLUMNS)), np.int32)
        self.tl_len = 0
        self._chunks: list[np.ndarray] = []
        self._fill = 0
        self.listed = 0
        self.not_listed = 0
        self.version += 1

    # ------------------------------------------------------------------ input

    @staticmethod
    def mark(storage: ULPPPlotterStorage) -> tuple[list[int], list[int]]:
        """The lengths of the detection and zone lists of the storage, taken before it gets a
        frame. add_from_storage then takes what was added after them."""
        return ([len(d.valid_timestamps) for d in storage.ulpp_per_num_dets],
                [len(z.valid_timestamps) for z in storage.ulpp_per_num_zones])

    def add_from_storage(self, storage: ULPPPlotterStorage, mark: tuple[list[int], list[int]], simple_output: bool):
        """The frame the storage got after mark, with the values the plots show."""
        self.simple_output = simple_output
        det_lens, zone_lens = mark
        dets = []
        for inx, det in enumerate(storage.ulpp_per_num_dets):
            for k in range(det_lens[inx] if inx < len(det_lens) else 0, len(det.valid_timestamps)):
                dets.append((inx, det.ranges[k], det.angles[k], det.xs[k], det.ys[k],
                             det.signal_powers[k], det.noise_powers[k], det.sig_noise_ratios[k]))
        zone_states = []
        # the production output has no zone data, its zones follow the state of the frame
        if not simple_output:
            for inx, zone in enumerate(storage.ulpp_per_num_zones):
                if len(zone.valid_timestamps) > (zone_lens[inx] if inx < len(zone_lens) else 0):
                    zone_states.append((inx, int(zone.states[-1])))
        self.add_frame(int(storage.timestamps[-1]), int(storage.sequence_numbers[-1]), int(storage.modes[-1]),
                       bool(storage.algo_states[-1]), float(storage.confidences[-1]), dets, zone_states)

    def add_frame(self, ts: int, seq: int, mode: int, present: bool, confidence: float, dets: list, zone_states: list):
        """dets are (index, range, angle in degrees, x, y, signal dB, noise dB, SNR dB), zone_states
        (zone, state) of a 2D mode."""
        stats = self.modes.get(mode)
        if stats is None:
            return
        if self.first_ts is None:
            self.first_ts = ts
        last = self._last
        if last is not None:
            self._hold(last, ts)
            if mode != last[1]:
                self.mode_switches += 1
        if last is None or present != last[2]:
            if present:
                self.events.append([ts, None, mode])
            elif self.events and self.events[-1][1] is None:
                self.events[-1][1] = ts
        for zone, state in zone_states:
            if state and not self._zone_state.get((mode, zone), 0) and zone < len(stats.zone_entries):
                stats.zone_entries[zone] += 1
            self._zone_state[(mode, zone)] = state
        self._last = (ts, mode, present, tuple(zone_states))
        self.last_ts = ts if self.last_ts is None else max(self.last_ts, ts)

        num = 0
        for inx, rng, angle, x, y, sig, noise, snr in dets:
            # a production output item without a detection
            if rng == 0 and x == 0 and y == 0:
                continue
            num += 1
            rbin = int(np.searchsorted(self._range_edges, rng))
            stats.range_counts[rbin] += 1
            zone = -1
            if stats.is_1d:
                angle = x = y = np.nan
            else:
                xi = int((x - self.map_x0) // self.map_cell_m)
                yi = int((y - self.map_y0) // self.map_cell_m)
                if 0 <= xi < self.map_x_m.size and 0 <= yi < self.map_y_m.size:
                    stats.map_counts[xi, yi] += 1
                else:
                    self.outside_map += 1
                stats.angle_counts[min(max(int((angle + 90.0) // ANGLE_STEP_DEG), 0), self.angle_deg.size - 1)] += 1
                for z, poly in enumerate(stats.zones):
                    if inside_polygon(x, y, poly):
                        zone = z
                        break
                if stats.zones:
                    if zone >= 0:
                        stats.zone_detections[zone] += 1
                    else:
                        stats.outside_zones += 1
            margin = np.nan
            if self.simple_output:
                sig = noise = snr = np.nan
            elif np.isfinite(snr):
                stats.snr_counts[rbin, min(max(int(snr // SNR_STEP_DB), 0), self.snr_db.size - 1)] += 1
                thr = stats.threshold_db[rbin]
                if np.isfinite(thr):
                    margin = snr - thr
                    mbin = int((margin - MARGIN_MIN_DB) // MARGIN_STEP_DB)
                    stats.margin_counts[min(max(mbin, 0), self.margin_db.size - 1)] += 1
            self._add_to_list((ts, seq, mode, inx, rbin, rng, angle, x, y, sig, noise, snr, margin,
                               zone, present, confidence))

        stats.frames += 1
        stats.detections += num
        self.frames += 1
        self.detections += num
        self.per_frame[min(num, MAX_PER_FRAME)] += 1
        if num:
            self.frames_with_detections += 1
        sec = (ts - self.first_ts) // 1000
        if 0 <= sec and self._tl_rows(sec + 1):
            self._tl[sec, TL_FRAMES] += 1
            self._tl[sec, TL_DETS0 + mode] += num
        self.version += 1

    def _hold(self, last: tuple, ts: int):
        """The time from the last frame to ts counts for the state of the last frame."""
        t0, mode, present, zone_states = last
        dt = ts - t0
        if dt <= 0 or dt > MAX_HOLD_MS:
            return
        self.covered_ms += dt
        stats = self.modes[mode]
        stats.time_ms += dt
        if present:
            self.presence_ms += dt
            stats.presence_ms += dt
        for zone, state in zone_states:
            if state and zone < len(stats.zone_presence_ms):
                stats.zone_presence_ms[zone] += dt
        rel0, rel1 = t0 - self.first_ts, ts - self.first_ts
        if rel0 < 0:
            return
        cols = [TL_COVERED, TL_MODE0 + mode] + ([TL_PRESENCE] if present else [])
        s0, s1 = rel0 // 1000, (rel1 - 1) // 1000
        if not self._tl_rows(s1 + 1):
            return
        tl = self._tl
        if s0 == s1:
            tl[s0, cols] += rel1 - rel0
        else:
            tl[s0, cols] += (s0 + 1) * 1000 - rel0
            tl[s0 + 1:s1, cols] += 1000
            tl[s1, cols] += rel1 - s1 * 1000

    def _tl_rows(self, num: int) -> bool:
        if num > MAX_TIMELINE_S:
            return False
        if num > self._tl.shape[0]:
            grown = np.zeros((max(num, 2 * self._tl.shape[0], 3600), len(TL_COLUMNS)), np.int32)
            grown[:self.tl_len] = self._tl[:self.tl_len]
            self._tl = grown
        self.tl_len = max(self.tl_len, num)
        return True

    def _add_to_list(self, record: tuple):
        if self.listed >= MAX_LISTED_DETECTIONS:
            self.not_listed += 1
            return
        if not self._chunks or self._fill == _CHUNK:
            self._chunks.append(np.zeros(_CHUNK, DETECTION_DTYPE))
            self._fill = 0
        self._chunks[-1][self._fill] = record
        self._fill += 1
        self.listed += 1

    # ----------------------------------------------------------------- output

    def detection_list(self) -> np.ndarray:
        """A copy of the listed detections."""
        if not self._chunks:
            return np.zeros(0, DETECTION_DTYPE)
        return np.concatenate(self._chunks[:-1] + [self._chunks[-1][:self._fill]])

    def range_counts(self, modes=MODES) -> np.ndarray:
        return sum(self.modes[mode].range_counts for mode in modes)

    def range_span(self) -> tuple[float, float] | None:
        """The range of the nearest and of the farthest bin with a detection."""
        used = np.flatnonzero(self.range_counts())
        if not used.size:
            return None
        return float(self.range_m[used[0]]), float(self.range_m[used[-1]])

    def durations_ms(self) -> np.ndarray:
        """The durations of the presence events that have ended."""
        return np.array([end - start for start, end, _ in self.events if end is not None], dtype=float)

    def duration_counts(self) -> np.ndarray:
        groups = np.searchsorted(np.array(DURATION_EDGES_S) * 1000.0, self.durations_ms(), side="right")
        return np.bincount(groups, minlength=len(DURATION_LABELS))[:len(DURATION_LABELS)]

    def absences_ms(self) -> list[float]:
        """The durations without presence: before the first presence, between two and after the last."""
        if self.first_ts is None:
            return []
        out, start = [], self.first_ts
        for ev_start, ev_end, _ in self.events:
            out.append(ev_start - start)
            if ev_end is None:
                return out
            start = ev_end
        out.append(self.last_ts - start)
        return out

    def state_now(self) -> tuple[bool, float] | None:
        """The presence of the newest frame and how long it has lasted in ms."""
        if self._last is None:
            return None
        present = self._last[2]
        if present and self.events:
            since = self.events[-1][0]
        elif self.events and self.events[-1][1] is not None:
            since = self.events[-1][1]
        else:
            since = self.first_ts
        return present, self.last_ts - since

    def timeline(self, bucket_s: int) -> dict[str, np.ndarray]:
        """The timeline summed in buckets of bucket_s seconds, with "start_s", the time of the
        start of every bucket in s: the POSIX time, or the board time since 0."""
        num = self.tl_len
        cols = len(TL_COLUMNS)
        full = num // bucket_s
        sums = np.zeros((-(-num // bucket_s), cols), np.int64)
        # the full buckets as a view of the timeline, it can have a row for every second of 14 days
        if full:
            sums[:full] = self._tl[:full * bucket_s].reshape(full, bucket_s, cols).sum(axis=1, dtype=np.int64)
        if num > full * bucket_s:
            sums[full] = self._tl[full * bucket_s:num].sum(axis=0, dtype=np.int64)
        num_buckets = sums.shape[0]
        out = {name: sums[:, i] for i, name in enumerate(TL_COLUMNS)}
        out["start_s"] = (self.first_ts or 0) / 1000 + np.arange(num_buckets) * bucket_s
        return out

    def seen_modes(self, used_modes) -> list[int]:
        """The modes the plotter uses and the modes that sent frames."""
        return sorted(set(used_modes) | {mode for mode, stats in self.modes.items() if stats.frames})

    def summary_sections(self, used_modes) -> list[tuple[str, list[tuple[str, str | None]]]]:
        """The numbers of the side panel of the window, also for Copy and Save. Rows with a None
        value are left out."""
        if self.first_ts is None:
            return [("Run", [("Frames", "0")])]
        modes = self.seen_modes(used_modes)
        span_ms = self.last_ts - self.first_ts
        out = self.simple_output
        run = [
            ("Output", None if out is None else ("Production" if out else "Full")),
            ("From", fmt_time(self.first_ts, self.frame_time)),
            ("To", fmt_time(self.last_ts, self.frame_time)),
            ("Time covered", fmt_duration(span_ms)),
            ("Frames", f"{self.frames:,}"),
            ("Mean frame rate", f"{(self.frames - 1) / span_ms * 1000:.2f} fps" if span_ms > 0 else None),
            ("Mode switches", f"{self.mode_switches:,}" if len(modes) > 1 else None),
        ]

        counts = self.range_counts()
        span = self.range_span()
        common = int(np.argmax(counts)) if counts.sum() else None
        unit = "m" if self.range_from_params else "m (5 cm bins)"
        median = weighted_median(self.range_m, counts)
        dets = [
            ("Detections", f"{self.detections:,}"),
            ("Frames with detections", f"{self.frames_with_detections:,} ({fmt_pct(self.frames_with_detections, self.frames)})"),
            ("Most in one frame", None if not self.frames else
             f"{int(np.flatnonzero(self.per_frame)[-1])}{'+' if self.per_frame[-1] else ''}"),
            ("Median range", None if median is None else f"{median:.2f} {unit}"),
            ("Nearest", None if span is None else f"{span[0]:.2f} m"),
            ("Farthest", None if span is None else f"{span[1]:.2f} m"),
            ("Most often", None if common is None else
             f"bin {common}, {self.range_m[common]:.2f} m ({fmt_pct(counts[common], counts.sum())})"),
            ("Outside the map", f"{self.outside_map:,}" if self.outside_map else None),
            ("Listed for Save", None if not self.not_listed else
             f"the first {self.listed:,}, {self.not_listed:,} more are only counted"),
        ]

        durations = self.durations_ms()
        absences = self.absences_ms()
        now = self.state_now()
        presence = [
            ("Time in presence", f"{fmt_duration(self.presence_ms)} ({fmt_pct(self.presence_ms, self.covered_ms)})"),
            ("Presence events", f"{len(self.events):,}"),
            ("Mean duration", fmt_duration(durations.mean()) if durations.size else None),
            ("Median duration", fmt_duration(np.median(durations)) if durations.size else None),
            ("Longest", fmt_duration(durations.max()) if durations.size else None),
            ("Longest without presence", fmt_duration(max(absences)) if absences else None),
            ("Now", None if now is None else f"{'Presence' if now[0] else 'No presence'} for {fmt_duration(now[1])}"),
        ]
        sections = [("Run", run), ("Detections", dets), ("Presence", presence)]

        for mode in modes:
            stats = self.modes[mode]
            rows = [
                ("Type", "1D" if stats.is_1d else None),
                ("Time", f"{fmt_duration(stats.time_ms)} ({fmt_pct(stats.time_ms, self.covered_ms)})"),
                ("Presence", fmt_pct(stats.presence_ms, stats.time_ms) if stats.time_ms else None),
                ("Frames", f"{stats.frames:,}"),
                ("Detections", f"{stats.detections:,}"),
            ]
            if stats.is_1d and stats.detections:
                inside = stats.within_trigger_range(self.range_m)
                rows.append((f"Within the trigger range, {stats.config.TriggerRange1D:g} m",
                             f"{inside:,} ({fmt_pct(inside, stats.detections)})"))
            snr = stats.snr_median(self.snr_db)
            margin = stats.margin_summary()
            rows += [
                ("Median SNR", None if snr is None else f"{snr:.1f} dB"),
                ("Median above the threshold", None if margin is None else f"{margin[0]:.1f} dB"),
                (f"Less than {CLOSE_TO_THRESHOLD_DB:g} dB above", None if margin is None else fmt_pct(margin[1], 1.0)),
                ("Below the threshold", f"{margin[2]:,}, the plotter has another threshold"
                 if margin is not None and margin[2] else None),
            ]
            for zone in range(len(stats.zones)):
                rows.append((f"Zone {zone}", f"{stats.zone_detections[zone]:,} detections "
                                             f"({fmt_pct(stats.zone_detections[zone], stats.detections)})"))
                if not self.simple_output and stats.time_ms:
                    rows.append(("    presence", f"{fmt_pct(stats.zone_presence_ms[zone], stats.time_ms)}, "
                                                 f"{stats.zone_entries[zone]:,} times"))
            if stats.zones:
                rows.append(("Outside the zones", f"{stats.outside_zones:,} ({fmt_pct(stats.outside_zones, stats.detections)})"))
            sections.append((f"Mode {mode}", rows))
        return sections

    # ------------------------------------------------------------------- save

    def snapshot(self, used_modes, info: dict) -> dict:
        """Copies of everything Save writes, so a thread can write them while frames come in."""
        snap = {
            "info": dict(info),
            "sections": self.summary_sections(used_modes),
            "detections": self.detection_list(),
            "events": [list(ev) for ev in self.events],
            "last_ts": self.last_ts,
            "frame_time": self.frame_time,
            "arrays": {"range_m": self.range_m.copy(), "map_x_m": self.map_x_m, "map_y_m": self.map_y_m,
                       "snr_db": self.snr_db, "margin_db": self.margin_db, "angle_deg": self.angle_deg,
                       "detections_per_frame": self.per_frame.copy(),
                       "presence_durations_ms": self.durations_ms(),
                       "timeline_start_s": (self.first_ts or 0) / 1000 + np.arange(self.tl_len)},
        }
        for i, name in enumerate(TL_COLUMNS):
            snap["arrays"][f"timeline_{name}"] = self._tl[:self.tl_len, i].copy()
        for mode, stats in self.modes.items():
            for name in ("range_counts", "map_counts", "angle_counts", "snr_counts", "margin_counts", "threshold_db"):
                snap["arrays"][f"{name}_mode{mode}"] = getattr(stats, name).copy()
        snap["detections_listed"] = self.listed
        snap["detections_not_listed"] = self.not_listed
        return snap


def write_snapshot(snap: dict, folder: Path):
    """Write a snapshot to folder: summary.json, detections.csv, presence_events.csv,
    range_histogram.csv and all counts in statistics.npz."""
    folder.mkdir(parents=True, exist_ok=True)
    summary = {
        "info": snap["info"],
        "detections_listed": snap["detections_listed"],
        "detections_not_listed": snap["detections_not_listed"],
        "sections": {title: {name: value for name, value in rows if value is not None}
                     for title, rows in snap["sections"]},
    }
    (folder / "summary.json").write_text(json.dumps(summary, indent=4), encoding="utf-8")

    with open(folder / "detections.csv", "w", encoding="utf-8", newline="") as f:
        np.savetxt(f, snap["detections"], fmt=_CSV_FORMATS, delimiter=",",
                   header=",".join(DETECTION_DTYPE.names), comments="")

    with open(folder / "presence_events.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["start", "end", "duration_s", "mode", "start_timestamp_ms"])
        ft = snap["frame_time"]
        for start, end, mode in snap["events"]:
            stop = end if end is not None else snap["last_ts"]
            writer.writerow([fmt_time(start, ft), fmt_time(end, ft) if end is not None else "",
                             f"{(stop - start) / 1000:.3f}", mode, start])

    arrays = snap["arrays"]
    with open(folder / "range_histogram.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["bin", "range_m"] + [f"detections_mode{mode}" for mode in MODES])
        for rbin, rng in enumerate(arrays["range_m"]):
            writer.writerow([rbin, f"{rng:.4f}"] + [int(arrays[f"range_counts_mode{mode}"][rbin]) for mode in MODES])

    np.savez_compressed(folder / "statistics.npz", detections=snap["detections"], **arrays)
