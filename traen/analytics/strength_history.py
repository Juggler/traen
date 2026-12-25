"""Every exercise the athlete has logged, with what was lifted on each day and what it says of the one rep max
(WORKLOG D317): THE one builder for the Strength screen, the session page's trend and the query table
``strength_exercises``, so they never disagree.

An exercise is its stable id, or its name when it has none (:func:`exercise_key`). Warm-up sets are left out: they
have an id or a name of their own and are no exercise.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.activity_view import completed_sessions
from traen.analytics.strength_catalogue import ESTIMATED, ExerciseKind, kind_of
from traen.analytics.strength_execution import LoggedSet, counted_sets, exercise_identity, logged_sets
from traen.analytics.strength_max import (
    LOOKBACK_DAYS,
    Estimate,
    Evidence,
    State,
    estimate,
    evidence_of,
    followed,
)
from traen.db.models import ActivityResult, RawActivity
from traen.enums import SportType
from traen.plan.dates import iso_week_of
from traen.plan.loader import readable_weeks
from traen.schemas.strength import PERFORMED, StrengthSetActual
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


class ExerciseHistory(NamedTuple):
    key: str
    #: The stable id, None for an exercise only its name tells apart.
    exercise_id: str | None
    title: str
    kind: ExerciseKind
    #: Oldest first.
    days: list[ExerciseDay]
    #: ``kg`` or ``lb``, the latest weighted day's; None for an exercise never done against an outside weight.
    unit: str | None
    #: What the estimate rests on, oldest first, and the state after each; both empty with no estimate.
    evidence: list[Evidence]
    states: list[State]

    @property
    def best(self) -> tuple[dt.date, StrengthSetActual] | None:
        """The heaviest set in :attr:`unit`, more reps breaking a tie and the latest day a full one."""
        sets = [(day.log.day, value.done) for day in self.days for value in day.sets
                if value.done.actual_load and value.done.actual_reps and value.done.load_unit == self.unit]
        return max(sets, key=lambda s: (s[1].actual_load, s[1].actual_reps, s[0]), default=None)

    @property
    def tested(self) -> Evidence | None:
        """The last lift done all out."""
        return next((e for e in reversed(self.evidence) if e.basis == "tested"), None)

    def estimate(self, as_of: dt.date) -> Estimate | None:
        return estimate(self.states[-1], as_of) if self.states else None


def exercise_key(done: StrengthSetActual) -> str:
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


def exercise_histories(logs: Iterable[StrengthLog]) -> list[ExerciseHistory]:
    """Each exercise of ``logs`` (oldest first), the most recently done first."""
    days: dict[str, list[ExerciseDay]] = defaultdict(list)
    for log in logs:
        grouped: dict[str, list[LoggedSet]] = defaultdict(list)
        for value in log.sets:
            done = value.done
            if done.status in PERFORMED and not kind_of(done.program_exercise_id, done.title).warm_up:
                grouped[exercise_key(done)].append(value)
        for key, sets in grouped.items():
            days[key].append(ExerciseDay(log, sets))
    histories = [_history(key, found) for key, found in days.items()]
    return sorted(histories, key=lambda h: (-h.days[-1].log.day.toordinal(), h.title))


def _history(key: str, days: list[ExerciseDay]) -> ExerciseHistory:
    latest = days[-1].sets[0].done
    # An exercise keeps its id through a rename, so its latest name is its name.
    kind = kind_of(latest.program_exercise_id, latest.title)
    weighed = [counted[1] for day in days if (counted := counted_sets(day.sets)) is not None]
    unit = weighed[-1] if weighed else None
    evidence = _evidence(days, unit) if unit is not None and kind.movement in ESTIMATED else []
    return ExerciseHistory(key, None if key.startswith("title:") else key, latest.title, kind, days, unit, evidence,
                           list(followed(evidence)))


def _evidence(days: list[ExerciseDay], unit: str) -> list[Evidence]:
    """One piece a calendar day, two sessions of one day read as one, every load in ``unit``."""
    since = days[-1].log.day - dt.timedelta(days=LOOKBACK_DAYS)
    by_day: dict[dt.date, list[LoggedSet]] = defaultdict(list)
    for day in days:
        if day.log.day >= since:
            by_day[day.log.day] += [_in_unit(value, unit) for value in day.sets]
    return [found for day, sets in sorted(by_day.items()) if (found := evidence_of(day, sets)) is not None]


def _in_unit(value: LoggedSet, unit: str) -> LoggedSet:
    done = value.done
    if done.load_unit == unit or done.load_unit not in ("kg", "lb") or done.actual_load is None:
        return value
    factor = _LB_PER_KG if unit == "lb" else 1 / _LB_PER_KG
    return value._replace(done=done.model_copy(update={"actual_load": done.actual_load * factor, "load_unit": unit}))
