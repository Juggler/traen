"""The estimated one and three rep max of an exercise, with an 80 % range (WORKLOG D317).

**One set** says how much could be lifted once: its load over the share of the one rep max that its reps and the
reps left after it stand for (:data:`CURVE`, E-S298). ``left`` is the athlete's own word for the reps left, else the
middle of the effort the plan asked for, and only when the set went as planned (:func:`evidence_of`).

**Over time** two things are followed for each exercise (:func:`followed`, a Kalman filter, E-S301): the one rep max,
which may move :data:`WEEKLY` a week in either direction without a set to show it, since a new lifter gains several
percent a week (E-S300); and how far this athlete's sets stand from the curve, in the curve's own spread, since people
differ in how many reps they get and in how they judge what is left (E-S299, E-S303). The second is why many equal
sets never narrow the range to nothing, and why the sets after a test read higher or lower than before it.

A one rep max lifted is taken as measured to :data:`NOISE` (E-S302), never as exact: the next test differs too.

The three rep max is the curve's share of the one rep max with the curve's spread, not read through the athlete's
offset: the error is the same either way, and read through it the range held too seldom (E-S301). An estimate, never
a threshold: nothing here sets a training load.
"""

from __future__ import annotations

import datetime as dt
import math
from bisect import bisect_right
from collections.abc import Iterable, Iterator
from typing import Literal, NamedTuple

from traen.analytics.strength_execution import LoggedSet
from traen.schemas.strength import PERFORMED, MaxBasis

#: Reps to failure, the share of the one rep max they are done at, and the spread between people in reps (Nuzzo
#: 2024, the general table; one rep at 100 % added). Straight lines between.
CURVE: tuple[tuple[float, float, float], ...] = (
    (1, 1.00, 0.0), (3.28, 0.95, 1.66), (4.94, 0.90, 1.90), (7.15, 0.85, 2.19), (9.75, 0.80, 2.51),
    (12.37, 0.75, 2.88), (14.80, 0.70, 3.31),
)
#: What one rep more or less is worth, as a share of the load.
ONE_REP = 0.025
#: The spread of one lift from day to day, a test's included (E-S302).
NOISE = 0.042
#: How far the one rep max may move in a week, growing with the square root of the weeks.
WEEKLY = 0.05
#: The spread of :attr:`State.offset` before any set, in the curve's spreads: the curve's own and the judged effort's.
OFFSET_SD = 1.3
#: Before the first set nothing is known of the one rep max.
_UNKNOWN = 4.0
#: 80 % of a normal spread.
RANGE = 1.2816
#: Sets of more reps to failure than this say little of one rep; so does a set left this many reps short.
MOST_REPS = 12
EASY = 5
#: A single is the day's max when the lift missed after it was at most this much heavier. The test's step can be more
#: once rounded to the plates (:func:`ladder_of`); a miss there leaves the single at what the athlete said was left.
NEXT_STEP = 1.06
#: The test's warm-up, reps and their share of the estimated max, and the share its first single is at (E-S302).
TEST_WARM_UP = ((5, 0.5), (3, 0.7), (2, 0.8))
TEST_FIRST = 0.9
#: The test's next single after one with two or more reps left, and after one with one left.
TEST_STEP, TEST_LAST_STEP = 0.05, 0.025
#: The smallest step a bar takes.
_PLATES = {"kg": 2.5, "lb": 5.0}
#: An estimate ends this many days after the last set that said something.
LAPSES_DAYS = 365


class Evidence(NamedTuple):
    """One set that says something of the one rep max. ``left`` is the reps left in reserve."""

    day: dt.date
    load: float
    reps: int
    left: float
    basis: MaxBasis

    @property
    def one_rep(self) -> float:
        """The one rep max the set stands for on the curve alone."""
        return self.load / share(self.reps + self.left)[0]


class State(NamedTuple):
    """What is known after a set: the log of the one rep max, its variance, the athlete's offset from the curve, the
    offset's variance and how the two vary together."""

    day: dt.date
    level: float
    offset: float
    var: float
    cov: float
    offset_var: float


class Estimate(NamedTuple):
    one: float
    one_low: float
    one_high: float
    three: float
    three_low: float
    three_high: float


class Ladder(NamedTuple):
    """A one rep max test in weights a bar can hold: the warm-up's ``(reps, load)``, the first single, and what to add
    after a single with two or more reps left, and with one."""

    warm_up: list[tuple[int, float]]
    first: float
    step: float
    last_step: float


def ladder_of(one: float, unit: str) -> Ladder:
    """The test for a lift whose one rep max is estimated at ``one`` (E-S302)."""
    plates = _PLATES[unit]

    def held(load: float) -> float:
        return max(1, round(load / plates)) * plates

    return Ladder([(reps, held(part * one)) for reps, part in TEST_WARM_UP], held(TEST_FIRST * one),
                  held(TEST_STEP * one), held(TEST_LAST_STEP * one))


def share(reps: float) -> tuple[float, float]:
    """The share of the one rep max at ``reps`` to failure, and the spread between people as a share of the load."""
    i = min(max(bisect_right([point[0] for point in CURVE], reps), 1), len(CURVE) - 1)
    (r0, s0, d0), (r1, s1, d1) = CURVE[i - 1], CURVE[i]
    part = (reps - r0) / (r1 - r0)
    return s0 + part * (s1 - s0), ONE_REP * (d0 + part * (d1 - d0))


def reps_left(logged: LoggedSet) -> tuple[float, Literal["stated", "planned"]] | None:
    """The reps left after a set done: the athlete's own word first, else the middle of the plan's effort for a set
    that went as planned. RPE reads as 10 less the reps left."""
    done = logged.done
    if done.status not in PERFORMED or done.mode != "reps":
        return None
    if (effort := done.actual_effort) is not None:
        return (effort.value if effort.mode == "rir" else 10 - effort.value), "stated"
    if logged.outcome == "on_target" and logged.target is not None and logged.target.target_reps_left is not None:
        return logged.target.target_reps_left, "planned"
    return None


def evidence_of(day: dt.date, sets: Iterable[LoggedSet]) -> Evidence | None:
    """The one set of a day that says most of the one rep max, over an exercise's ``sets`` in one unit: a single
    lifted all out, else the highest of the sets whose reps left the athlete stated, else of the planned ones. One a
    day, since sets of one day share its fatigue and its judgement.

    A set is left out when a heavier one was done that day for as many reps or more: a ramp or a warm-up says nothing
    its heavier sets do not. So is the plan's effort of a set once the athlete said what was left after one as heavy
    or heavier, even when their word is too many to use (E-S299). A single, the day's heaviest lift, is all out when
    the athlete said nothing was left, or missed the next step up (:data:`NEXT_STEP`), whatever they had said."""
    lifted = [value for value in sets
              if value.done.status in PERFORMED and value.done.mode == "reps" and value.done.actual_load
              and value.done.load_semantics == "external" and value.done.side != "alternating"]
    missed = [value.done.actual_load for value in lifted if value.done.actual_reps == 0]
    made = [(value.done.actual_load, value.done.actual_reps, reps_left(value)) for value in lifted
            if value.done.actual_reps]
    heaviest = max(((load, reps) for load, reps, _ in made), default=None)
    stated = max((load for load, _, left in made if left and left[1] == "stated"), default=0)
    found: list[Evidence] = []
    for load, reps, left in made:
        if any(other > load and done >= reps for other, done, _ in made):
            continue
        if left and left[1] == "planned" and load <= stated:
            continue
        all_out = left == (0, "stated") or any(load < miss <= NEXT_STEP * load for miss in missed)
        if all_out and (load, reps) == heaviest and reps == 1:
            found.append(Evidence(day, load, 1, 0, "tested"))
        elif left is not None and left[0] < EASY and reps + left[0] <= MOST_REPS:
            found.append(Evidence(day, load, reps, *left))
    return max(found, key=says_most, default=None)


def says_most(evidence: Evidence) -> tuple[int, float]:
    """Which of a day's sets speaks for it: a test before the athlete's word before the plan's, then the highest."""
    return ("planned", "stated", "tested").index(evidence.basis), evidence.one_rep


def followed(evidence: Iterable[Evidence]) -> Iterator[State]:
    """The state after each piece of ``evidence``, one a day, oldest first."""
    state: State | None = None
    for seen in evidence:
        part, spread = share(seen.reps + seen.left)
        read = math.log(seen.load / part)
        noise = NOISE**2 + (0 if seen.basis == "tested" else ONE_REP**2)
        if state is None:
            state = State(seen.day, read, 0.0, _UNKNOWN, 0.0, OFFSET_SD**2)
        else:
            state = state._replace(day=seen.day, var=state.var + _moved(state.day, seen.day))
        level = state.var + spread * state.cov
        offset = state.cov + spread * state.offset_var
        total = level + spread * offset + noise
        miss = read - state.level - spread * state.offset
        state = State(seen.day, state.level + level / total * miss, state.offset + offset / total * miss,
                      state.var - level**2 / total, state.cov - level * offset / total,
                      state.offset_var - offset**2 / total)
        yield state


def _moved(then: dt.date, now: dt.date) -> float:
    return WEEKLY**2 * (now - then).days / 7


def estimate(state: State, as_of: dt.date) -> Estimate:
    """The one and three rep max on ``as_of``, its range wider by every day since the last set that said something."""
    var = state.var + _moved(state.day, max(as_of, state.day))
    part, spread = share(3)
    one, three = state.level, state.level + math.log(part)
    one_sd, three_sd = math.sqrt(var), math.sqrt(var + spread**2)
    return Estimate(*(math.exp(value) for value in (
        one, one - RANGE * one_sd, one + RANGE * one_sd, three, three - RANGE * three_sd, three + RANGE * three_sd)))
