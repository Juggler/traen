"""Interval analytics dataclasses and stream helper functions.

This module defines the data structures used throughout the interval analytics
pipeline and provides utility functions for working with 1 Hz data streams
extracted from FitRecords.
"""

from __future__ import annotations

import math
import statistics
from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from traen.enums import SportType

if TYPE_CHECKING:
    from traen.transformers.bout_detector import BoutDetectorResult, WatchStep, WorkBout
    from traen.transformers.fit_parser import FitRecord


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_MIN_VALID_FRACTION = 0.60

# The athlete-metrics key carrying each sport's HR max — `zones_view.RESOLVER_TO_ANCHOR`
# publishes one per sport (HR_MAX_CYCLING / HR_MAX_RUNNING); there is no unkeyed
# "max_hr", and reading one left `time_above_90_hrmax_sec` null on every row.
_HR_MAX_KEY: dict[SportType, str] = {
    SportType.BIKE: "max_hr_bike",
    SportType.RUN: "max_hr_run",
}


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


@dataclass
class Streams:
    """Aligned 1 Hz streams extracted from FitRecords."""

    hr: list[int | None]
    power: list[int | None]
    speed: list[float | None]
    cadence: list[int | None]
    altitude: list[float | None]


@dataclass
class BoutQuality:
    hr_valid: bool
    output_valid: bool
    output_source: str  # "power", "speed", or "none"
    output_confidence: str  # "high", "low", or "none"
    avg_grade_pct: float | None
    grade_variable: bool
    artifacts: list[str] = field(default_factory=list)


@dataclass
class BoutAnalysis:
    """One work bout's measures. ``avg_hr`` / ``max_hr`` are the heart rate over the bout's own
    seconds whenever the HR is valid, whatever its length; on a short bout (a 20 s stride) they are
    for display only: heart rate lags the effort, so they mostly read the step before it, and no
    verdict reads them (a heart-rate target is compared only on reps of 120 s or more,
    ``analytics.adherence.HR_TARGET_MIN_BOUT_SECONDS``). ``pre_hr``, ``end_hr`` and ``delta_hr``
    need 30 s."""

    order: int
    start_sec: int
    end_sec: int
    duration_sec: int
    distance_m: float | None
    quality: BoutQuality
    # Output
    avg_speed: float | None = None
    avg_power: int | None = None
    max_power: int | None = None
    avg_cadence: int | None = None
    cv_output: float | None = None
    split_index_pct: float | None = None
    # HR
    pre_hr: int | None = None
    end_hr: int | None = None
    delta_hr: int | None = None
    max_hr: int | None = None
    avg_hr: int | None = None
    # Efficiency
    efficiency_index: float | None = None
    cardiac_cost_drift_pct: float | None = None
    # Cadence dynamics
    cadence_drift_pct: float | None = None
    step_length_proxy: float | None = None
    torque_proxy: float | None = None


@dataclass
class RecoveryAnalysis:
    order: int
    start_sec: int
    end_sec: int
    duration_sec: int
    hr_peak: int | None = None
    hrr30: int | None = None
    hrr60: int | None = None
    hr_nadir: int | None = None
    recovered_fraction: float | None = None
    avg_speed: float | None = None
    avg_power: int | None = None
    work_sec: int = 0
    recovery_sec: int = 0


@dataclass
class SetAggregates:
    rep_count: int
    dominant_band: str
    repeatability_cv: float | None = None
    fade_pct: float | None = None
    interval_pace_stdev: float | None = None
    pre_hr_creep_slope: float | None = None
    pre_hr_creep_total: int | None = None
    efficiency_decline_pct: float | None = None
    hrr_slope: float | None = None
    time_above_90_hrmax_sec: int | None = None


@dataclass
class IntervalSet:
    set_order: int
    bouts: list[BoutAnalysis]
    recoveries: list[RecoveryAnalysis]
    aggregates: SetAggregates


@dataclass
class WatchStepAnalysis:
    """One of the watch's own steps as the analysis stores it (WP15): ``order`` its 1-based
    place among the steps, ``kind`` the step's (``bout_detector.WatchStep.kind``), its bounds in the
    stream, its own timer time and distance, and the means a bout carries, read the way a bout's
    are (:func:`_compute_bout_metrics`). The comparator aligns a plan to these
    (``analytics.adherence``); an ``active`` step is also a bout of :attr:`IntervalAnalysis.sets`."""

    order: int
    kind: str
    start_sec: int
    end_sec: int
    duration_sec: int
    distance_m: float | None = None
    avg_speed: float | None = None
    avg_power: int | None = None
    avg_hr: int | None = None


@dataclass
class IntervalAnalysis:
    """``watch_steps`` is None when the recording carries no step data, and then the stored
    dict has no such key at all: the shape every older row and every swim report holds."""

    sets: list[IntervalSet]
    watch_steps: list[WatchStepAnalysis] | None = None

    def to_dict(self) -> dict:
        from dataclasses import asdict

        out = asdict(self)
        if self.watch_steps is None:
            del out["watch_steps"]
        return out


# ---------------------------------------------------------------------------
# Stream helpers
# ---------------------------------------------------------------------------


def _extract_streams(records: list[FitRecord]) -> Streams:
    """Extract aligned streams from FitRecords.

    A pause-filled sample (``is_pause``) is a synthetic rest record the gap-fill
    wrote as HR 0 / power 0 / speed 0 so the stream stays positionally honest;
    it is not a reading. Every window here (`_window_mean`, `_rolling_min`)
    skips None and demands a valid fraction, so a pause becomes MISSING: an
    auto-pause during a recovery no longer reads as HR 0, which inflated HRR30 /
    HRR60 to "peak minus nothing" and dragged the nadir to zero (audit 2.15).
    Altitude is carried through — a stationary athlete's altitude is a fact.
    """
    return Streams(
        hr=[None if r.is_pause else r.hr for r in records],
        power=[None if r.is_pause else r.power for r in records],
        speed=[None if r.is_pause else r.speed for r in records],
        cadence=[None if r.is_pause else r.cadence for r in records],
        altitude=[r.altitude for r in records],
    )


def _window_mean(data: list[int | float | None], start: int, end: int) -> float | None:
    """Compute mean of data[start:end], skipping Nones.

    Returns None if fewer than _MIN_VALID_FRACTION of values are non-None.
    Clamps start/end to valid bounds.
    """
    start = max(0, start)
    end = min(len(data), end)
    window_len = end - start
    if window_len <= 0:
        return None
    valid_values = [v for v in data[start:end] if v is not None]
    if not valid_values:
        return None
    if len(valid_values) / window_len < _MIN_VALID_FRACTION:
        return None
    return sum(valid_values) / len(valid_values)


def _compute_grade(
    altitude: list[float | None],
    speed: list[float | None],
    start: int,
    end: int,
) -> tuple[float | None, bool]:
    """Compute average grade % and whether grade is variable over a bout.

    Returns (avg_grade_pct, grade_variable).
    - avg_grade_pct: 100 * (altitude_end - altitude_start) / distance. None if insufficient data.
    - grade_variable: True if SD of 30s window grades > 2%.

    Uses 10s smoothed altitude to reduce GPS noise.
    If altitude data is missing or distance is zero, returns (None, False).
    """
    start = max(0, start)
    end = min(len(altitude), end)
    if end <= start:
        return (None, False)

    segment_len = end - start

    # Smooth altitude with 10s rolling mean (window of 5 on each side)
    smoothed: list[float | None] = []
    for i in range(start, end):
        w_start = max(0, i - 5)
        w_end = min(len(altitude), i + 6)
        vals = [v for v in altitude[w_start:w_end] if v is not None]
        smoothed.append(sum(vals) / len(vals) if vals else None)

    # Total distance = sum of non-None speed values in segment
    total_distance = sum(v for v in speed[start:end] if v is not None)

    if total_distance < 1.0:
        return (None, False)

    # Check sufficient altitude data
    valid_alt = [v for v in smoothed if v is not None]
    if len(valid_alt) < 2:
        return (None, False)

    # First and last smoothed values
    first_smoothed = next((v for v in smoothed if v is not None), None)
    last_smoothed = next((v for v in reversed(smoothed) if v is not None), None)
    if first_smoothed is None or last_smoothed is None:
        return (None, False)

    avg_grade = round(100.0 * (last_smoothed - first_smoothed) / total_distance, 1)

    # Variability: compute grade in non-overlapping 30s windows
    window_grades: list[float] = []
    w = 30
    for i in range(0, segment_len - w + 1, w):
        w_speed = speed[start + i : start + i + w]
        w_alt = smoothed[i : i + w]
        dist = sum(v for v in w_speed if v is not None)
        if dist < 1.0:
            continue
        w_first = next((v for v in w_alt if v is not None), None)
        w_last = next((v for v in reversed(w_alt) if v is not None), None)
        if w_first is None or w_last is None:
            continue
        window_grades.append(100.0 * (w_last - w_first) / dist)

    grade_variable = False
    if len(window_grades) >= 2:
        sd = statistics.stdev(window_grades)
        grade_variable = sd > 2.0

    return (avg_grade, grade_variable)


# World-record speed caps (m/s)
_SPEED_CAP_RUN = 12.5
_SPEED_CAP_BIKE = 23.0


def _assess_bout_quality(
    hr_stream: list[int | None],
    output_stream: list[int | float | None],
    output_source: str,  # "power", "speed", or "none"
    sport_type: "SportType",
    avg_grade_pct: float | None,
    grade_variable: bool,
    ftp: int | None,
    start: int,
    end: int,
) -> BoutQuality:
    """Assess data quality for a single bout, producing a BoutQuality object."""
    from traen.enums import SportType

    start = max(0, start)
    end = min(len(hr_stream), end)

    hr_slice = hr_stream[start:end]
    output_slice = output_stream[start:end]
    bout_len = end - start

    # Validity: >= 80% non-None samples
    hr_valid = (sum(1 for v in hr_slice if v is not None) / bout_len >= 0.8) if bout_len > 0 else False
    output_valid = (sum(1 for v in output_slice if v is not None) / bout_len >= 0.8) if bout_len > 0 else False

    # Output confidence
    if output_source == "none" or not output_valid:
        output_confidence = "none"
    elif sport_type == SportType.BIKE:
        output_confidence = "high" if output_source == "power" else "low"
    elif sport_type == SportType.RUN:
        flat = (avg_grade_pct is None or abs(avg_grade_pct) < 3.0) and not grade_variable
        output_confidence = "high" if flat else "low"
    else:
        output_confidence = "low"

    # Artifact detection
    artifacts: list[str] = []

    # hr_dropout: > 10 consecutive None HR values
    consecutive_none = 0
    for v in hr_slice:
        if v is None:
            consecutive_none += 1
            if consecutive_none > 10:
                artifacts.append("hr_dropout")
                break
        else:
            consecutive_none = 0

    # hr_spike: any HR > 220 or jump > 30 bpm in 2 consecutive seconds
    prev_hr = None
    for v in hr_slice:
        if v is not None:
            if v > 220:
                artifacts.append("hr_spike")
                break
            if prev_hr is not None and abs(v - prev_hr) > 30:
                artifacts.append("hr_spike")
                break
            prev_hr = v

    # power_spike: power > 2*FTP for > 3 consecutive seconds
    if output_source == "power" and ftp is not None:
        consec = 0
        for v in output_slice:
            if v is not None and v > 2 * ftp:
                consec += 1
                if consec > 3:
                    artifacts.append("power_spike")
                    break
            else:
                consec = 0

    # coasting: > 20% of bout has power == 0
    if output_source == "power":
        zero_count = sum(1 for v in output_slice if v == 0)
        if bout_len > 0 and zero_count / bout_len > 0.20:
            artifacts.append("coasting")

    # speed_spike: speed above world-record cap for > 3 consecutive seconds
    if output_source == "speed":
        cap = _SPEED_CAP_RUN if sport_type == SportType.RUN else _SPEED_CAP_BIKE
        consec = 0
        for v in output_slice:
            if v is not None and v > cap:
                consec += 1
                if consec > 3:
                    artifacts.append("speed_spike")
                    break
            else:
                consec = 0

    # gps_noise: speed CV > 30% in a bout >= 30s where output_source=="speed"
    if output_source == "speed" and bout_len >= 30:
        valid_speeds = [v for v in output_slice if v is not None]
        if len(valid_speeds) >= 2:
            mean_speed = sum(valid_speeds) / len(valid_speeds)
            if mean_speed > 0:
                sd_speed = statistics.stdev(valid_speeds)
                cv = sd_speed / mean_speed
                if cv > 0.30:
                    artifacts.append("gps_noise")

    return BoutQuality(
        hr_valid=hr_valid,
        output_valid=output_valid,
        output_source=output_source,
        output_confidence=output_confidence,
        avg_grade_pct=avg_grade_pct,
        grade_variable=grade_variable,
        artifacts=artifacts,
    )


# ---------------------------------------------------------------------------
# Per-recovery helpers
# ---------------------------------------------------------------------------


def _rolling_min(data: list[int | None], window: int = 5) -> int | None:
    """Min of rolling mean with given window size.

    Slide a window across data, compute mean of non-None values in each position
    (require at least _MIN_VALID_FRACTION of values to be non-None).
    Return the minimum of all valid window means, rounded to int.
    Returns None if no valid window exists.
    """
    valid_means: list[float] = []
    for i in range(len(data) - window + 1):
        window_slice = data[i : i + window]
        non_none = [v for v in window_slice if v is not None]
        if len(non_none) / window >= _MIN_VALID_FRACTION:
            valid_means.append(sum(non_none) / len(non_none))
    if not valid_means:
        return None
    return round(min(valid_means))


def _compute_recovery_metrics(
    streams: "Streams",
    start: int,
    end: int,
    order: int,
    preceding_work_duration: int,
    resting_hr: int | None,
) -> "RecoveryAnalysis":
    """Compute all RecoveryAnalysis fields for a single recovery period."""
    duration_sec = end - start

    # hr_peak: mean of last 5s of preceding work bout
    hr_peak_mean = _window_mean(streams.hr, start - 5, start)
    hr_peak = round(hr_peak_mean) if hr_peak_mean is not None else None

    # hrr30: hr_peak minus mean HR at t+25..t+35
    hrr30: int | None = None
    if duration_sec >= 35 and hr_peak is not None:
        hr_at_30 = _window_mean(streams.hr, start + 25, start + 35)
        if hr_at_30 is not None:
            hrr30 = hr_peak - round(hr_at_30)

    # hrr60: hr_peak minus mean HR at t+55..t+65
    hrr60: int | None = None
    if duration_sec >= 65 and hr_peak is not None:
        hr_at_60 = _window_mean(streams.hr, start + 55, start + 65)
        if hr_at_60 is not None:
            hrr60 = hr_peak - round(hr_at_60)

    # hr_nadir: _rolling_min of HR during recovery
    hr_nadir = _rolling_min(streams.hr[start:end], window=5)

    # recovered_fraction
    recovered_fraction: float | None = None
    if resting_hr is not None and resting_hr > 30 and hr_peak is not None and hr_peak > resting_hr:
        pre_hr_next = _window_mean(streams.hr, end, end + 10)
        if pre_hr_next is not None:
            recovered_fraction = round((hr_peak - pre_hr_next) / (hr_peak - resting_hr), 2)

    # avg_speed
    valid_speeds = [v for v in streams.speed[start:end] if v is not None]
    avg_speed = round(sum(valid_speeds) / len(valid_speeds), 2) if valid_speeds else None

    # avg_power
    valid_powers = [v for v in streams.power[start:end] if v is not None]
    avg_power = round(sum(valid_powers) / len(valid_powers)) if valid_powers else None

    return RecoveryAnalysis(
        order=order,
        start_sec=start,
        end_sec=end,
        duration_sec=duration_sec,
        hr_peak=hr_peak,
        hrr30=hrr30,
        hrr60=hrr60,
        hr_nadir=hr_nadir,
        recovered_fraction=recovered_fraction,
        avg_speed=avg_speed,
        avg_power=avg_power,
        work_sec=preceding_work_duration,
        recovery_sec=duration_sec,
    )


# ---------------------------------------------------------------------------
# Per-bout helpers
# ---------------------------------------------------------------------------


def _smooth(data: list[float | None], window: int = 5) -> list[float | None]:
    """Rolling mean smoothing, preserving Nones."""
    half = window // 2
    result: list[float | None] = []
    for i in range(len(data)):
        vals = [v for v in data[max(0, i - half) : i + half + 1] if v is not None]
        result.append(sum(vals) / len(vals) if vals else None)
    return result


def _cv(values: list[float]) -> float | None:
    """Coefficient of variation as percentage. Returns None if < 2 values or mean == 0."""
    if len(values) < 2:
        return None
    mean = sum(values) / len(values)
    if mean == 0:
        return None
    sd = statistics.stdev(values)
    return round(100 * sd / mean, 1)


def _linear_slope(ys: list[float]) -> float | None:
    """Simple linear regression slope for y vs [1, 2, ..., n].

    Returns None if < 2 values. Rounds to 2 decimal places.
    """
    n = len(ys)
    if n < 2:
        return None
    xs = list(range(1, n + 1))
    x_mean = sum(xs) / n
    y_mean = sum(ys) / n
    num = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys))
    den = sum((x - x_mean) ** 2 for x in xs)
    if den == 0:
        return None
    return round(num / den, 2)


def _hr_window_size(duration_sec: int) -> int:
    """HR window size based on bout duration."""
    return 30 if duration_sec >= 120 else 10


# ---------------------------------------------------------------------------
# Per-bout metric computation
# ---------------------------------------------------------------------------


def _compute_bout_metrics(
    streams: "Streams",
    start: int,
    end: int,
    order: int,
    sport_type: "SportType",
    quality: BoutQuality,
    lap_distance_m: float | None = None,
    duration_s: int | None = None,
) -> BoutAnalysis:
    """Compute all BoutAnalysis fields for a single bout.

    ``start`` and ``end`` bound the bout in the wall-clock stream, and every window below
    reads that span (``duration``). ``duration_s`` is the bout's recorded time
    (``WorkBout.duration_seconds``: a lap bout's timer, else its non-pause seconds): the
    reported ``duration_sec`` and the divisor of a lap's distance. Dividing by the span
    read a rep with an auto-pause inside it longer and slower than its lap (BH-19). None
    means the span.
    """
    from traen.enums import SportType

    duration = end - start
    duration_sec = duration_s if duration_s is not None else duration

    # --- Basic fields ---
    valid_speeds = [v for v in streams.speed[start:end] if v is not None]
    # A lap that reported its own distance beats integrating the speed stream
    # over the same window. The two agree on a bike or a run; in a pool they do
    # not, and the lap is the one the athlete swam — it is a length count, while
    # the stream is an interpolation between wall touches. `avg_speed` is then
    # derived from the same trustworthy number rather than left to disagree
    # with the distance sitting beside it.
    distance_m = round(sum(valid_speeds), 1) if valid_speeds else None
    avg_speed = round(sum(valid_speeds) / len(valid_speeds), 2) if valid_speeds else None
    if lap_distance_m is not None and duration_sec > 0:
        distance_m = round(lap_distance_m, 1)
        avg_speed = round(lap_distance_m / duration_sec, 2)

    valid_powers = [v for v in streams.power[start:end] if v is not None]
    avg_power: int | None = None
    max_power: int | None = None
    if valid_powers and sport_type == SportType.BIKE:
        avg_power = round(sum(valid_powers) / len(valid_powers))
        max_power = max(valid_powers)

    valid_cadences = [v for v in streams.cadence[start:end] if v is not None]
    avg_cadence: int | None = round(sum(valid_cadences) / len(valid_cadences)) if valid_cadences else None

    # --- Primary output stream ---
    if quality.output_source == "power":
        output_slice: list[float | None] = [float(v) if v is not None else None for v in streams.power[start:end]]
    elif quality.output_source == "speed":
        output_slice = list(streams.speed[start:end])
    else:
        output_slice = [None] * duration

    # --- cv_output ---
    cv_output: float | None = None
    if duration >= 60 and quality.output_valid:
        smoothed = _smooth(output_slice, window=5)
        non_none = [v for v in smoothed if v is not None]
        cv_output = _cv(non_none)

    # --- split_index_pct ---
    split_index_pct: float | None = None
    if duration >= 60 and quality.output_valid:
        mid = duration // 2
        first_half = [v for v in output_slice[:mid] if v is not None]
        second_half = [v for v in output_slice[mid:] if v is not None]
        if first_half and second_half:
            mean_first = sum(first_half) / len(first_half)
            mean_second = sum(second_half) / len(second_half)
            if mean_first != 0:
                split_index_pct = round(100 * (mean_second - mean_first) / mean_first, 1)

    # --- HR metrics ---
    avg_hr: int | None = None
    max_hr: int | None = None
    pre_hr: int | None = None
    end_hr: int | None = None
    delta_hr: int | None = None

    # The bout's own mean and peak are measured on any bout with valid HR, as the watch's lap
    # carries them on a 20 s stride: what they are is the heart rate over the bout, lag and all.
    # The windows around it (pre, end, delta) need 30 s to say anything about the response.
    if quality.hr_valid:
        valid_hr = [v for v in streams.hr[start:end] if v is not None and v <= 220]
        avg_hr = round(sum(valid_hr) / len(valid_hr)) if valid_hr else None
        max_hr = max(valid_hr) if valid_hr else None

    if duration >= 30 and quality.hr_valid:
        pre_mean = _window_mean(streams.hr, start - 10, start)
        pre_hr = round(pre_mean) if pre_mean is not None else None

        w = _hr_window_size(duration)
        end_mean = _window_mean(streams.hr, end - w, end)
        end_hr = round(end_mean) if end_mean is not None else None

        if pre_hr is not None and end_hr is not None:
            delta_hr = end_hr - pre_hr

    # --- efficiency_index ---
    efficiency_index: float | None = None
    if duration >= 120 and quality.hr_valid and quality.output_confidence != "none":
        if duration >= 180:
            ei_start = start + 60
        else:
            ei_start = end - 60

        hr_mean_ei = _window_mean(streams.hr, ei_start, end)
        # Output indices are relative to bout start
        rel_start = ei_start - start
        out_vals = [v for v in output_slice[rel_start:duration] if v is not None]
        out_mean_ei = sum(out_vals) / len(out_vals) if out_vals else None

        if hr_mean_ei and out_mean_ei:
            efficiency_index = round(out_mean_ei / hr_mean_ei, 4)

    # --- cardiac_cost_drift_pct ---
    cardiac_cost_drift_pct: float | None = None
    if duration >= 240 and quality.hr_valid and quality.output_confidence != "none":
        mid = duration // 2
        hr1 = _window_mean(streams.hr, start, start + mid)
        hr2 = _window_mean(streams.hr, start + mid, end)
        out_vals_first = [v for v in output_slice[:mid] if v is not None]
        out_vals_second = [v for v in output_slice[mid:] if v is not None]
        out1 = sum(out_vals_first) / len(out_vals_first) if out_vals_first else None
        out2 = sum(out_vals_second) / len(out_vals_second) if out_vals_second else None

        if hr1 and hr2 and out1 and out2 and out1 != 0:
            cc1 = hr1 / out1
            cc2 = hr2 / out2
            cardiac_cost_drift_pct = round(100 * (cc2 - cc1) / cc1, 1)

    # --- cadence_drift_pct ---
    cadence_drift_pct: float | None = None
    if duration >= 60 and valid_cadences:
        cad_w = 30 if duration >= 120 else 15
        cad_first = _window_mean(streams.cadence, start, start + cad_w)
        cad_last = _window_mean(streams.cadence, end - cad_w, end)
        if cad_first and cad_last and cad_first != 0:
            cadence_drift_pct = round(100 * (cad_last - cad_first) / cad_first, 1)

    # --- step_length_proxy ---
    step_length_proxy: float | None = None
    if (
        sport_type == SportType.RUN
        and duration >= 60
        and quality.output_confidence == "high"
        and avg_speed is not None
        and avg_cadence is not None
        and avg_cadence != 0
    ):
        step_length_proxy = round(60 * avg_speed / avg_cadence, 3)

    # --- torque_proxy ---
    torque_proxy: float | None = None
    if (
        sport_type == SportType.BIKE
        and duration >= 60
        and avg_power is not None
        and avg_cadence is not None
        and avg_cadence != 0
        and "coasting" not in quality.artifacts
    ):
        torque_proxy = round(avg_power / (2 * math.pi * avg_cadence / 60), 1)

    return BoutAnalysis(
        order=order,
        start_sec=start,
        end_sec=end,
        duration_sec=duration_sec,
        distance_m=distance_m,
        quality=quality,
        avg_speed=avg_speed,
        avg_power=avg_power,
        max_power=max_power,
        avg_cadence=avg_cadence,
        cv_output=cv_output,
        split_index_pct=split_index_pct,
        pre_hr=pre_hr,
        end_hr=end_hr,
        delta_hr=delta_hr,
        max_hr=max_hr,
        avg_hr=avg_hr,
        efficiency_index=efficiency_index,
        cardiac_cost_drift_pct=cardiac_cost_drift_pct,
        cadence_drift_pct=cadence_drift_pct,
        step_length_proxy=step_length_proxy,
        torque_proxy=torque_proxy,
    )


# ---------------------------------------------------------------------------
# Set grouping
# ---------------------------------------------------------------------------


def _apply_splits(bouts: list[WorkBout], split_points: set[int]) -> list[list[WorkBout]]:
    """Split bouts into groups at the given gap indices.

    split_points are indices into the gaps between bouts (0 = gap between bout 0 and 1).
    """
    if not split_points:
        return [list(bouts)]
    groups: list[list[WorkBout]] = []
    current: list[WorkBout] = []
    for i, bout in enumerate(bouts):
        current.append(bout)
        # Gap index i means the gap after bout[i] (between bout i and bout i+1)
        if i in split_points and i < len(bouts) - 1:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def _watch_sets(bouts: list[WorkBout], steps: list[WatchStep]) -> list[list[WorkBout]]:
    """The sets the watch ran (WP15): consecutive active steps with nothing but recovery or rest
    steps between them are one set, and a warm-up, cool-down or other step between two active
    steps ends it. ``bouts`` are the active steps' bouts (``bout_detector.bouts_from_watch_steps``),
    found by their start; the heuristics of :func:`_group_into_sets` (band shifts, length
    changes) do not split what the watch ran as one repeat."""
    by_start = {bout.start_sec: bout for bout in bouts}
    groups: list[list[WorkBout]] = []
    current: list[WorkBout] = []
    for step in steps:
        if step.kind == "active":
            bout = by_start.get(step.start_sec)
            if bout is not None:
                current.append(bout)
        elif step.kind not in ("recovery", "rest") and current:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def _merge_singletons(sets: list[list[WorkBout]]) -> list[list[WorkBout]]:
    """Merge any 1-bout sets into the nearest neighbor.

    Forward pass: merge singletons into the previous set.
    Then if the first set is still a singleton, merge it into the second set.
    """
    if len(sets) <= 1:
        return sets

    # Forward pass: if a set has 1 bout, absorb it into the previous set
    result: list[list[WorkBout]] = [sets[0]]
    for s in sets[1:]:
        if len(s) == 1:
            result[-1] = result[-1] + s
        else:
            result.append(s)

    # If the first set is still a singleton and there's a next set, push it forward
    if len(result) >= 2 and len(result[0]) == 1:
        result[1] = result[0] + result[1]
        result = result[1:]

    return result


def _group_into_sets(bouts: list[WorkBout]) -> list[list[WorkBout]]:
    """Group consecutive work bouts into comparable sets.

    Split rules (applied sequentially):
    1. Long recovery gap: if recovery between bout N and N+1 >= 3x median recovery
       duration of all gaps, split there.
    2. Band shift: if bout N+1 has a different dominant_band than the majority
       of the current set so far, split there.
    3. Large duration change: within each set from rules 1-2, if a bout's duration
       differs from the set's median duration by > 50%, split there.

    A split that would create a 1-bout set is not applied (merged into neighbor).
    If <= 2 bouts total, return them as one set.
    """
    if len(bouts) <= 2:
        return [list(bouts)]

    split_points: set[int] = set()

    # Compute recovery gaps: gap[i] = start of bout[i+1] - end of bout[i]
    gaps = [bouts[i + 1].start_sec - bouts[i].end_sec for i in range(len(bouts) - 1)]

    # Rule 1: Long recovery gap >= 3 * median gap
    if gaps:
        median_gap = statistics.median(gaps)
        threshold = 3 * median_gap
        for i, gap in enumerate(gaps):
            if gap >= threshold:
                split_points.add(i)

    # Rule 2: intensity-band shift — track the majority band of the current group.
    current_group_bands: list[str] = [bouts[0].dominant_band]
    for i in range(1, len(bouts)):
        # Skip if already splitting here (from rule 1)
        if i - 1 in split_points:
            current_group_bands = [bouts[i].dominant_band]
            continue
        majority_band = most_common_band(current_group_bands)
        if bouts[i].dominant_band != majority_band:
            split_points.add(i - 1)
            current_group_bands = [bouts[i].dominant_band]
        else:
            current_group_bands.append(bouts[i].dominant_band)

    # Apply rules 1 & 2 splits to get preliminary groups
    preliminary = _apply_splits(bouts, split_points)

    # Rule 3: Large duration change within each group (>50% from running sub-group median)
    # Walk through each group; when a new bout's duration differs from the current
    # sub-group's median by > 50%, emit the current sub-group and start a new one.
    final_groups: list[list[WorkBout]] = []
    for group in preliminary:
        if len(group) <= 2:
            final_groups.append(group)
            continue
        sub: list[WorkBout] = [group[0]]
        for j in range(1, len(group)):
            sub_med = statistics.median(b.duration_seconds for b in sub)
            new_dur = group[j].duration_seconds
            if sub_med > 0 and abs(new_dur - sub_med) / sub_med > 0.5:
                final_groups.append(sub)
                sub = [group[j]]
            else:
                sub.append(group[j])
        if sub:
            final_groups.append(sub)

    return _merge_singletons(final_groups)


# ---------------------------------------------------------------------------
# Set aggregates
# ---------------------------------------------------------------------------


def most_common_band(bands: list[str]) -> str:
    """A set's band: the one most of its efforts were in, a tie going to the band seen first.

    ``Counter.most_common`` keeps first-seen order among equal counts, so the answer is the set's
    own. A Python ``set``'s order never decides it: string hashing changes that order per process,
    and a logged swim read a different band on each of three runs (WORKLOG D43). A swim report's
    sets take the same rule (``swim_report.build_interval_analysis``). ``bands`` is not empty.
    """
    return Counter(bands).most_common(1)[0][0]


def _compute_set_aggregates(
    bouts: list[BoutAnalysis],
    recoveries: list[RecoveryAnalysis],
    dominant_band: str,
) -> SetAggregates:
    """Compute aggregate metrics across all bouts and recoveries in a set."""
    rep_count = len(bouts)

    # Collect per-bout outputs based on output_source
    outputs: list[float] = []
    for bout in bouts:
        src = bout.quality.output_source
        if src == "power" and bout.avg_power is not None:
            outputs.append(float(bout.avg_power))
        elif src == "speed" and bout.avg_speed is not None:
            outputs.append(bout.avg_speed)

    # repeatability_cv: requires >= 3 outputs
    repeatability_cv: float | None = _cv(outputs) if len(outputs) >= 3 else None

    # fade_pct: requires >= 2 outputs
    fade_pct: float | None = None
    if len(outputs) >= 2 and outputs[0] != 0:
        fade_pct = round(100 * (outputs[-1] - outputs[0]) / outputs[0], 1)

    # interval_pace_stdev: requires >= 3 outputs
    interval_pace_stdev: float | None = None
    if len(outputs) >= 3:
        interval_pace_stdev = round(statistics.stdev(outputs), 2)

    # Collect pre_hr values from bouts
    pre_hrs = [b.pre_hr for b in bouts if b.pre_hr is not None]

    # pre_hr_creep_total: requires >= 2 bouts with pre_hr
    pre_hr_creep_total: int | None = None
    if len(pre_hrs) >= 2:
        pre_hr_creep_total = pre_hrs[-1] - pre_hrs[0]

    # pre_hr_creep_slope: requires >= 3 bouts with pre_hr
    pre_hr_creep_slope: float | None = None
    if len(pre_hrs) >= 3:
        pre_hr_creep_slope = _linear_slope([float(h) for h in pre_hrs])

    # Collect efficiency_index values from bouts
    eis = [b.efficiency_index for b in bouts if b.efficiency_index is not None]

    # efficiency_decline_pct: requires >= 2 bouts with efficiency_index
    efficiency_decline_pct: float | None = None
    if len(eis) >= 2 and eis[0] != 0:
        efficiency_decline_pct = round(100 * (eis[-1] - eis[0]) / eis[0], 1)

    # Collect hrr30 values from recoveries
    hrr30s = [r.hrr30 for r in recoveries if r.hrr30 is not None]

    # hrr_slope: requires >= 3 recoveries with hrr30
    hrr_slope: float | None = None
    if len(hrr30s) >= 3:
        hrr_slope = _linear_slope([float(h) for h in hrr30s])

    # time_above_90_hrmax_sec: requires stream data, filled by caller
    time_above_90_hrmax_sec: int | None = None

    return SetAggregates(
        rep_count=rep_count,
        dominant_band=dominant_band,
        repeatability_cv=repeatability_cv,
        fade_pct=fade_pct,
        interval_pace_stdev=interval_pace_stdev,
        pre_hr_creep_slope=pre_hr_creep_slope,
        pre_hr_creep_total=pre_hr_creep_total,
        efficiency_decline_pct=efficiency_decline_pct,
        hrr_slope=hrr_slope,
        time_above_90_hrmax_sec=time_above_90_hrmax_sec,
    )


# ---------------------------------------------------------------------------
# Top-level orchestrator
# ---------------------------------------------------------------------------


def compute_interval_analytics(
    records: list["FitRecord"],
    bout_result: "BoutDetectorResult",
    athlete_metrics: dict,
    sport_type: SportType,
) -> IntervalAnalysis | None:
    """Compute interval analytics from FIT streams and detected bouts.

    ``athlete_metrics`` is the load dict (`zones_view.build_threshold_dict` plus
    ``resting_hr``); the sport's HR max is read from its per-sport key
    (``max_hr_bike`` / ``max_hr_run``) and ``time_above_90_hrmax_sec`` stays
    None when that anchor is absent.

    Bouts from the watch's own steps (``bout_result.watch_steps``, WP15) are the watch's
    statement of the session's structure, so none of the gates below applies to them: every
    active step is a bout whatever its length (four 20 s strides stay four bouts), the sets are
    the watch's (:func:`_watch_sets`), and the analysis exists whatever the structure, its
    ``watch_steps`` holding every step. Otherwise it returns None if:
    - Sport is not RUN or BIKE
    - Session structure is continuous or stochastic
    - Fewer than 2 work bouts >= 30s
    """
    if sport_type not in (SportType.RUN, SportType.BIKE):
        return None

    steps = bout_result.watch_steps
    if steps:
        work_bouts = list(bout_result.work_bouts)
    else:
        if bout_result.structure in ("continuous", "stochastic"):
            return None

        # Filter micro-bouts (< 30s) — they're surges/noise, not intervals
        _MIN_BOUT_DURATION = 30
        work_bouts = [b for b in bout_result.work_bouts if b.duration_seconds >= _MIN_BOUT_DURATION]
        if len(work_bouts) < 2:
            return None

    streams = _extract_streams(records)
    ftp = athlete_metrics.get("ftp")
    resting_hr = athlete_metrics.get("resting_hr")
    hrmax = athlete_metrics.get(_HR_MAX_KEY[sport_type])

    # Validate resting_hr
    if resting_hr is not None and resting_hr <= 30:
        resting_hr = None

    # Determine output source
    if sport_type == SportType.BIKE:
        has_power = any(p is not None for p in streams.power)
        if has_power:
            output_source = "power"
            output_stream = [float(p) if p is not None else None for p in streams.power]
        else:
            has_speed = any(s is not None for s in streams.speed)
            output_source = "speed" if has_speed else "none"
            output_stream = streams.speed if has_speed else [None] * len(records)
    else:  # RUN
        has_speed = any(s is not None for s in streams.speed)
        output_source = "speed" if has_speed else "none"
        output_stream = streams.speed if has_speed else [None] * len(records)

    # Group bouts into sets: as the watch ran them when it stated its steps, else by the heuristics.
    bout_groups = _watch_sets(work_bouts, steps) if steps else _group_into_sets(work_bouts)

    interval_sets: list[IntervalSet] = []
    for set_idx, group in enumerate(bout_groups):
        set_bouts: list[BoutAnalysis] = []
        set_recoveries: list[RecoveryAnalysis] = []

        for bout_idx, wb in enumerate(group):
            # Grade for this bout
            avg_grade, grade_var = _compute_grade(
                streams.altitude,
                streams.speed,
                wb.start_sec,
                wb.end_sec,
            )

            # Quality
            quality = _assess_bout_quality(
                hr_stream=streams.hr,
                output_stream=output_stream,
                output_source=output_source,
                sport_type=sport_type,
                avg_grade_pct=avg_grade,
                grade_variable=grade_var,
                ftp=ftp,
                start=wb.start_sec,
                end=wb.end_sec,
            )

            # Bout metrics
            bout = _compute_bout_metrics(
                streams=streams,
                start=wb.start_sec,
                end=wb.end_sec,
                order=bout_idx + 1,
                sport_type=sport_type,
                quality=quality,
                lap_distance_m=wb.lap_distance_m,
                duration_s=wb.duration_seconds,
            )
            set_bouts.append(bout)

            # Recovery between this bout and the next
            if bout_idx < len(group) - 1:
                next_wb = group[bout_idx + 1]
                rec = _compute_recovery_metrics(
                    streams=streams,
                    start=wb.end_sec,
                    end=next_wb.start_sec,
                    order=bout_idx + 1,
                    preceding_work_duration=wb.duration_seconds,
                    resting_hr=resting_hr,
                )
                set_recoveries.append(rec)

        # Determine the dominant operational intensity band for the set.
        dominant_band = most_common_band([wb.dominant_band for wb in group])

        # Compute aggregates
        aggregates = _compute_set_aggregates(
            set_bouts,
            set_recoveries,
            dominant_band,
        )

        # Time above 90% HRmax from streams (needs actual stream data)
        if hrmax and hrmax > 0:
            threshold_hr = int(hrmax * 0.90)
            total_above = 0
            for wb in group:
                hr_slice = streams.hr[wb.start_sec : wb.end_sec]
                total_above += sum(1 for h in hr_slice if h is not None and h >= threshold_hr)
            if total_above > 0:
                aggregates.time_above_90_hrmax_sec = total_above

        interval_sets.append(
            IntervalSet(
                set_order=set_idx + 1,
                bouts=set_bouts,
                recoveries=set_recoveries,
                aggregates=aggregates,
            )
        )

    watch_steps = None
    if steps:
        watch_steps = []
        for order, step in enumerate(steps, start=1):
            avg_grade, grade_var = _compute_grade(streams.altitude, streams.speed, step.start_sec, step.end_sec)
            quality = _assess_bout_quality(
                hr_stream=streams.hr,
                output_stream=output_stream,
                output_source=output_source,
                sport_type=sport_type,
                avg_grade_pct=avg_grade,
                grade_variable=grade_var,
                ftp=ftp,
                start=step.start_sec,
                end=step.end_sec,
            )
            summary = _compute_bout_metrics(
                streams=streams,
                start=step.start_sec,
                end=step.end_sec,
                order=order,
                sport_type=sport_type,
                quality=quality,
                lap_distance_m=step.distance_m,
                duration_s=step.duration_seconds if step.duration_seconds > 0 else None,
            )
            watch_steps.append(
                WatchStepAnalysis(
                    order=order,
                    kind=step.kind,
                    start_sec=step.start_sec,
                    end_sec=step.end_sec,
                    duration_sec=summary.duration_sec,
                    distance_m=summary.distance_m,
                    avg_speed=summary.avg_speed,
                    avg_power=summary.avg_power,
                    avg_hr=summary.avg_hr,
                )
            )

    return IntervalAnalysis(sets=interval_sets, watch_steps=watch_steps)
