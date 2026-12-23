"""Reps read off a recording's own shape, with no threshold.

A rep is a stretch that stands clearly above the easier riding or running on both sides of it. The
reader works in two steps, and the second does not care where the stretches came from:

1. :func:`stream_levels` cuts a per-second output stream (power, speed) into the levels it was
   ridden or run at: neighbouring stretches are joined, cheapest first, until the next join would
   cost more than the stream's own noise explains. A trainer's steps come out to the second; an
   outdoor ride's traffic and rolling terrain stay one level.
2. :func:`find_reps` keeps the levels that are hills: joined with every neighbour less than
   :data:`CONTRAST` away, and higher than what is left on both sides, with a real recovery between
   them. Pressed laps go straight to this step, each lap one level.

Contrast and not a line in watts is what makes a rep: a 3 x 10 min sweet spot whose recoveries stay
above LT1 is three reps, and an endurance ride that crosses LT1 at every traffic light is none.
"""

from __future__ import annotations

import heapq
import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass

#: The stream is averaged over bins of this many seconds before it is cut; each edge is then moved
#: to its own second (:func:`_sharpen`).
_BIN_S = 5

#: How far below a rep the riding or running on both sides of it lies, as a share of the rep's
#: output.
CONTRAST = 0.13

#: The share of the typical moving output under which the athlete is not riding or running: a
#: standing stop, a coast, on a run a walk.
_MOVING = {"power": 0.35, "speed": 0.6}

#: The shortest recovery between two reps, as a share of the shorter one: 20 s splits 40 s efforts
#: and not two halves of a 20 min one.
_MIN_RECOVERY_SHARE = 0.08

#: The penalty of one cut, in units of log(bins) x the stream's long-run variance.
_PENALTY = 3.0
#: ... and its floor, in seconds x (share of typical output) squared: a 10 s step of a third.
_PENALTY_FLOOR = 1.0
#: How many bins of autocorrelation the long-run variance counts (30 s).
_NOISE_LAGS = 6


@dataclass(frozen=True)
class Level:
    """``[start, end)`` seconds of the stream at one ``mean`` output over ``readings`` seconds."""

    start: int
    end: int
    mean: float
    readings: int

    @property
    def seconds(self) -> int:
        return self.end - self.start


def _join(levels: Sequence[Level]) -> Level:
    readings = sum(level.readings for level in levels)
    mean = sum(level.mean * level.readings for level in levels) / readings if readings else 0.0
    return Level(levels[0].start, levels[-1].end, mean, readings)


def typical_output(values: Sequence[float | None], metric: str) -> float:
    """The session's typical moving output, the unit the noise is read in: the median of the seconds
    the athlete was moving, moving judged against the median of the seconds above zero."""
    positive = [v for v in values if v is not None and v > 0]
    if not positive:
        return 0.0
    floor = _MOVING[metric] * statistics.median(positive)
    return statistics.median(v for v in positive if v >= floor)


def stream_levels(values: Sequence[float | None], unit: float) -> list[Level]:
    """The levels ``values`` was held at, in order, covering every second with a reading.

    ``values`` holds one output per second, None where the second has no reading (it is passed
    over); a pause is a 0. ``unit`` is :func:`typical_output`. The noise is measured on the first
    cut's own residuals and the cut repeated until it settles, so the penalty grows with how long
    the stream's swings last and not only with their size: outdoor power needs that.
    """
    bins: list[Level] = []
    for start in range(0, len(values), _BIN_S):
        seconds = [v / unit for v in values[start:start + _BIN_S] if v is not None]
        if seconds:
            bins.append(Level(start, min(start + _BIN_S, len(values)), statistics.fmean(seconds), len(seconds)))
    if not bins:
        return []
    weight = _PENALTY * math.log(max(len(bins), 2))
    variance = _step_variance(bins)
    cuts = _cut(bins, max(_PENALTY_FLOOR, weight * variance))
    for _ in range(8):
        measured = _long_run_variance(bins, cuts)
        if measured <= variance * 1.02:
            break
        variance = measured
        cuts = _cut(bins, max(_PENALTY_FLOOR, weight * variance))
    levels = [_join(bins[a:b]) for a, b in zip(cuts, [*cuts[1:], len(bins)])]
    return [Level(x.start, x.end, x.mean * unit, x.readings) for x in _sharpen(values, unit, levels)]


def _step_variance(bins: list[Level]) -> float:
    """The variance of one second's reading from the typical step between neighbouring bins."""
    steps = sorted(abs(b.mean - a.mean) for a, b in zip(bins, bins[1:]))
    return (steps[len(steps) // 2] / 0.6745) ** 2 / 2 * _BIN_S if steps else 0.0


def _long_run_variance(bins: list[Level], cuts: list[int]) -> float:
    """The variance of one second's reading inside the cut levels, its autocorrelation counted
    (Bartlett weights over :data:`_NOISE_LAGS` bins)."""
    sums = [0.0] * (_NOISE_LAGS + 1)
    for a, b in zip(cuts, [*cuts[1:], len(bins)]):
        mean = _join(bins[a:b]).mean
        rest = [x.mean - mean for x in bins[a:b]]
        for lag in range(_NOISE_LAGS + 1):
            sums[lag] += sum(x * y for x, y in zip(rest, rest[lag:]))
    long_run = sums[0] + 2 * sum((1 - lag / (_NOISE_LAGS + 1)) * sums[lag] for lag in range(1, _NOISE_LAGS + 1))
    return max(sums[0], long_run) / len(bins) * _BIN_S


def _cut(bins: list[Level], penalty: float) -> list[int]:
    """Where each level begins, as indices into ``bins``: neighbours joined, the pair whose join
    adds the least squared error first, until the next join would add ``penalty`` or more."""
    n = len(bins)
    total = [b.mean * b.readings for b in bins]
    count = [b.readings for b in bins]
    after = [*range(1, n), -1]
    before = [*range(-1, n - 1)]
    version = [0] * n

    def cost(i: int, j: int) -> float:
        gap = total[i] / count[i] - total[j] / count[j]
        return count[i] * count[j] / (count[i] + count[j]) * gap * gap

    heap = [(cost(i, i + 1), i, i + 1, 0, 0) for i in range(n - 1)]
    heapq.heapify(heap)
    while heap:
        added, i, j, seen_i, seen_j = heapq.heappop(heap)
        if version[i] != seen_i or version[j] != seen_j:
            continue
        if added >= penalty:
            break
        total[i] += total[j]
        count[i] += count[j]
        version[i] += 1
        version[j] = -1
        after[i] = after[j]
        if after[i] >= 0:
            before[after[i]] = i
            heapq.heappush(heap, (cost(i, after[i]), i, after[i], version[i], version[after[i]]))
        if before[i] >= 0:
            heapq.heappush(heap, (cost(before[i], i), before[i], i, version[before[i]], version[i]))
    return [i for i in range(n) if version[i] >= 0]


def _sharpen(values: Sequence[float | None], unit: float, levels: list[Level]) -> list[Level]:
    """Each edge between two levels moved to the second, within two bins, that splits the readings
    around it best."""
    edges = [level.start for level in levels[1:]]
    for k, edge in enumerate(edges):
        left, right = levels[k].mean, levels[k + 1].mean
        low = max(levels[k].start + 1, edge - 2 * _BIN_S)
        high = min(levels[k + 1].end - 1, edge + 2 * _BIN_S)
        error = best = 0.0
        for second in range(low, high):
            value = values[second]
            if value is not None:
                error += (value / unit - left) ** 2 - (value / unit - right) ** 2
            if second == low or error < best:
                best, edges[k] = error, second + 1
    bounds = [levels[0].start, *edges, levels[-1].end]
    out = []
    for start, end in zip(bounds, bounds[1:]):
        seconds = [v / unit for v in values[start:end] if v is not None]
        out.append(Level(start, end, statistics.fmean(seconds) if seconds else 0.0, len(seconds)))
    return out


def _apart(a: Level, b: Level) -> float:
    """How far apart two levels are, as a share of the higher one."""
    higher = max(a.mean, b.mean)
    return abs(a.mean - b.mean) / higher if higher > 0 else 0.0


def _peaks(levels: Sequence[Level]) -> list[int]:
    """The levels higher than both their neighbours, as indices."""
    last = len(levels) - 1
    return [
        i for i, level in enumerate(levels)
        if (i == 0 or levels[i - 1].mean < level.mean) and (i == last or levels[i + 1].mean < level.mean)
    ]


def find_reps(levels: Sequence[Level], unit: float, metric: str, least: float = 0.0) -> list[Level]:
    """The reps among ``levels`` (a stream's, :func:`stream_levels`, or one per pressed lap).

    Neighbours closer than :data:`CONTRAST` are joined, closest first; then two peaks with too
    short a recovery between them (:data:`_MIN_RECOVERY_SHARE`) are joined over it. A peak that is
    left is a rep when it reaches ``least`` and stands :data:`CONTRAST` above the session's easy
    moving level too: a steady run cut by three standing stops has peaks and no reps.
    """
    hills = [level for level in levels if level.readings]
    while len(hills) > 1:
        k = min(range(len(hills) - 1), key=lambda i: _apart(hills[i], hills[i + 1]))
        if _apart(hills[k], hills[k + 1]) < CONTRAST:
            hills[k:k + 2] = [_join(hills[k:k + 2])]
            continue
        peaks = _peaks(hills)
        gaps = []
        for i, j in zip(peaks, peaks[1:]):
            lower = min(hills[i], hills[j], key=lambda h: h.mean)
            rest = sum(h.seconds for h in hills[i + 1:j] if h.mean < lower.mean and _apart(h, lower) >= CONTRAST)
            gaps.append((rest / min(hills[i].seconds, hills[j].seconds), i, j))
        share, i, j = min(gaps, default=(1.0, 0, 0))
        if share >= _MIN_RECOVERY_SHARE:
            break
        hills[i:j + 1] = [_join(hills[i:j + 1])]
    floor = _MOVING[metric] * unit
    moving = sorted((h for h in hills if h.mean >= floor), key=lambda h: h.mean)
    if not moving:
        return []
    enough = min(300.0, 0.1 * sum(h.readings for h in moving))
    held = 0
    easy = moving[-1]
    for hill in moving:
        held += hill.readings
        if held >= enough:
            easy = hill
            break
    return [hills[i] for i in _peaks(hills)
            if hills[i].mean >= least and hills[i].mean > easy.mean and _apart(hills[i], easy) >= CONTRAST]
