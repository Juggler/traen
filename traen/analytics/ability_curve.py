"""The power curve: what the athlete could hold all out on a day, 5 seconds to 60 minutes on the bike, with a range.

**The level**, stated as 20-minute power, is the geometric mean of three things known before that day, in equal parts
since other weights hardly did better (E-S285):

- the latest all-out effort;
- the average of the all-out efforts of the last :data:`OWN_YEARS` years;
- the best 20 minutes of ordinary training in the last :data:`RECENT_DAYS` days, times the athlete's own margin: the
  median, over their all-out efforts, of how far each stood above the training before it.

An all-out effort below the curve of its morning counts half, unless the athlete said they started it rested. An
all-out effort, a race or a hard session of the last :data:`RECENT_DAYS` days is a floor: they can do at least that. No
single ride lowers the level, a target that was hit least of all; a month with nothing harder than easy riding takes a
third of its fall, which on other riders' records still beat their latest test (E-S285).

**The other durations** are the level times the usual share of 20-minute power (:data:`SHARES`), moved by the
athlete's own all-out effort nearest that duration. An effort shorter than :data:`LONG_FROM` seconds shapes only its
own end: it says little about 20 minutes (E-S285).

**The range** is where a fresh all-out result should land four times in five. It widens with the days since the last
effort and away from the durations the athlete has tested, and narrows as the curve keeps being right.

A pure function of the days before the one it is asked for (E-S185). An estimate on trial (WORKLOG D309): it is no
threshold, sets no zone and scores no load, and ``threshold_state`` does not read it. :attr:`AbilityCurve.judged` is
its record, each all-out effort against the curve of its morning and against the effort before it: what decides
whether it earns more.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from statistics import fmean, median

#: The duration the level is stated at, seconds, and the shortest effort that tells about it.
REFERENCE = 1200
LONG_FROM = 600
#: Usual power at a duration over 20-minute power; straight lines in log-log between (E-S283, E-S284, E-S285).
SHARES = ((5, 3.2), (15, 2.65), (30, 2.2), (60, 1.70), (120, 1.39), (180, 1.28), (300, 1.17), (600, 1.055),
          (REFERENCE, 1.0), (3600, 0.90))
SHORTEST, LONGEST = SHARES[0][0], SHARES[-1][0]
RECENT_DAYS = 28
OWN_YEARS = 3
#: No estimate this many days after the last ride.
IDLE_DAYS = 90
#: A result's spread around the level (log): just after an effort, and what a year without one adds (E-S285).
SPREAD, SPREAD_PER_YEAR = 0.065, 0.05
#: How far athletes stray from the usual shape, per square root of log duration, above and below ``LONG_FROM``.
WALK_LONG, WALK_SHORT = 0.05, 0.10
#: How many efforts the population's spread counts as, against the athlete's own record.
SPREAD_WEIGHT = 4
Z80 = 1.2816
#: The labels (``EffortLabel``) that say a ride was more than ordinary training.
PUSHED = ("all_out", "race", "hard")


@dataclass(frozen=True)
class Ride:
    day: dt.date
    #: Best mean power by duration in seconds.
    bests: Mapping[int, float]
    #: ``EffortLabel``; None where the athlete has not said.
    effort: str | None = None
    fresh: bool | None = None


@dataclass(frozen=True)
class Estimate:
    seconds: int
    watts: float
    low: float
    high: float


@dataclass(frozen=True)
class _Effort:
    """An all-out effort, in logs: a long one's 20-minute power, a short one's distance off the usual shape."""

    day: int
    seconds: int
    value: float
    #: What a long one's own watts stand for as 20-minute power, its height over the training before it, and by how
    #: many spreads the curve of its morning missed it.
    reached: float = 0.0
    margin: float | None = None
    miss: float | None = None


@dataclass(frozen=True)
class Judged:
    """An all-out effort of ten minutes or more against the curve of its morning."""

    day: dt.date
    watts: float
    estimate: Estimate
    #: What the effort before it said of this duration, the rule the curve has to beat.
    latest: float

    @property
    def inside(self) -> bool:
        return self.estimate.low <= self.watts <= self.estimate.high

    @property
    def closer(self) -> bool:
        return abs(self.estimate.watts - self.watts) < abs(self.latest - self.watts)


def share(seconds: float) -> float:
    """The usual power at a duration over that of 20 minutes, log."""
    i = min(max(1, sum(s < seconds for s, _ in SHARES)), len(SHARES) - 1)
    (a, low), (b, high) = SHARES[i - 1], SHARES[i]
    w = math.log(seconds / a) / math.log(b / a)
    return (1 - w) * math.log(low) + w * math.log(high)


def _off_shape(seconds: float) -> float:
    """How far athletes' own shapes stray at a duration, as a variance."""
    if seconds >= LONG_FROM:
        return WALK_LONG ** 2 * abs(math.log(seconds / REFERENCE))
    return WALK_LONG ** 2 * math.log(REFERENCE / LONG_FROM) + WALK_SHORT ** 2 * math.log(LONG_FROM / seconds)


class AbilityCurve:
    """One athlete's rides; :meth:`on` answers for a day from the days before it."""

    def __init__(self, rides: Sequence[Ride]) -> None:
        # A ride's own all-out power says nothing above an hour, below 5 seconds or of a stopped meter.
        logs = [(r, {s: math.log(w) for s, w in r.bests.items() if w > 0 and SHORTEST <= s <= LONGEST})
                for r in sorted(rides, key=lambda r: r.day)]
        self._training = [(r.day.toordinal(), bests[REFERENCE]) for r, bests in logs
                          if r.effort not in PUSHED and REFERENCE in bests]
        self._floors = [(r.day.toordinal(), max(w - share(s) for s, w in bests.items() if s >= LONG_FROM))
                        for r, bests in logs if r.effort in PUSHED and any(s >= LONG_FROM for s in bests)]
        self._ridden = [r.day.toordinal() for r, bests in logs if bests]
        self._long: list[_Effort] = []
        self._short: list[_Effort] = []
        self.judged: list[Judged] = []
        for ride, bests in logs:
            if ride.effort == "all_out":
                self._enter(ride, bests)

    def _enter(self, ride: Ride, bests: Mapping[int, float]) -> None:
        """An all-out ride enters once, at the duration where it stands highest against the curve of its morning."""
        day = ride.day.toordinal()
        level = self._level(day)
        if level is None:
            long = {s: w - share(s) for s, w in bests.items() if s >= LONG_FROM}
            if long:
                seconds = max(long, key=long.__getitem__)
                self._long.append(self._told(day, seconds, long[seconds], long[seconds]))
            return
        gaps = {}
        for seconds, watts in bests.items():
            middle, variance = self._at(day, seconds, level)
            gaps[seconds] = (watts - middle, math.sqrt(variance))
        if not gaps:
            return
        seconds = max(gaps, key=lambda s: gaps[s][0] / gaps[s][1])
        gap, spread = gaps[seconds]
        reached = bests[seconds] - share(seconds)
        counted = reached - (gap / 2 if gap < 0 and ride.fresh is not True else 0)
        if seconds < LONG_FROM:
            self._short.append(_Effort(day, seconds, counted - level))
            return
        [estimate] = self.on(ride.day, [seconds])
        latest = max((e for e in self._long if e.day < day), key=lambda e: e.day).reached
        self.judged.append(Judged(ride.day, math.exp(bests[seconds]), estimate, math.exp(latest + share(seconds))))
        self._long.append(self._told(day, seconds, counted, reached, gap / spread))

    def _told(self, day: int, seconds: int, counted: float, reached: float, miss: float | None = None) -> _Effort:
        """A long effort, its margin over the training before it included."""
        training = self._best_training(day)
        return _Effort(day, seconds, counted, reached, None if training is None else reached - training, miss)

    def _best_training(self, day: int) -> float | None:
        return max((w for d, w in self._training if 0 < day - d <= RECENT_DAYS), default=None)

    def _level(self, day: int) -> float | None:
        """20-minute power on ``day``, log; None before the first long all-out effort and after a layoff."""
        efforts = [e for e in self._long if e.day < day]
        if not efforts or not any(0 < day - d <= IDLE_DAYS for d in self._ridden):
            return None
        latest = efforts[-1].value
        parts = [latest, fmean([e.value for e in efforts if day - e.day <= 365 * OWN_YEARS] or [latest])]
        training, margins = self._best_training(day), [e.margin for e in efforts if e.margin is not None]
        if training is not None and margins:
            parts.append(training + median(margins))
        return max([fmean(parts), *(w for d, w in self._floors if 0 < day - d <= RECENT_DAYS)])

    def _at(self, day: int, seconds: int, level: float) -> tuple[float, float]:
        """Log power at a duration on ``day``, and its variance."""
        away = min(day - max(e.day for e in self._long if e.day < day), 730) / 365
        middle, off = level + share(seconds), _off_shape(seconds)
        known = [e for e in self._short if e.day < day]
        if known and seconds < LONG_FROM:
            near = min(known, key=lambda e: (abs(math.log(e.seconds / seconds)), -e.day))
            common = _off_shape(max(seconds, near.seconds))
            pull = common / (_off_shape(near.seconds) + SPREAD ** 2)
            middle, off = middle + pull * near.value, off - pull * common
        return middle, SPREAD ** 2 + SPREAD_PER_YEAR ** 2 * away + off

    def _reach(self, day: int) -> float:
        """Spreads to either side that hold four results in five, on the athlete's own record; a Student-t's."""
        misses = [min(abs(e.miss), 3.0) for e in self._long if e.day < day and e.miss is not None]
        weight = SPREAD_WEIGHT + len(misses)
        own = math.sqrt((SPREAD_WEIGHT + sum(m * m for m in misses)) / weight)
        return own * (Z80 + (Z80 ** 3 + Z80) / (4 * weight))

    def on(self, day: dt.date, seconds: Iterable[int]) -> list[Estimate]:
        """The curve on ``day``; empty where there is nothing to go on."""
        n = day.toordinal()
        level = self._level(n)
        if level is None:
            return []
        reach, out = self._reach(n), []
        for size in seconds:
            middle, variance = self._at(n, size, level)
            half = reach * math.sqrt(variance)
            out.append(Estimate(size, math.exp(middle), math.exp(middle - half), math.exp(middle + half)))
        return out
