"""The Strength screen's page (``PageName.STRENGTH``): ``strength_history``'s exercises over every log on record, as
the screen draws them."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from itertools import groupby

from sqlalchemy.orm import Session

from traen.analytics.strength_execution import LoggedSet
from traen.analytics.strength_history import (
    ExerciseDay,
    ExerciseHistory,
    exercise_histories,
    strength_logs,
    strength_maxes,
)
from traen.analytics.strength_max import estimate, ladder_of
from traen.schemas.strength_page import (
    DatedLoad,
    EstimatePoint,
    ExerciseRow,
    ExerciseSession,
    MaxTest,
    MaxTestSet,
    RepMax,
    StrengthPayload,
    TypedMax,
)

#: Every log on record.
_ALL_DAYS = 365 * 50
#: A lift is ready for a test once this many of its sessions are on record, with sets that said something of its max
#: on this many days of the last four weeks, so the first single never rests on an old estimate (E-S305).
READY_SESSIONS, READY_DAYS, READY_WITHIN_DAYS = 3, 2, 28


def build_strength_page(session: Session, *, as_of: dt.date, generated_at: dt.datetime) -> StrengthPayload:
    return StrengthPayload(generated_at=generated_at, today=as_of, exercises=[
        _exercise(history, as_of) for history in histories_of(session, as_of=as_of)])


def histories_of(session: Session, *, as_of: dt.date) -> list[ExerciseHistory]:
    """Every exercise on record with its typed maxes, warm-ups left out, the most recently done first."""
    logs = strength_logs(session, as_of=as_of, lookback_days=_ALL_DAYS)
    return [history for history in exercise_histories(logs, strength_maxes(session)) if not history.kind.warm_up]


def _exercise(history: ExerciseHistory, as_of: dt.date) -> ExerciseRow:
    now, tested, best = history.estimate(as_of), history.tested, history.best
    last = history.evidence[-1] if now else None
    recent = [seen for seen in history.evidence if (as_of - seen.day).days < READY_WITHIN_DAYS]
    ready = history.kind.testable and len(history.days) >= READY_SESSIONS and len(recent) >= READY_DAYS
    return ExerciseRow(
        key=history.key, title=history.title, body_part=history.kind.body_part, unit=history.unit,
        estimated=history.kind.estimated,
        one=_rep_max(now.one, now.one_low, now.one_high) if now else None,
        three=_rep_max(now.three, now.three_low, now.three_high) if now else None,
        est_from=last.basis if last else None, est_on=last.day if last else None,
        tested=DatedLoad(load=tested.load, reps=1, date=tested.day) if tested else None,
        best=DatedLoad(load=best.load, reps=best.reps, date=best.day) if best else None,
        testable=history.kind.testable, test=_test(now.one, history.unit) if ready else None,
        curve=[_point(history, at) for at in range(len(history.states))],
        maxes=[TypedMax(id=typed.id, load=typed.load, unit=typed.load_unit, reps=typed.reps, date=typed.lifted_on)
               for typed in reversed(history.maxes)],
        sessions=[_session(day) for day in reversed(history.days)],
    )


def _rep_max(load: float, low: float, high: float) -> RepMax:
    return RepMax(load=round(load, 1), low=round(low, 1), high=round(high, 1))


def _test(one: float, unit: str) -> MaxTest:
    ladder = ladder_of(one, unit)
    return MaxTest(warm_up=[MaxTestSet(reps=reps, load=load) for reps, load in ladder.warm_up], first=ladder.first,
                   step=ladder.step, last_step=ladder.last_step)


def _point(history: ExerciseHistory, at: int) -> EstimatePoint:
    seen, state = history.evidence[at], history.states[at]
    then = estimate(state, state.day)
    return EstimatePoint(**_rep_max(then.one, then.one_low, then.one_high).model_dump(), date=state.day,
                         tested=seen.basis == "tested")


def _session(day: ExerciseDay) -> ExerciseSession:
    return ExerciseSession(
        date=day.log.day, activity_key=day.log.activity_key, session_id=day.log.session_id, sets=sets_label(day.sets),
        top=max((value.done.actual_load for value in day.sets
                 if value.done.actual_load and value.done.load_semantics == "external"), default=None),
    )


def sets_label(sets: Iterable[LoggedSet]) -> str:
    """The sets in order, neighbours at one load together: "60 kg × 8 · 80 kg × 5, 5, 4", "12, 12 reps"."""
    parts = []
    for (load, measure), run in groupby(sets, key=lambda value: (_load(value), _measure(value))):
        doses = ", ".join(_dose(value) for value in run)
        parts.append(f"{load} × {doses}{measure.removeprefix(' reps')}" if load else f"{doses}{measure}")
    return " · ".join(parts)


def _load(value: LoggedSet) -> str:
    """The weight, when one was lifted and is known: a planned range is what the plan asked."""
    done = value.done
    if not done.actual_load:
        return ""
    said = f"{done.actual_load:g} {done.load_unit if done.load_unit in ('kg', 'lb') else 'kg'}"
    return {"external": said, "added_to_bodyweight": f"+{said}", "assistance": f"{said} help"}[done.load_semantics]


def _measure(value: LoggedSet) -> str:
    unit = " s" if value.done.mode == "time" else " reps"
    return f"{unit} a side" if value.done.side == "each_side" else unit


def _dose(value: LoggedSet) -> str:
    """The reps or seconds done; for a set ticked against a range, the range."""
    done, target = value.done, value.target
    exact = done.actual_seconds if done.mode == "time" else done.actual_reps
    if exact is not None:
        return f"{exact:g}"
    if target is None or target.target_reps_min is None:
        return "?"
    return f"{target.target_reps_min}–{target.target_reps_max or '?'}"
