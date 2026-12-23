"""Steady stretches of a recording: what the personal heart-rate model (:mod:`.personal`) is fitted to and scored on.

A stretch is steady while the output's rolling :data:`SMOOTH_S` mean keeps its largest value within
:data:`SPREAD` of its smallest, with no pause or recording hole inside. It is read from the stored stream alone,
never from the detected bouts or the laps, so a change of either leaves the model's rows as they were. The longest
stretch of the recording is taken first, then the longest of what is left on each side; one of at least
``expected.MIN_STEADY_SECONDS`` is a row, its heart rate and output the means from ``expected.SCORED_FROM_SECONDS``
to its end (V-A1), the portion the expected range is judged on.

A run's speed is read as its flat equivalent: the speed times Minetti's cost of running at the stretch's net grade
over the cost on the level (E-S163). A net 2 % moves the cost by 10 to 11 %, about 7-8 bpm at an easy pace, more
than the model's own error; a run whose stretch has no altitude or distance has no flat equivalent and is no row.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass

from traen.analytics.response.expected import MIN_STEADY_SECONDS, SCORED_FROM_SECONDS, scored_mean

#: The output is read as a rolling mean over this long: about one time constant of heart rate (E-S63), so a
#: coast or a surge the heart does not follow does not end a stretch.
SMOOTH_S = 60
#: The largest rolling mean of a stretch over its smallest, less one. Heuristics: a run's pace is held closer than
#: a ride's power.
SPREAD = {"bike": 0.20, "run": 0.12}
#: Beyond this net grade a stretch is a climb or a descent, not a steady run: no row (heuristic).
MAX_NET_GRADE = 0.04
#: The share of a rolling window's bins that must hold a heart rate.
_HR_SHARE = 0.8


@dataclass(frozen=True, slots=True)
class Stretch:
    """One steady stretch, in seconds from the recording's start (``start_s`` to ``end_s``)."""

    start_s: int
    end_s: int
    #: The mean heart rate and output of the scored portion; a run's output is its flat-equivalent speed.
    hr: float
    output: float
    #: Minutes of recorded movement before the middle of the scored portion: pauses are not drift (E-S226).
    active_minutes: float
    #: The run's net grade over the scored portion (rise over run); None on a ride.
    grade: float | None = None

    @property
    def seconds(self) -> int:
        return self.end_s - self.start_s

    @property
    def bout_minutes(self) -> float:
        """Minutes from the stretch's start to the middle of its scored portion."""
        return (self.seconds + SCORED_FROM_SECONDS) / 120.0


def running_cost(grade: float) -> float:
    """Minetti 2002's energy cost of running a metre at ``grade`` (rise over run), J/kg/m (E-S163)."""
    i = grade
    return 155.4 * i**5 - 30.4 * i**4 - 43.3 * i**3 + 46.3 * i**2 + 19.5 * i + 3.6


def _rolling(output: Sequence[float | None], hr: Sequence[float | None], size: int) -> list[float | None]:
    """The output's mean over each window of ``size`` bins; None where a bin has none, or heart rate is missing."""
    out: list[float | None] = []
    for i in range(len(output) - size + 1):
        window = output[i : i + size]
        held = sum(1 for v in hr[i : i + size] if v)
        out.append(None if any(v is None for v in window) or held < _HR_SHARE * size else sum(window) / size)
    return out


def _longest(means: Sequence[float | None], first: int, last: int, ratio: float) -> tuple[int, int] | None:
    """The longest ``[i, j]`` within ``first..last`` whose largest mean is at most ``ratio`` times its smallest."""
    best: tuple[int, int] | None = None
    low: deque[int] = deque()
    high: deque[int] = deque()
    start = first
    for j in range(first, last + 1):
        value = means[j]
        if value is None or value <= 0:
            low.clear()
            high.clear()
            start = j + 1
            continue
        while low and means[low[-1]] >= value:
            low.pop()
        while high and means[high[-1]] <= value:
            high.pop()
        low.append(j)
        high.append(j)
        while means[high[0]] > ratio * means[low[0]]:
            start += 1
            if low[0] < start:
                low.popleft()
            if high[0] < start:
                high.popleft()
        if best is None or j - start > best[1] - best[0]:
            best = (start, j)
    return best


def steady_stretches(
    sport: str, channels: dict[str, list[float | None]], step_s: int
) -> list[Stretch]:
    """Every steady stretch of a ride (``power``) or a run (``speed``), earliest first; none without heart rate or
    the sport's output."""
    output, hr = channels.get("power" if sport == "bike" else "speed"), channels.get("hr")
    if not output or not hr or sport not in SPREAD:
        return []
    size = max(1, SMOOTH_S // step_s)
    means = _rolling(output, hr, size)
    need = int(MIN_STEADY_SECONDS) // step_s - size  # rolling windows past the first in a six-minute stretch
    moving = [0]
    for value in output:
        moving.append(moving[-1] + (1 if value is not None and value > 0 else 0))
    found: list[Stretch] = []
    spans = [(0, len(means) - 1)]
    while spans:
        first, last = spans.pop()
        best = _longest(means, first, last, 1.0 + SPREAD[sport]) if last - first >= need else None
        if best is None or best[1] - best[0] < need:
            continue
        i, j = _trimmed(output, best[0], best[1] + size, SPREAD[sport])
        spans += [(first, i - size), (j, last)]
        stretch = _row(sport, channels, output, hr, step_s, i, j, moving) if j - i >= need + size else None
        if stretch is not None:
            found.append(stretch)
    return sorted(found, key=lambda s: s.start_s)


def _trimmed(output, i: int, j: int, spread: float) -> tuple[int, int]:
    """``i..j`` without the edge bins outside the stretch's own band: a rolling mean takes in a few seconds of the
    change before it moves out of the band."""
    level = sum(output[i:j]) / (j - i)

    def outside(value: float) -> bool:
        return abs(value - level) > spread * level

    while j - i > 1 and outside(output[i]):
        i += 1
    while j - i > 1 and outside(output[j - 1]):
        j -= 1
    return i, j


def _row(sport, channels, output, hr, step_s, i, j, moving) -> Stretch | None:
    """The stretch over the bins ``i..j``; None where its scored portion cannot be read."""
    start, end = i * step_s, j * step_s
    beat, level = scored_mean(hr, step_s, start, end), scored_mean(output, step_s, start, end)
    if beat is None or level is None:
        return None
    first = i + int(SCORED_FROM_SECONDS) // step_s
    grade = None
    if sport == "run":
        grade = _net_grade(channels, first, j - 1)
        if grade is None or abs(grade) > MAX_NET_GRADE:
            return None
        level *= running_cost(grade) / running_cost(0.0)
    middle = (moving[first] + moving[j]) / 2.0
    return Stretch(start_s=start, end_s=end, hr=beat, output=level, active_minutes=middle * step_s / 60.0, grade=grade)


def _net_grade(channels, first: int, last: int) -> float | None:
    altitude, distance = channels.get("altitude"), channels.get("distance")
    if not altitude or not distance:
        return None
    ends = [(altitude[k], distance[k]) for k in (first, last)]
    if any(a is None or d is None for a, d in ends) or ends[1][1] - ends[0][1] <= 0:
        return None
    return (ends[1][0] - ends[0][0]) / (ends[1][1] - ends[0][1])
