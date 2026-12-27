"""Every exercise the athlete has logged, with what was lifted on each day and what it says of the one rep max
(WORKLOG D317): THE one builder for the Strength screen, the session page's trend and the query table
``strength_exercises``, so they never disagree.

An exercise is its stable id, or its name when it has none (:func:`exercise_key`), and its loads are all in one unit,
the one last used. A warm-up with an id or a name of its own is a history like any other, marked by its kind. A max
the athlete typed in (``StrengthMax``) speaks beside the logged sets: a single is a test, more reps a set with none
left.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable, Sequence
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.activity_view import completed_sessions
from traen.analytics.strength_catalogue import ExerciseKind, kind_of
from traen.analytics.strength_execution import LoggedSet, exercise_identity, logged_sets
from traen.analytics.strength_max import (
    LAPSES_DAYS,
    Estimate,
    Evidence,
    State,
    estimate,
    evidence_of,
    followed,
    says_most,
)
from traen.db.models import ActivityResult, RawActivity
from traen.db.strength_models import StrengthMax
from traen.enums import SportType
from traen.plan.dates import iso_week_of
from traen.plan.loader import readable_weeks
from traen.schemas.strength import PERFORMED, StrengthSetActual, StrengthSetComparison
from traen.timezone import athlete_day, athlete_zone, utc_bounds_for_local_days

_LB_PER_KG = 2.20462


class StrengthLog(NamedTuple):
    """One logged strength session: its sets as they were done."""

    day: dt.date
    activity_key: str
    session_id: str | None
    sets: list[LoggedSet]


class ExerciseDay(NamedTuple):
    """One exercise in one session, its performed sets in order."""

    log: StrengthLog
    sets: list[LoggedSet]


class Lift(NamedTuple):
    load: float
    reps: int
    day: dt.date


class ExerciseHistory(NamedTuple):
    key: str
    #: The stable id, None for an exercise only its name tells apart.
    exercise_id: str | None
    title: str
    kind: ExerciseKind
    #: Oldest first.
    days: list[ExerciseDay]
    #: ``kg`` or ``lb``; None for an exercise never done against an outside weight.
    unit: str | None
    #: What the estimate rests on, oldest first, and the state after each; both empty with no estimate.
    evidence: list[Evidence]
    states: list[State]
    #: The maxes typed in for it, oldest first, as they were typed.
    maxes: list[StrengthMax]

    @property
    def best(self) -> Lift | None:
        """The heaviest set against an outside weight or typed max, more reps breaking a tie and the latest day a
        full one."""
        return max((*(Lift(value.actual_load, value.actual_reps, day.log.day) for day in self.days
                      for value in (logged.done for logged in day.sets)
                      if value.actual_load and value.actual_reps and value.load_semantics == "external"),
                    *(Lift(in_unit(value.load, value.load_unit, self.unit), value.reps, value.lifted_on)
                      for value in self.maxes)), default=None)

    @property
    def tested(self) -> Evidence | None:
        """The last lift done all out."""
        return next((e for e in reversed(self.evidence) if e.basis == "tested"), None)

    def estimate(self, as_of: dt.date) -> Estimate | None:
        if not self.states or (as_of - self.states[-1].day).days > LAPSES_DAYS:
            return None
        return estimate(self.states[-1], as_of)


def exercise_key(done: StrengthSetActual | StrengthSetComparison) -> str:
    return (exercise_identity(done.program_exercise_id, done.prescription_id)
            or f"title:{' '.join(done.title.lower().split())}")


def strength_logs(db: Session, *, as_of: dt.date, lookback_days: int) -> list[StrengthLog]:
    """The strength sessions of the last ``lookback_days`` days that hold a set log, oldest first, each set as it
    was done. The planned session is the one the completion rule names (``activity_view.completed_sessions``), as
    the query snapshot and ``activity_detail`` name it."""
    zone = athlete_zone()
    start, _ = utc_bounds_for_local_days(as_of - dt.timedelta(days=lookback_days), as_of, zone)
    rows = db.execute(
        select(ActivityResult, RawActivity.provider_activity_id)
        .join(RawActivity, ActivityResult.raw_activity_id == RawActivity.id)
        .where(
            ActivityResult.sport_type == SportType.STRENGTH,
            ActivityResult.started_at >= start,
            ActivityResult.strength_sets.is_not(None),
        )
        .order_by(ActivityResult.started_at)
    ).all()
    weeks = readable_weeks(db, {iso_week_of(athlete_day(activity.started_at, zone)) for activity, _ in rows})
    planned = {session.id: session for week in weeks for session in week.sessions}
    completed = completed_sessions(db, [activity for activity, _ in rows])
    return [
        StrengthLog(athlete_day(activity.started_at, zone), key, session_id := completed.get(activity.id),
                    logged_sets(planned.get(session_id), activity.strength_sets))
        for activity, key in rows
    ]


def strength_maxes(db: Session) -> list[StrengthMax]:
    """The maxes the athlete typed in and has not taken back, oldest first."""
    return list(db.scalars(select(StrengthMax).where(StrengthMax.withdrawn_at.is_(None))
                           .order_by(StrengthMax.lifted_on, StrengthMax.created_at)))


def exercise_histories(logs: Iterable[StrengthLog], maxes: Iterable[StrengthMax] = ()) -> list[ExerciseHistory]:
    """Each exercise of ``logs`` (oldest first) with its typed ``maxes``, the most recently done first."""
    days: dict[str, list[ExerciseDay]] = defaultdict(list)
    for log in logs:
        grouped: dict[str, list[LoggedSet]] = defaultdict(list)
        for value in log.sets:
            if value.done.status in PERFORMED:
                grouped[exercise_key(value.done)].append(value)
        for key, sets in grouped.items():
            days[key].append(ExerciseDay(log, sets))
    typed: dict[str, list[StrengthMax]] = defaultdict(list)
    for value in maxes:
        typed[value.exercise_key].append(value)
    histories = [_history(key, found, typed[key]) for key, found in days.items()]
    return sorted(histories, key=lambda h: (-h.days[-1].log.day.toordinal(), h.title))


def _history(key: str, days: list[ExerciseDay], maxes: Sequence[StrengthMax]) -> ExerciseHistory:
    # An exercise keeps its id through a rename, so its latest name is its name; the last set's, since a warm-up set
    # that shares the id comes first.
    latest = days[-1].sets[-1].done
    kind = kind_of(latest.program_exercise_id, latest.title)
    unit = next((value.done.load_unit for day in reversed(days) for value in reversed(day.sets)
                 if value.done.actual_load and value.done.load_semantics == "external"),
                maxes[-1].load_unit if maxes else None)
    if unit is not None:
        days = [day._replace(sets=[_in_unit(value, unit) for value in day.sets]) for day in days]
    evidence = _evidence(days, maxes, unit) if kind.estimated else []
    return ExerciseHistory(key, None if key.startswith("title:") else key, latest.title, kind, days, unit, evidence,
                           list(followed(evidence)), list(maxes))


def _evidence(days: list[ExerciseDay], maxes: Sequence[StrengthMax], unit: str | None) -> list[Evidence]:
    """One piece a calendar day, two sessions of one day read as one: a test, else what the athlete typed, else the
    set that says most. A typed max that a set logged that day beats, heavier for as many reps, is no max."""
    by_day: dict[dt.date, list[LoggedSet]] = defaultdict(list)
    for day in days:
        by_day[day.log.day] += day.sets
    logged = [seen for day, sets in by_day.items() if (seen := evidence_of(day, sets)) is not None]
    typed = [seen for value in maxes
             if not _beaten(seen := Evidence(value.lifted_on, in_unit(value.load, value.load_unit, unit), value.reps, 0,
                                             "tested" if value.reps == 1 else "stated"), by_day[value.lifted_on])]
    ranked = sorted([*((seen.day, seen.basis == "tested", False, says_most(seen), seen) for seen in logged),
                     *((seen.day, seen.basis == "tested", True, says_most(seen), seen) for seen in typed)])
    return list({day: seen for day, *_, seen in ranked}.values())


def _beaten(typed: Evidence, sets: list[LoggedSet]) -> bool:
    return any((value.done.actual_load or 0) > typed.load and (value.done.actual_reps or 0) >= typed.reps
               and value.done.load_semantics == "external" for value in sets)


def in_unit(load: float, was: str, unit: str | None) -> float:
    """A load in ``was`` (kg or lb) as ``unit`` says it."""
    return load if was == unit else round(load * _LB_PER_KG if unit == "lb" else load / _LB_PER_KG, 1)


def _in_unit(value: LoggedSet, unit: str) -> LoggedSet:
    was = value.done.load_unit
    if was == unit or was not in ("kg", "lb"):
        return value

    def scaled(load: float | None) -> float | None:
        return None if load is None else in_unit(load, was, unit)

    done, target = value.done, value.target
    return value._replace(
        done=done.model_copy(update={"actual_load": scaled(done.actual_load), "load_unit": unit}),
        target=target and target.model_copy(update={
            "target_load_min": scaled(target.target_load_min), "target_load_max": scaled(target.target_load_max),
            "load_unit": unit}),
    )
