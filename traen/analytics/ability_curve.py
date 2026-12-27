"""The ability curve: what the athlete could hold all out on a day, with a range: power over 1 to 60 minutes on the bike
(:data:`BIKE`), speed over 800 m to the half marathon on foot (:data:`RUN`).

One rule for both sports, each with its own :class:`Shape`; what is written of a ride below holds for a run, its 5 km
for the 20 minutes, its 2.4 km for the 10, and a speed nobody measured (a treadmill's) for no power (E-S296). Nothing
shorter than a minute on the bike: no such effort has been scored, and scaled from a longer one it read far above any
sprint ridden (production, 12-24).

**The level**, stated as 20-minute power, is the geometric mean of three things known before that day, in equal parts
since other weights hardly did better (E-S291):

- the latest all-out effort;
- the average of the all-out efforts of the last :data:`OWN_YEARS` years;
- the best 20 minutes of their other rides lately, times the athlete's own margin: the median, over their all-out
  efforts, of how far each stood above the training before it. Lately is the last :data:`RECENT_DAYS` days; an older
  best since they last took up riding fades out by the day (:data:`FADE`), so none drops out overnight. Of
  runs it is the mean of the best few days (``Shape.training_days``), and stands no further than
  ``Shape.training_within`` from the other two: about a quarter of what training says against the efforts shows in the
  next one (E-S296).

What an all-out effort, a race or a hard session held for 20 minutes is also a floor for :data:`RECENT_DAYS` days, or
until an all-out effort started rested says otherwise. An all-out effort below the curve of its morning counts half,
unless the athlete said they started it rested; a long one at or above it never lowers it.

No single ride lowers the level, a target that was hit least of all. Weeks of easier riding do, by a third of how far
their best 20 minutes fell: the slow drift of a curve nothing has confirmed. Weeks without riding end the estimate,
until a new long effort or as many days of riding again (E-S293); so do weeks without a power reading. How much they
ride is not read: beside that best it told next to nothing more (E-S291). Of runs, the second and third day at the
reference after a break can lower it, and all their training by no more than a third of ``Shape.training_within``.

**An all-out ride counts once**, at the duration where it stands highest over the usual shape: the test, not the easy
hour around it; a poor 20 minutes after five good ones is read as the five. Shorter than ``Shape.long_from`` it
shapes its own end of the curve and never the level, since riders differ most there (E-S290).

**The other durations** are the level times the usual share of 20-minute power (``Shape.shares``), moved at the short
end by the athlete's own efforts at the tested duration nearest it and by :data:`LATELY` of the way to the best they
rode there lately: who has not been near an old five minutes for a month comes in under it (E-S291). The hour's share is
not theirs yet: riders differ there too (E-S292), so the range widens on the way from the duration of the last long
effort.

**The range** is where a fresh all-out result should land four times in five. It widens with the days since the last
effort, and narrows as the curve keeps being right.

**Looking back**, :meth:`AbilityCurve.settled` reads a past day from both sides, for the load of the rides between two
all-out efforts (WORKLOG D311, E-S295). Everything else is a pure function of the days before the one it is asked for
(E-S185), so hindsight never flatters the record.

An estimate on trial (WORKLOG D310): it is no threshold and sets no zone, and ``threshold_state`` does not read it.
:attr:`AbilityCurve.judged` is its record, each all-out effort against the curve of its morning and against the effort
before it: what decides whether it earns more. The record is replayed with today's rule and today's labels, not kept
from the day.
"""

from __future__ import annotations

import datetime as dt
import math
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from heapq import nlargest
from statistics import fmean, median

#: The usual 20-minute test has five hard minutes in its warm-up (E-S294): a long effort this close below a shorter one,
#: log, is what the ride was for.
NEAR = 0.03
RECENT_DAYS = 28
#: What an older best loses for each day past those, log. Judgement: slow enough that nothing falls off a cliff, and
#: that one easy spin after three weeks off is not all there is to go on.
FADE = 0.01
#: How far the best lately at a short duration moves the estimate there, as a share of the way to it, log (E-S291).
LATELY = 0.3
#: Judgement, not measured: how long an effort stays the athlete's own, and how many of their results outweigh the
#: population's spread.
OWN_YEARS = 3
#: Judgement: how long before the first all-out effort its own power still stands for the athlete's.
LEAD_IN_DAYS = 90
SPREAD_WEIGHT = 4
#: What a year without an effort adds to a result's spread around the level (``Shape.spread``), log (E-S291).
SPREAD_PER_YEAR = 0.08
Z80 = 1.2816


@dataclass(frozen=True)
class Shape:
    """A sport's curve as most athletes have it. A size is seconds of riding or metres of running, and what is held over
    it watts or m/s."""

    #: The size the level is stated at, and the shortest effort that moves it.
    reference: float
    long_from: float
    #: Usually held at a size, over what is held at the reference; straight lines in log-log between.
    shares: tuple[tuple[float, float], ...]
    #: A result's spread around the level just after an effort, log.
    spread: float
    #: How far athletes stray from these shares, per square root of log size, above and below ``long_from``.
    walk_long: float
    walk_short: float
    #: On how many days the best training lately is read, and how far from the all-out efforts it may stand, log. The
    #: bike's rule stays as its trial froze it: one, and no limit (D310).
    training_days: int = 1
    training_within: float = math.inf

    @property
    def sizes(self) -> tuple[float, float]:
        """The shortest and the longest the curve covers."""
        return self.shares[0][0], self.shares[-1][0]

    def share(self, size: float) -> float:
        """What is usually held at a size over that at the reference, log."""
        i = min(max(1, sum(s < size for s, _ in self.shares)), len(self.shares) - 1)
        (a, low), (b, high) = self.shares[i - 1], self.shares[i]
        w = math.log(size / a) / math.log(b / a)
        return (1 - w) * math.log(low) + w * math.log(high)

    def stray(self, a: float, b: float) -> float:
        """How far athletes' own shapes stray from the usual one between two sizes, as a variance."""
        low, high = sorted((a, b))
        return (self.walk_long ** 2 * math.log(max(high, self.long_from) / max(low, self.long_from))
                + self.walk_short ** 2 * math.log(min(high, self.long_from) / min(low, self.long_from)))

    def logs(self, bests: Mapping[float, float]) -> dict[float, float]:
        """The log of each best. A stopped meter's 0 W, and what lies outside the curve, say nothing."""
        shortest, longest = self.sizes
        return {s: math.log(w) for s, w in bests.items() if w > 0 and shortest <= s <= longest}

    def gone_for(self, bests: Mapping[float, float]) -> float | None:
        """The size an all-out effort was all out for, from its log bests: where it stands highest over the usual shape,
        a sprint in the warm-up not among them."""
        stands = {s: w - self.share(s) for s, w in bests.items()}
        long = {s: height for s, height in stands.items() if s >= self.long_from}
        if long and max(long.values()) >= max(stands.values()) - NEAR:
            return max(long, key=long.__getitem__)
        return max(stands, key=stands.__getitem__, default=None)


#: Power by seconds (E-S289, E-S290, E-S291).
BIKE = Shape(reference=1200, long_from=600, spread=0.065, walk_long=0.05, walk_short=0.10,
             shares=((60, 1.70), (120, 1.39), (180, 1.28), (300, 1.17), (600, 1.055), (1200, 1.0), (3600, 0.90)))
#: Speed by metres (E-S296). A twelve-minute test sets the level, and many cover under 3 km in it. How far runners stray
#: from the shares is a judgement that the ranges held up.
RUN = Shape(reference=5000, long_from=2400, spread=0.045, walk_long=0.03, walk_short=0.05,
            shares=((800, 1.14), (1000, 1.11), (1500, 1.08), (3000, 1.03), (5000, 1.0), (10000, 0.96),
                    (21097.5, 0.93)), training_days=3, training_within=0.1)


@dataclass(frozen=True)
class Outing:
    """A ride or a run."""

    day: dt.date
    #: The best held over each size; empty for a ride without power, a run whose speed is an estimate.
    bests: Mapping[float, float]
    all_out: bool = False
    #: A race or a hard session, in their words.
    pushed: bool = False
    #: The athlete said they started it rested.
    rested: bool = False
    #: The provider's activity id.
    key: str = ""


@dataclass(frozen=True)
class Estimate:
    size: float
    value: float
    low: float
    high: float


@dataclass(frozen=True)
class _Effort:
    """An all-out effort, in logs: a long one's level, a short one's distance off the usual shape."""

    day: int
    size: float
    value: float
    #: What it held itself, as a level at the usual share.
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
    value: float
    estimate: Estimate
    #: What the effort before it said of this size, the rule the curve has to beat: the last at the same size
    #: for a short one, else the last long one.
    latest: float

    @property
    def inside(self) -> bool:
        return self.estimate.low <= self.value <= self.estimate.high


class AbilityCurve:
    """One athlete's rides, or runs; :meth:`on` answers for a day from the days before it."""

    def __init__(self, rides: Sequence[Outing], shape: Shape = BIKE) -> None:
        self._shape = shape
        self._training: list[tuple[int, float]] = []
        #: Every ride's bests under ``long_from``, by size.
        self._shorter: dict[float, list[tuple[int, float]]] = defaultdict(list)
        self._floors: list[tuple[int, float]] = []
        #: The days with a power reading.
        self._read: list[int] = []
        #: The days riding began: the first ride, and each after more than ``RECENT_DAYS`` without one.
        self._began: list[int] = []
        self._long: list[_Effort] = []
        self._short: list[_Effort] = []
        self.judged: list[Judged] = []
        # What else a day with an all-out effort holds is no ordinary training: often the same ride, recorded twice.
        spent = {r.day for r in rides if r.all_out}
        ridden = -math.inf
        for ride in sorted(rides, key=lambda r: r.day):
            day = ride.day.toordinal()
            if day - ridden > RECENT_DAYS:
                self._began.append(day)
            ridden = day
            bests = shape.logs(ride.bests)
            if bests:
                self._read.append(day)
            held = bests.get(shape.reference)
            if ride.all_out:
                self._enter(ride, bests, self._level(day))
            if held is not None and (ride.all_out or ride.pushed):
                self._floors.append((day, held))
            if held is not None and ride.day not in spent:
                self._training.append((day, held))
            for size, best in bests.items():
                if size < shape.long_from:
                    self._shorter[size].append((day, best))

    def _enter(self, ride: Outing, bests: Mapping[float, float], level: float | None) -> None:
        day, size, shape = ride.day.toordinal(), self._shape.gone_for(bests), self._shape
        if size is None or (level is None and size < shape.long_from):
            return  # before the first long effort a short one has nothing to stand on
        reached = counted = bests[size] - shape.share(size)
        miss = None
        if level is not None:
            middle, variance = self._at(day, size, level)
            gap = bests[size] - middle
            if gap < 0 and not ride.rested:
                counted -= gap / 2
            miss = gap / math.sqrt(variance)
            before = ([e for e in self._short if e.day < day and e.size == size] or self._before(day))[-1]
            self.judged.append(Judged(ride.day, math.exp(bests[size]), self.on(ride.day, [size])[0],
                                      math.exp(before.reached + shape.share(size))))
            if size < shape.long_from:
                self._short.append(_Effort(day, size, counted - level, reached))
                return
            # As good as expected never reads as worse: what it stands for, up to its morning's level, is a floor too.
            self._floors.append((day, min(level, reached)))
        training = self._lately(self._training, day, shape.training_days)
        self._long.append(_Effort(day, size, counted, reached, None if training is None else reached - training,
                                  miss, ride.rested))

    def settled(self, day: dt.date) -> float | None:
        """20-minute power on a past day, watts, now that the next long all-out effort is known: halfway between the
        curve of that morning and the straight line from the effort before to the one after. None while no effort has
        followed; for :data:`LEAD_IN_DAYS` before the first, that effort's own.

        Halfway, since one effort also holds the day's form: drawn all the way to the next one, the past reads worse
        than without hindsight (E-S295)."""
        n = day.toordinal()
        after = next((e for e in self._long if e.day > n), None)
        if after is None:
            return None
        before = [e for e in self._long if e.day <= n]
        if not before:
            return math.exp(after.reached) if after.day - n <= LEAD_IN_DAYS else None
        start = before[-1]
        line = start.reached + (after.reached - start.reached) * (n - start.day) / (after.day - start.day)
        level = self._level(n)
        return math.exp(line if level is None else (line + level) / 2)

    def last_effort(self, day: dt.date) -> tuple[dt.date, float] | None:
        """The day of the latest all-out effort before ``day``, and its size."""
        known = [(e.day, e.size) for e in (*self._long, *self._short) if e.day < day.toordinal()]
        return (dt.date.fromordinal(max(known)[0]), max(known)[1]) if known else None

    def _before(self, day: int) -> list[_Effort]:
        return [e for e in self._long if e.day < day]

    def _lately(self, rows: Sequence[tuple[int, float]], day: int, days: int = 1) -> float | None:
        """The mean of the best on each of the best ``days`` days before ``day`` since they last took up riding, an
        older one faded."""
        since = self._began[bisect_right(self._began, day) - 1]
        best: dict[int, float] = {}
        for d, w in rows[bisect_left(rows, (since,)):bisect_left(rows, (day,))]:
            best[d] = max(best.get(d, -math.inf), w - FADE * max(day - d - RECENT_DAYS, 0))
        return fmean(nlargest(days, best.values())) if best else None

    def _riding(self, day: int, last_effort: int) -> bool:
        """Whether they ride, with power: lately, and since the last break for as long as one or through a long
        effort."""
        last = bisect_left(self._read, day)
        if not last or day - self._read[last - 1] > RECENT_DAYS:
            return False
        began = self._began[bisect_left(self._began, day) - 1]
        return last_effort >= began or day - began > RECENT_DAYS

    def _level(self, day: int) -> float | None:
        """The level on ``day``, log; None before the first long all-out effort and around a break."""
        efforts = self._before(day)
        if not efforts or not self._riding(day, efforts[-1].day):
            return None
        latest = efforts[-1].value
        parts = [latest, fmean([e.value for e in efforts if day - e.day <= 365 * OWN_YEARS] or [latest])]
        training = self._lately(self._training, day, self._shape.training_days)
        margins = [e.margin for e in efforts if e.margin is not None]
        if training is not None and margins:
            efforts_say, within = fmean(parts), self._shape.training_within
            parts.append(min(max(training + median(margins), efforts_say - within), efforts_say + within))
        since = max([day - RECENT_DAYS, *(e.day for e in efforts if e.rested)])
        floor = max((w for d, w in self._floors if since <= d < day), default=None)
        return fmean(parts) if floor is None else max(fmean(parts), floor)

    def _at(self, day: int, size: float, level: float) -> tuple[float, float]:
        """What could be held over a size on ``day``, log, and its variance."""
        shape, last = self._shape, self._before(day)[-1]
        away = min(day - last.day, 730) / 365
        middle, off = level + shape.share(size), shape.stray(size, last.size)
        if size >= shape.long_from:
            return middle, shape.spread ** 2 + SPREAD_PER_YEAR ** 2 * away + off
        known = [e for e in self._short if 0 < day - e.day <= 365 * OWN_YEARS]
        if known:
            near = min((e.size for e in known), key=lambda s: abs(math.log(s / size)))
            common = shape.stray(max(size, near), last.size)
            pull = common / (shape.stray(near, last.size) + shape.spread ** 2)
            middle += pull * fmean(e.value for e in known if e.size == near)
            off -= pull * common
        lately = self._lately(self._shorter.get(size, []), day)
        if lately is not None:
            middle += LATELY * (lately - middle)
        # No best can rise with its size: what they could hold for longer they could hold here.
        middle = max(middle, level + shape.share(shape.long_from))
        return middle, shape.spread ** 2 + SPREAD_PER_YEAR ** 2 * away + off

    def _reach(self, day: int) -> float:
        """Spreads to either side that hold four results in five, on the athlete's own record; a Student-t's."""
        misses = [min(abs(e.miss), 3.0) for e in self._before(day) if e.miss is not None]
        weight = SPREAD_WEIGHT + len(misses)
        own = math.sqrt((SPREAD_WEIGHT + sum(m * m for m in misses)) / weight)
        return own * (Z80 + (Z80 ** 3 + Z80) / (4 * weight))

    def on(self, day: dt.date, sizes: Iterable[float]) -> list[Estimate]:
        """The curve on ``day`` at those of ``sizes`` it covers; empty where there is nothing to go on."""
        n = day.toordinal()
        level = self._level(n)
        if level is None:
            return []
        reach, out, (shortest, longest) = self._reach(n), [], self._shape.sizes
        for size in (s for s in sizes if shortest <= s <= longest):
            middle, variance = self._at(n, size, level)
            half = reach * math.sqrt(variance)
            out.append(Estimate(size, math.exp(middle), math.exp(middle - half), math.exp(middle + half)))
        return out
