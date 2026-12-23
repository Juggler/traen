"""Reps read off a recording's own shape.

A rep is a stretch that stands clearly above the easier riding or running on both sides of it. The
reader works in two steps, and the second does not care where the stretches came from:

1. :func:`stream_levels` cuts a per-second output stream (power, speed) into the levels it was
   ridden or run at: neighbouring stretches are joined, cheapest first, until the next join would
   cost more than the stream's own noise explains. A trainer's steps come out to the second; an
   outdoor ride's traffic and rolling terrain stay one level.
2. :func:`find_reps` keeps the levels that are hills: joined with every neighbour less than
   :data:`CONTRAST` away, and higher than what is left on both sides, with a real recovery between
   them. Pressed laps go straight to this step, each lap one level.

Contrast finds a rep and tells where it begins and ends; the tempo line, where the athlete has one,
only says whether an effort was work at all (``least``). So a 3 x 10 min sweet spot whose recoveries
stay above LT1 is three reps, and an endurance ride that crosses LT1 at every traffic light is none.

The numbers here are traen's own, set on simulated and recorded sessions (E-S258 to E-S261).
"""

from __future__ import annotations

import heapq
import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, replace

#: The stream is averaged over bins of this many seconds before it is cut; each edge is then moved
#: to its own second (:func:`_sharpen`).
_BIN_S = 5

#: How far below a rep the riding or running on both sides of it lies, as a share of the rep's
#: output.
CONTRAST = 0.13

#: The share of the typical moving output under which the athlete is not riding or running: a
#: standing stop, a coast, on a run a walk ...
_MOVING = {"power": 0.2, "speed": 0.6}
#: ... which no running is slower than, however fast the reps that set what is typical (m/s).
_WALK = 2.0

#: The shortest recovery between two reps, as a share of the shorter one ...
_RECOVERY_SHARE = 0.08
#: ... and in seconds, so that a coast through a corner does not split a 4 min rep, unless a quarter of
#: the shorter rep is less (45/15 s).
_RECOVERY_S = 20

#: The longest standing rest in a set with nothing easy ridden or run beside it: ten minutes. A stop
#: longer than that is a cafe's, not a set's.
_LONGEST_REST = 600

#: A level at most this long that lies between its two neighbours is the change from one to the other,
#: not a level: a pick-up, or a grade that is smoothed over 100 m (``stream_builder.derive_grade``).
_CHANGE_S = 40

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


def join(levels: Sequence[Level]) -> Level:
    readings = sum(level.readings for level in levels)
    mean = sum(level.mean * level.readings for level in levels) / readings if readings else 0.0
    return Level(levels[0].start, levels[-1].end, mean, readings)


def least_recovery(one: float, two: float) -> float:
    """The seconds of recovery that part two reps of ``one`` and ``two`` seconds."""
    shorter = min(one, two)
    return max(_RECOVERY_SHARE * shorter, min(_RECOVERY_S, shorter / 4))


def shows(rep_s: float, recovery_s: float, contrast: float) -> bool:
    """Whether a rep of ``rep_s`` seconds with ``recovery_s`` of recovery, ``contrast`` below it as a
    share of its output, comes out of an indoor recording as one of its reps: 15/15 s has to fall by
    about 37 %, 30/30 s by 26 %, and reps of 2 min or more by :data:`CONTRAST`."""
    cost = rep_s * recovery_s / (rep_s + recovery_s) * contrast ** 2
    return recovery_s >= least_recovery(rep_s, rep_s) and contrast >= CONTRAST and cost >= _PENALTY_FLOOR


def level_speed(speed: float, grade: float | None) -> float:
    """The level speed that costs what ``speed`` costs on ``grade`` percent (Minetti's fit of the
    energy cost of running, E-S163), so that a hill rep stands out and a downhill does not. Read for
    finding reps only: the pace shown is the pace run. The grade is held inside -10 to +25 %, where
    the fit is monotonic."""
    if grade is None:
        return speed
    i = min(max(grade, -10.0), 25.0) / 100
    return speed * (155.4 * i**5 - 30.4 * i**4 - 43.3 * i**3 + 46.3 * i**2 + 19.5 * i + 3.6) / 3.6


def moving_floor(unit: float, metric: str) -> float:
    """The output under which the athlete stood, coasted or walked (:data:`_MOVING`, :data:`_WALK`)."""
    floor = _MOVING[metric] * unit
    return min(floor, _WALK) if metric == "speed" else floor


def typical_output(values: Sequence[float | None], metric: str) -> float:
    """The session's typical moving output, the unit the noise is read in: the median of the seconds
    the athlete was moving, moving judged against the median of the seconds above zero."""
    positive = [v for v in values if v is not None and v > 0]
    if not positive:
        return 0.0
    floor = moving_floor(statistics.median(positive), metric)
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
    levels = [join(bins[a:b]) for a, b in zip(cuts, [*cuts[1:], len(bins)])]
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
        mean = join(bins[a:b]).mean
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
    """The levels without the changes between them (:data:`_CHANGE_S`), each edge moved to the second,
    within the change and two bins either side, that splits the readings around it best."""
    held = [levels[0]] + [
        x for before, x, after in zip(levels, levels[1:], levels[2:])
        if x.seconds > _CHANGE_S or not min(before.mean, after.mean) < x.mean < max(before.mean, after.mean)
    ] + levels[1:][-1:]
    edges = [levels[0].start]
    for left, right in zip(held, held[1:]):
        low = max(edges[-1] + 1, left.start + 1, left.end - 2 * _BIN_S)
        high = min(right.end - 1, right.start + 2 * _BIN_S)
        edge, error, best = right.start, 0.0, math.inf
        for second in range(low, high):
            value = values[second]
            if value is not None:
                error += (value / unit - left.mean) ** 2 - (value / unit - right.mean) ** 2
            if error < best:
                edge, best = second + 1, error
        edges.append(edge)
    out = []
    for start, end in zip(edges, [*edges[1:], levels[-1].end]):
        seconds = [v / unit for v in values[start:end] if v is not None]
        out.append(Level(start, end, statistics.fmean(seconds) if seconds else 0.0, len(seconds)))
    return out


def apart(a: Level, b: Level) -> float:
    """How far apart two levels are, as a share of the higher one."""
    higher = max(a.mean, b.mean)
    return abs(a.mean - b.mean) / higher if higher > 0 else 0.0


def _efforts(levels: Sequence[Level], floor: float, least: float | None) -> list[tuple[int, int]]:
    """The efforts among ``levels`` as index ranges ``[first, last]``: each level higher than both
    its neighbours, with the shoulders that belong to it. A rep can hold a burst (a fast start, a
    kick), and then the burst is the peak and the rep is the whole of it. Between the lowest levels
    on either side, the shoulders are the levels above both those lows and on the peak's side of
    the split in two that leaves the least squared error (a stop read as ``floor``, the least
    moving output: how still the athlete stood says nothing about the rep). A shoulder is work too,
    so it is at ``least`` or above: a warm-up run faster than the recoveries is no part of the
    first rep."""
    n = len(levels)
    peaks = [i for i in range(n)
             if (i == 0 or levels[i - 1].mean < levels[i].mean) and (i == n - 1 or levels[i + 1].mean < levels[i].mean)]
    lows = [min(range(a, b), key=lambda k: levels[k].mean, default=None)
            for a, b in zip([0, *(p + 1 for p in peaks)], [*peaks, n])]
    efforts = []
    for k, peak in enumerate(peaks):
        sides = [side for side in lows[k:k + 2] if side is not None]
        low, high = min([peak, *sides]), max([peak, *sides])
        ranked = sorted((replace(x, mean=max(x.mean, floor)) for x in levels[low:high + 1]), key=lambda x: x.mean)
        best, line = -1.0, levels[peak].mean
        for cut in range(1, len(ranked)):
            under, over = join(ranked[:cut]), join(ranked[cut:])
            split = under.readings * over.readings / (under.readings + over.readings) * (over.mean - under.mean) ** 2
            if split > best:
                best, line = split, ranked[cut].mean
        line = max(line, least or 0.0)

        def shoulder(i: int) -> bool:
            return low <= i <= high and levels[i].mean >= line and all(
                levels[i].mean > levels[side].mean and apart(levels[i], levels[side]) >= CONTRAST for side in sides
            )

        first = last = peak
        while shoulder(first - 1):
            first -= 1
        while shoulder(last + 1):
            last += 1
        efforts.append((first, last))
    return efforts


def _hills(levels: Sequence[Level], floor: float, least: float | None) -> tuple[list[Level], list[Level]]:
    """``(levels, efforts)`` once neighbours closer than :data:`CONTRAST` are joined, closest
    first, and so are two efforts with too short a recovery between them
    (:func:`least_recovery`), over it. Where one of the two is clearly the lower, the recovery joins
    that one alone: a coast in the endurance riding before a rep makes the rep no part of it."""
    hills = [level for level in levels if level.readings]
    while True:
        while len(hills) > 1:
            k = min(range(len(hills) - 1), key=lambda i: apart(hills[i], hills[i + 1]))
            if apart(hills[k], hills[k + 1]) >= CONTRAST:
                break
            hills[k:k + 2] = [join(hills[k:k + 2])]
        ranges = _efforts(hills, floor, least)
        efforts = [join(hills[a:b + 1]) for a, b in ranges]
        gaps = []
        for k, (one, two) in enumerate(zip(efforts, efforts[1:])):
            lower = min(one, two, key=lambda effort: effort.mean)
            between = hills[ranges[k][1] + 1:ranges[k + 1][0]]
            rest = sum(h.seconds for h in between if h.mean < lower.mean and apart(h, lower) >= CONTRAST)
            gaps.append((rest / least_recovery(one.seconds, two.seconds), k))
        share, k = min(gaps, default=(1.0, 0))
        if share >= 1:
            return hills, efforts
        (first, end), (begin, last) = ranges[k], ranges[k + 1]
        one, two = efforts[k], efforts[k + 1]
        if apart(one, two) >= CONTRAST:
            first, last = (first, begin - 1) if one.mean < two.mean else (end + 1, last)
        hills[first:last + 1] = [join(hills[first:last + 1])]


def same_length(a: Level, b: Level) -> bool:
    """Neither half as long again as the other."""
    return max(a.seconds, b.seconds) <= 1.5 * min(a.seconds, b.seconds)


def alike(a: Level, b: Level) -> bool:
    """The same rep again: the same length and the same output."""
    return same_length(a, b) and apart(a, b) < CONTRAST


def rep_sets(reps: Sequence[Level]) -> list[list[Level]]:
    """``reps`` in sets: a new one begins where a rep's length (:func:`same_length`) or output
    (:data:`CONTRAST`) leaves the set's median rep, or after a recovery three times the set's own."""
    sets: list[list[Level]] = []
    for rep in reps:
        current = sets[-1] if sets else []
        middle = sorted(current, key=lambda r: r.seconds)[len(current) // 2] if current else None
        rests = [b.start - a.end for a, b in zip(current, current[1:])]
        if (middle is not None and alike(middle, rep)
                and (not rests or rep.start - current[-1].end < 3 * max(statistics.median(rests), 1))):
            current.append(rep)
        else:
            sets.append([rep])
    return sets


def _rested(group: Sequence[Level]) -> bool:
    """The athlete stood for half a rep or more between the reps of a set, and for :data:`_LONGEST_REST`
    at most: a set of 400s, and neither an easy run that stops at the traffic lights nor a ride with two
    cafe stops."""
    rest = statistics.median(b.start - a.end for a, b in zip(group, group[1:]))
    return statistics.median(rep.seconds for rep in group) <= 2 * rest <= 2 * _LONGEST_REST


def find_reps(levels: Sequence[Level], unit: float, metric: str, least: float | None = None) -> list[Level]:
    """The reps among ``levels`` (a stream's, :func:`stream_levels`, or one per pressed lap).

    An effort (:func:`_hills`) is a rep when it stands :data:`CONTRAST` above the session's easy
    moving level too, and not only above a stop: a steady run cut by three standing stops holds
    efforts and no reps. ``least`` is the output from which work counts as work (the tempo line): a set
    whose median rep stays below it is no set of reps. It is None on a day without a threshold on this
    channel. Then two reps are reps only at twice the contrast, and a single effort is returned for the
    caller to judge, because nothing says how hard it was.

    A session can hold nothing easy to compare with: a track set recorded without its warm-up, or one
    whose recoveries were stood. Then three or more alike efforts are reps when the athlete rested for
    half a rep or more between them (:func:`_rested`), or when they are all there was and at ``least``.
    """
    floor = moving_floor(unit, metric)
    hills, efforts = _hills(levels, floor, least)
    moving = sorted((h for h in hills if h.mean >= floor), key=lambda h: h.mean)
    if not moving:
        return []
    enough = min(300.0, 0.1 * sum(h.seconds for h in moving))
    held = 0
    easy = moving[-1]
    for hill in moving:
        held += hill.seconds
        if held >= enough:
            easy = hill
            break
    efforts = [e for e in efforts if e.mean >= floor]
    above = [e for e in efforts if e.mean > easy.mean and apart(e, easy) >= CONTRAST]
    if least is not None:
        found = [group for group in rep_sets(above) if _middle(group) >= least]
        if not above and len(efforts) >= 3 and len(rep_sets(efforts)) == 1 and _middle(efforts) >= least:
            found = [efforts]
    else:
        found = [
            group for group in rep_sets(above)
            if len(group) != 2 or all(apart(rep, easy) >= 2 * CONTRAST for rep in group)
        ]
    if not found:
        found = [
            group for group in rep_sets(efforts)
            if len(group) >= 3 and _rested(group) and (least is None or _middle(group) >= least)
        ]
    return [rep for group in found for rep in group]


def _middle(group: Sequence[Level]) -> float:
    return statistics.median(rep.mean for rep in group)
