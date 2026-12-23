"""Rolling-window peak power and best-effort pace calculations.

Both scans return **where** the effort was as well as how big it was. The
position is what makes a peak comparable to another peak: a 20-minute best set
in the first quarter-hour of a ride and one set at hour three are different
observations of different capacities (the capability ledger's ``prior_work``,
and gap 5's durability). It is unrecoverable after the fact — splits locate
laps, not an arbitrary rolling window — so it is captured here, while the
stream is in hand, or not at all.

Each scan reads one unbroken stretch, one sample per second, and never sees a
pause: ``garmin._between_pauses`` cuts the recording there, so no window joins
two efforts with a rest between them. ``start_index`` counts samples of that
stretch; what is stored (``start_offset_s``) is **timer seconds** into the
activity, deliberately *not* the clock of ``ActivitySplit.stream_offset_s``,
which is wall-clock in the gap-filled stream. For preceding work the timer is
the better one: a 40-minute café stop is not work performed.

Ties go to the EARLIEST window, in both scans — a property of the existing
strict comparisons, kept deliberately. Where the same value was produced twice,
crediting the earlier one claims less: it reports the effort as less fatigued,
which is the weaker statement about the athlete's durability.
"""

from typing import NamedTuple

POWER_WINDOWS = {
    "peak_power_5s": 5,
    "peak_power_30s": 30,
    "peak_power_1min": 60,
    "peak_power_3min": 180,
    "peak_power_5min": 300,
    "peak_power_12min": 720,
    "peak_power_20min": 1200,
    "peak_power_60min": 3600,
}

PACE_DISTANCES = {
    "400m": 400.0,
    "800m": 800.0,
    "1km": 1000.0,
    "1mile": 1609.0,
    "3km": 3000.0,
    "5km": 5000.0,
    "10km": 10000.0,
}

#: The longest pause that stays inside a peak window, as time with 0 W and no distance. A longer one
#: cuts the recording there and no window crosses it: the athlete rested on it, so the efforts either
#: side are two (reps with the watch stopped between them were once stored as one long best). A stop
#: this short is a double press or the rounding of the file's elapsed time against its timer, and
#: counted as time it can only make an effort read slower. An engineering bound (D308).
PEAK_PAUSE_S = 5


class PeakWindow(NamedTuple):
    """One best effort: its value, and where in the activity it happened.

    ``start_index`` is **seconds before the effort began** (see the module
    docstring). A missing peak is ``None`` — never a zero-valued
    window, because 0 is a legitimate offset meaning "started immediately".

    The two scans bound their window half-open in opposite directions, which
    makes them differ by one sample: a power window covers samples
    ``[start_index, start_index + duration)``, while a pace window accumulates
    distance *after* its start marker and so covers
    ``(start_index, start_index + elapsed]``. Both therefore mean the same thing
    — how much active work preceded the effort — and the one-second difference is
    far below the resolution anything reads this at (prior work is bucketed in
    minutes).
    """

    value: float
    start_index: int


def compute_peak_powers(power_stream: list[int]) -> dict[str, PeakWindow | None]:
    """Best rolling average power for standard durations, with its start offset.

    Uses a sliding window over per-second power values.
    Returns None for windows longer than the available data.
    """
    results: dict[str, PeakWindow | None] = {k: None for k in POWER_WINDOWS}
    n = len(power_stream)
    if n == 0:
        return results
    for key, window in POWER_WINDOWS.items():
        if n < window:
            continue
        window_sum = sum(power_stream[:window])
        best = window_sum
        best_start = 0
        for i in range(1, n - window + 1):
            window_sum += power_stream[i + window - 1] - power_stream[i - 1]
            if window_sum > best:
                best = window_sum
                best_start = i
        results[key] = PeakWindow(value=round(best / window), start_index=best_start)
    return results


def compute_peak_paces(records: list[dict]) -> dict[str, PeakWindow | None]:
    """Best-effort times for standard distances, with each one's start offset.

    Uses a two-pointer scan over cumulative distance. ``value`` is seconds
    (float); None if the activity didn't cover the distance.
    """
    results: dict[str, PeakWindow | None] = {k: None for k in PACE_DISTANCES}
    n = len(records)
    if n == 0:
        return results
    cum_dist = [r["distance_accum"] for r in records]
    total_distance = cum_dist[-1] if cum_dist else 0
    for key, target_m in PACE_DISTANCES.items():
        if total_distance < target_m:
            continue
        best_time: float | None = None
        best_start = 0
        start = 0
        for end in range(1, n):
            while start < end and (cum_dist[end] - cum_dist[start]) >= target_m:
                elapsed = end - start
                if best_time is None or elapsed < best_time:
                    best_time = elapsed
                    best_start = start
                start += 1
        if best_time is not None:
            results[key] = PeakWindow(value=best_time, start_index=best_start)
    return results
