"""The power curve: what the athlete could hold all out on a day, 5 seconds to 60 minutes on the bike, with a range.

**The level**, stated as 20-minute power, is the geometric mean of three things known before that day, in equal parts
since other weights hardly did better (E-S285):

- the latest all-out effort;
- the average of the all-out efforts of the last :data:`OWN_YEARS` years;
- the best 20 minutes of their other rides in the last :data:`RECENT_DAYS` days, or of the last :data:`RECENT_RIDES`
  if those reach further back, times the athlete's own margin: the median, over their all-out efforts, of how far each
  stood above the training before it.

What an all-out effort, a race or a hard session held for 20 minutes is also a floor for :data:`RECENT_DAYS` days, or
until an all-out effort started rested says otherwise. An all-out effort below the curve of its morning counts half,
unless the athlete said they started it rested. A long one at or above it never lowers it.

No single ride lowers the level, a target that was hit least of all. Weeks of easier riding do, by a third of how far
their best 20 minutes fell: the slow drift of a curve nothing has confirmed. Weeks without riding end the estimate,
until a new long effort or as many days of riding again (E-S287); so do weeks without a power reading. How much they
ride is not read: beside that best it told next to nothing more (E-S285).

**An all-out ride counts once**, at the duration where it stands highest over the usual shape: the test, not the easy
hour around it; a poor 20 minutes after five good ones is read as the five. Shorter than :data:`LONG_FROM` seconds it
shapes its own end of the curve and never the level, since riders differ most there (E-S284).

**The other durations** are the level times the usual share of 20-minute power (:data:`SHARES`), at the short end moved
by the athlete's own efforts at the tested duration nearest it, and by :data:`LATELY` of the way to the best they rode
there in the last weeks: who has not been near an old five minutes for a month comes in under it (E-S285). The hour's
share is not theirs yet: riders differ there too (E-S286), so the range widens on the way from the duration of the last
long effort.

**The range** is where a fresh all-out result should land four times in five. It widens with the days since the last
effort, and narrows as the curve keeps being right.

A pure function of the days before the one it is asked for (E-S185). An estimate on trial (WORKLOG D309): it is no
threshold, sets no zone and scores no load, and ``threshold_state`` does not read it. :attr:`AbilityCurve.judged` is
its record, each all-out effort against the curve of its morning and against the effort before it: what decides
whether it earns more. The record is replayed with today's rule and today's labels, not kept from the day.
"""

from __future__ import annotations

import datetime as dt
import math
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from statistics import fmean, median

#: The duration the level is stated at, seconds, and the shortest effort that moves it.
REFERENCE = 1200
LONG_FROM = 600
#: What a ride was all out for is at least this long, seconds.
SHORTEST_EFFORT = 60
#: The usual 20-minute test has five hard minutes in its warm-up (E-S288): a long effort this close below a shorter one,
#: log, is what the ride was for.
NEAR = 0.03
#: Usual power at a duration over 20-minute power; straight lines in log-log between (E-S283, E-S284).
SHARES = ((5, 3.2), (15, 2.65), (30, 2.2), (60, 1.70), (120, 1.39), (180, 1.28), (300, 1.17), (600, 1.055),
          (REFERENCE, 1.0), (3600, 0.90))
SHORTEST, LONGEST = SHARES[0][0], SHARES[-1][0]
RECENT_DAYS = 28
#: Lately is at least this many rides: one easy spin after three weeks off is not all there is to go on.
RECENT_RIDES = 3
#: How far the best of those days at a short duration moves the estimate there, as a share of the way to it (log), and
#: how far below, log, says no more: they only rode easy (E-S285).
LATELY, LATELY_FROM = 0.3, -0.35
#: Judgement, not measured: how long an effort stays the athlete's own, and how many of their results outweigh the
#: population's spread.
OWN_YEARS = 3
SPREAD_WEIGHT = 4
#: A result's spread around the level (log): just after an effort, and what a year without one adds (E-S285).
SPREAD, SPREAD_PER_YEAR = 0.065, 0.08
#: How far athletes stray from the usual shape, per square root of log duration, above and below ``LONG_FROM`` (E-S284).
WALK_LONG, WALK_SHORT = 0.05, 0.10
Z80 = 1.2816


@dataclass(frozen=True)
class Ride:
    day: dt.date
    #: Best mean power by duration in seconds; empty for a ride without power.
    bests: Mapping[int, float]
    all_out: bool = False
    #: A race or a hard session, in their words.
    pushed: bool = False
    #: The athlete said they started it rested.
    rested: bool = False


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
    #: What its own watts stand for as 20-minute power at the usual share.
    reached: float
    #: A long one's height over the training before it, by how many spreads the curve of its morning missed it, and
    #: whether it was started rested.
    margin: float | None = None
    miss: float | None = None
    rested: bool = False


@dataclass(frozen=True)
class Judged:
    """An all-out effort against the curve of its morning."""

    day: dt.date
    watts: float
    estimate: Estimate
    #: What the effort before it said of this duration, the rule the curve has to beat: the last at the same duration
    #: for a short one, else the last long one.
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


def _stray(a: float, b: float) -> float:
    """How far athletes' own shapes stray from the usual one between two durations, as a variance."""
    low, high = sorted((a, b))
    return (WALK_LONG ** 2 * math.log(max(high, LONG_FROM) / max(low, LONG_FROM))
            + WALK_SHORT ** 2 * math.log(min(high, LONG_FROM) / min(low, LONG_FROM)))


def _ridden_for(bests: Mapping[int, float]) -> int | None:
    """The duration an all-out ride was all out for, from its log bests: where it stands highest over the usual shape,
    of a minute or more, since many a test has a sprint in its warm-up."""
    stands = {s: w - share(s) for s, w in bests.items() if s >= SHORTEST_EFFORT}
    long = {s: height for s, height in stands.items() if s >= LONG_FROM}
    if long and max(long.values()) >= max(stands.values()) - NEAR:
        return max(long, key=long.__getitem__)
    return max(stands, key=stands.__getitem__, default=None)


class AbilityCurve:
    """One athlete's rides; :meth:`on` answers for a day from the days before it."""

    def __init__(self, rides: Sequence[Ride]) -> None:
        self._training: list[tuple[int, float]] = []
        #: Every ride's bests under ``LONG_FROM``, by duration.
        self._shorter: dict[int, list[tuple[int, float]]] = defaultdict(list)
        self._floors: list[tuple[int, float]] = []
        self._ridden: list[int] = []
        #: The days riding began: the first ride, and each after more than ``RECENT_DAYS`` without one.
        self._began: list[int] = []
        self._long: list[_Effort] = []
        self._short: list[_Effort] = []
        self.judged: list[Judged] = []
        # What else a day with an all-out effort holds is no ordinary training: often the same ride, recorded twice.
        spent = {r.day for r in rides if r.all_out}
        for ride in sorted(rides, key=lambda r: r.day):
            day = ride.day.toordinal()
            if not self._ridden or day - self._ridden[-1] > RECENT_DAYS:
                self._began.append(day)
            self._ridden.append(day)
            # A stopped meter's 0 W, and what lies outside the curve, say nothing.
            bests = {s: math.log(w) for s, w in ride.bests.items() if w > 0 and SHORTEST <= s <= LONGEST}
            held = bests.get(REFERENCE)
            if ride.all_out:
                self._enter(ride, bests, self._level(day))
            if held is not None and (ride.all_out or ride.pushed):
                self._floors.append((day, held))
            if held is not None and ride.day not in spent:
                self._training.append((day, held))
            for seconds, watts in bests.items():
                if seconds < LONG_FROM:
                    self._shorter[seconds].append((day, watts))

    def _enter(self, ride: Ride, bests: Mapping[int, float], level: float | None) -> None:
        day, seconds = ride.day.toordinal(), _ridden_for(bests)
        if seconds is None or (level is None and seconds < LONG_FROM):
            return  # before the first long effort a short one has nothing to stand on
        reached = counted = bests[seconds] - share(seconds)
        miss = None
        if level is not None:
            middle, variance = self._at(day, seconds, level)
            gap = bests[seconds] - middle
            if gap < 0 and not ride.rested:
                counted -= gap / 2
            miss = gap / math.sqrt(variance)
            before = ([e for e in self._short if e.day < day and e.seconds == seconds] or self._before(day))[-1]
            self.judged.append(Judged(ride.day, math.exp(bests[seconds]), self.on(ride.day, [seconds])[0],
                                      math.exp(before.reached + share(seconds))))
            if seconds < LONG_FROM:
                self._short.append(_Effort(day, seconds, counted - level, reached))
                return
            if gap >= 0:
                # Better than expected never reads as worse: the level of its morning is a floor too.
                self._floors.append((day, level))
        training = _lately(self._training, day)
        self._long.append(_Effort(day, seconds, counted, reached, None if training is None else reached - training,
                                  miss, ride.rested))

    def last_effort(self, day: dt.date) -> tuple[dt.date, int] | None:
        """The day of the latest all-out effort before ``day``, and its duration in seconds."""
        known = [(e.day, e.seconds) for e in (*self._long, *self._short) if e.day < day.toordinal()]
        return (dt.date.fromordinal(max(known)[0]), max(known)[1]) if known else None

    def _before(self, day: int) -> list[_Effort]:
        return [e for e in self._long if e.day < day]

    def _riding(self, day: int, last_effort: int) -> bool:
        """Whether they ride: lately, and since the last break for as long as one, or through a long effort."""
        last = bisect_left(self._ridden, day)
        if not last or day - self._ridden[last - 1] > RECENT_DAYS:
            return False
        began = self._began[bisect_left(self._began, day) - 1]
        return last_effort >= began or day - began > RECENT_DAYS

    def _level(self, day: int) -> float | None:
        """20-minute power on ``day``, log; None before the first long all-out effort and around a break."""
        efforts = self._before(day)
        if not efforts or not self._riding(day, efforts[-1].day):
            return None
        latest = efforts[-1].value
        parts = [latest, fmean([e.value for e in efforts if day - e.day <= 365 * OWN_YEARS] or [latest])]
        since = day - RECENT_DAYS
        if efforts[-1].day < since and _best(self._training, since, day) is None:
            return None  # a month without a reading, and nothing all out in it
        training, margins = _lately(self._training, day), [e.margin for e in efforts if e.margin is not None]
        if training is not None and margins:
            parts.append(training + median(margins))
        floor = _best(self._floors, max([since, *(e.day for e in efforts if e.rested)]), day)
        return fmean(parts) if floor is None else max(fmean(parts), floor)

    def _at(self, day: int, seconds: int, level: float) -> tuple[float, float]:
        """Log power at a duration on ``day``, and its variance."""
        last = self._before(day)[-1]
        away = min(day - last.day, 730) / 365
        middle, off = level + share(seconds), _stray(seconds, last.seconds)
        known = [e for e in self._short if 0 < day - e.day <= 365 * OWN_YEARS]
        if known and seconds < LONG_FROM:
            near = min((e.seconds for e in known), key=lambda s: abs(math.log(s / seconds)))
            common = _stray(max(seconds, near), last.seconds)
            pull = common / (_stray(near, last.seconds) + SPREAD ** 2)
            middle += pull * fmean(e.value for e in known if e.seconds == near)
            off -= pull * common
        lately = _lately(self._shorter.get(seconds, []), day)
        if lately is not None:
            middle += LATELY * max(lately - middle, LATELY_FROM)
        return middle, SPREAD ** 2 + SPREAD_PER_YEAR ** 2 * away + off

    def _reach(self, day: int) -> float:
        """Spreads to either side that hold four results in five, on the athlete's own record; a Student-t's."""
        misses = [min(abs(e.miss), 3.0) for e in self._before(day) if e.miss is not None]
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


def _best(rows: Sequence[tuple[int, float]], first: int, before: int) -> float | None:
    """The highest value of the days from ``first`` until ``before``, itself left out; ``rows`` by day."""
    return max((w for _, w in rows[bisect_left(rows, (first,)):bisect_left(rows, (before,))]), default=None)


def _lately(rows: Sequence[tuple[int, float]], day: int) -> float | None:
    """The best of the last ``RECENT_DAYS`` days before ``day``, and of at least the last ``RECENT_RIDES`` rows."""
    last = rows[max(bisect_left(rows, (day,)) - RECENT_RIDES, 0):bisect_left(rows, (day,))]
    return _best(rows, min([day - RECENT_DAYS, *(d for d, _ in last)]), day)
