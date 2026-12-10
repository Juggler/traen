"""On which days a check-in is asked — the ONE rule every reader of a check-in's days calls.

A check-in (``traen.db.interactions_models.Question``) is asked:

- ``daily``: every day of its window;
- ``sessions``: on each day of its window the plan holds a session of ``on_sport`` (and
  ``on_workout_type``, when set, matched as the plan stores ``general_info.workout_type``). The
  plan as it stands decides: a session moved before its day moves the question with it, a removed
  one un-asks the day, and a past day is fixed because the past/done guard freezes the sessions
  on it. Two matching sessions on one day are one asked day (one answer per question and day);
- anything else (``once``, written by the retired in-app agents): on no day. Today does not show
  it and the read says so, rather than reading as answered.

Its readers: Today's card and the evening reminder (``store.due_check_ins``), the missing days
in ``list_interactions`` (``traen.interactions.athlete_input``), the push when a check-in is
created or moved (``traen.app.tools.interactions``) and the plan measure of a check-in's answers
(``traen.analytics.plan_measures.print_checkin_answers``). Before this module each kept its own
copy of the rule, and each fix of one copy left the others wrong (the window moved forward, the
UTC "yesterday", the one-offs hidden only in the browser): the harness check ``checkin-schedule``
fails a module outside this one and the store that reads ``cadence`` or the ``on_*`` columns.

**Each asked day before today has one state** (:class:`DayState`), never folded together (E-S125:
exposure is read first, and a missing answer's mechanism is stated, E-S26):

- ``answered``;
- ``missing``: asked, no answer — for a daily check-in, and for a session check-in whose
  session was done (an activity matched to it);
- ``not_done``: a session check-in whose planned session has no matched activity and no answer.

A session done on another day than planned follows its activity: an answer on the activity's
day answers the planned day too (a long run planned Sunday and run and answered Saturday is one
answered day, not an answer and a gap), and a session planned on an earlier day and done today is
asked today (:func:`asked_today`), so its planned day is not missing while today's card can still
take the answer. An answer on any day of the window is kept and listed by
the read whatever this rule says: the athlete's words are never dropped.

No answer is ever read as a zero or as "no symptoms"; this module counts days, it rates nothing.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from traen.db.interactions_models import Answer, Question

AskedOn = Literal["daily", "sessions", "not_asked"]
DayState = Literal["answered", "missing", "not_done"]

#: The word that sets a check-in back to every day (``update_check_in(on_session="daily")``).
DAILY = "daily"
#: What a check-in asked on no day is, on Today: :func:`describe`'s words, which the brief's line prints alone.
NOT_ON_TODAY = "not on Today"


def session_vocabulary() -> dict[str, frozenset[str]]:
    """Each plan sport and the workout types its prescription model takes, read from the models
    themselves so a type added there is accepted here. ``other`` has no workout type."""
    from traen.plan.prescriptions.bike import BikeGeneralInfo
    from traen.plan.prescriptions.run import RunGeneralInfo
    from traen.plan.prescriptions.strength import StrengthGeneralInfo
    from traen.plan.prescriptions.swim import SwimGeneralInfo

    models = {"run": RunGeneralInfo, "bike": BikeGeneralInfo, "swim": SwimGeneralInfo,
              "strength": StrengthGeneralInfo}
    out = {sport: frozenset(get_args(model.model_fields["workout_type"].annotation))
           for sport, model in models.items()}
    out["other"] = frozenset()
    return out


def parse_on_session(value: str) -> tuple[str, str | None] | None:
    """``"run/long"`` as ``("run", "long")``, ``"run"`` as ``("run", None)``, ``"daily"`` as None.

    Refused (``ValueError``, naming what is accepted) when the sport or the workout type is not
    one the plan can hold: a misspelt type would match no session, and the check-in would be asked
    on no day, silently."""
    text = value.strip().casefold()
    if text == DAILY:
        return None
    sport, _, kind = text.partition("/")
    sport, kind = sport.strip(), kind.strip()
    vocabulary = session_vocabulary()
    if sport not in vocabulary:
        raise ValueError(f"on_session sport must be one of {sorted(vocabulary)} (or 'daily'), not {sport!r}")
    if not kind:
        return sport, None
    if kind not in vocabulary[sport]:
        types = sorted(vocabulary[sport])
        raise ValueError(
            f"{sport} has no workout type {kind!r}: use one of {types}" if types
            else f"{sport} sessions carry no workout type: pass {sport!r} alone"
        )
    return sport, kind


def asked_on(question: Question) -> AskedOn:
    if question.cadence == "daily":
        return "daily"
    if question.cadence == "sessions" and question.on_sport:
        return "sessions"
    return "not_asked"


def describe(question: Question) -> str:
    """How the check-in is asked, in a few words, for a reader of the check-in."""
    kind = asked_on(question)
    if kind == "daily":
        return "daily"
    if kind == "sessions":
        return f"on {on_session_label(question)} session days"
    return f"not asked: an older one-off, {NOT_ON_TODAY}"


def on_session_label(question: Question) -> str | None:
    """``"run/long"`` or ``"run"`` for a session check-in, else None."""
    if asked_on(question) != "sessions":
        return None
    return f"{question.on_sport}/{question.on_workout_type}" if question.on_workout_type else question.on_sport


class AskedDay(BaseModel):
    """One asked day before today and what became of it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    day: dt.date
    state: DayState
    #: A session check-in whose session was done on another day: the day it was done (and
    #: answered, when ``state`` is ``answered``).
    done_on: dt.date | None = None


class Schedule(BaseModel):
    """A check-in's asked days, as of the athlete's ``today``. Whether today is asked is
    :func:`asked_today`'s alone."""

    model_config = ConfigDict(extra="forbid")

    asked_on: AskedOn
    #: Asked days before today, oldest first, each with its state.
    past: list[AskedDay]
    #: The first asked day after today inside the window, if one is known: a session check-in with
    #: no matching session planned yet has none.
    next_asked: dt.date | None

    def days(self, state: DayState) -> list[dt.date]:
        return [d.day for d in self.past if d.state == state]


def _answered(s: Session, question: Question, answered: set[str] | None) -> set[str]:
    if answered is not None:
        return answered
    return {d for (d,) in s.execute(select(Answer.answer_date).where(Answer.question_id == question.id))}


def schedule(
    s: Session, question: Question, since: dt.date | None, *, today: dt.date, answered: set[str] | None = None,
) -> Schedule:
    """``question``'s asked days as of the athlete's ``today``: each one from ``since`` (None: its
    first day) through yesterday with its state, and the next asked day after today — all inside
    its window. ``answered``: its answer dates, when the caller read
    them for several questions at once."""
    kind = asked_on(question)
    first, last = dt.date.fromisoformat(question.active_from), dt.date.fromisoformat(question.active_to)
    lo = max(since, first) if since is not None else first
    if kind == "not_asked" or last < lo:
        return Schedule(asked_on=kind, past=[], next_asked=None)
    answers = _answered(s, question, answered)
    if kind == "daily":
        through = min(last, today - dt.timedelta(days=1))
        past = [
            AskedDay(day=d, state="answered" if d.isoformat() in answers else "missing")
            for d in (lo + dt.timedelta(days=i) for i in range((through - lo).days + 1))
        ]
        following = max(first, today + dt.timedelta(days=1))
        return Schedule(asked_on=kind, past=past, next_asked=following if following <= last else None)
    return _session_schedule(s, question, lo, last, today=today, answers=answers)


def _matching_sessions(s: Session, question: Question, lo: dt.date, hi: dt.date) -> list[tuple[dt.date, object]]:
    """``[(date, PlanSession)]`` of the plan's sessions in ``lo``..``hi`` that match the check-in."""
    from traen.plan.session_read import dated_rows, general_info

    _weeks, _rows, dated = dated_rows(s, lo, hi)
    return [
        (day, row) for day, row in dated
        if row.sport == question.on_sport
        and (question.on_workout_type is None or general_info(row).get("workout_type") == question.on_workout_type)
    ]


def _done_days(s: Session, sessions: list[object], lo: dt.date, hi: dt.date) -> dict[str, dt.date]:
    """Each session id among ``sessions`` that an activity is matched to, with the athlete-local day
    of the earliest such activity. Read over the range widened by a week each side: a session can
    be done a few days off its planned day."""
    from traen.db.models import ActivityResult, RawActivity
    from traen.timezone import athlete_day, utc_bounds_for_local_days

    if not sessions:
        return {}
    wanted = {row.id for row in sessions}
    first, last = utc_bounds_for_local_days(lo - dt.timedelta(days=7), hi + dt.timedelta(days=7))
    rows = s.execute(
        select(ActivityResult.planned_session_id, RawActivity.completion_claim, ActivityResult.started_at)
        .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        .where(ActivityResult.started_at >= first, ActivityResult.started_at <= last,
               RawActivity.superseded_by.is_(None),
               or_(ActivityResult.planned_session_id.is_not(None), RawActivity.completion_claim.is_not(None)))
    ).all()
    done: dict[str, dt.date] = {}
    for row in rows:
        # A link is the session's own id (traen.plan.match_source).
        for link in {row.planned_session_id, row.completion_claim} & wanted:
            day = athlete_day(row.started_at)
            done[link] = min(done.get(link, day), day)
    return done


_RANK = {"answered": 2, "missing": 1, "not_done": 0}


def _session_schedule(
    s: Session, question: Question, lo: dt.date, last: dt.date, *, today: dt.date, answers: set[str],
) -> Schedule:
    """The plan read once over ``lo``..``last`` (the window's end): the days before today with their
    states, and the first asked day after today. A day whose session was done today and is not
    answered yet is left out while :func:`asked_today` asks the check-in (the one rule): today's
    answer is that day's answer, so it is not missing yet."""
    if last < lo:
        return Schedule(asked_on="sessions", past=[], next_asked=None)
    matching = _matching_sessions(s, question, lo, last)
    past_sessions = [(day, row) for day, row in matching if day < today]
    done = _done_days(s, [row for _day, row in past_sessions], lo, min(last, today))
    by_day: dict[dt.date, AskedDay] = {}
    asked_today_for: set[dt.date] = set()
    for day, row in past_sessions:
        done_on = done.get(row.id)
        moved = done_on if done_on is not None and done_on != day else None
        if done_on == today:
            asked_today_for.add(day)
        if day.isoformat() in answers or (moved is not None and moved.isoformat() in answers):
            state: DayState = "answered"
        elif done_on is not None:
            state = "missing"
        else:
            state = "not_done"
        entry = AskedDay(day=day, state=state, done_on=moved)
        held = by_day.get(day)
        if held is None or _RANK[state] > _RANK[held.state]:
            by_day[day] = entry
    if asked_today_for and not asked_today(s, question, today=today):
        asked_today_for = set()
    upcoming = sorted({day for day, _row in matching if day > today})
    return Schedule(
        asked_on="sessions",
        past=[by_day[d] for d in sorted(by_day) if d not in asked_today_for or by_day[d].state == "answered"],
        next_asked=upcoming[0] if upcoming else None,
    )


#: How far from its planned day a session is looked for when it is run on another day.
OFF_DAY_REACH = dt.timedelta(days=7)


def asked_today(s: Session, question: Question, *, today: dt.date) -> bool:
    """Whether ``today`` is an asked day: what Today shows, and what decides a push.

    A session check-in is asked today when a matching session is planned today and was not already
    done on an earlier day, or when a matching session planned on another day of its window was
    done today (its activity is matched to it): the card follows a session run off its day, as the
    past days' states do. Reads the plan and the activities within :data:`OFF_DAY_REACH` of today."""
    if not question.active_from <= today.isoformat() <= question.active_to:
        return False
    kind = asked_on(question)
    if kind == "daily":
        return True
    if kind != "sessions":
        return False
    first, last = dt.date.fromisoformat(question.active_from), dt.date.fromisoformat(question.active_to)
    lo, hi = max(first, today - OFF_DAY_REACH), min(last, today + OFF_DAY_REACH)
    matching = _matching_sessions(s, question, lo, hi)
    if not matching:
        return False
    done = _done_days(s, [row for _day, row in matching], lo, hi)
    for day, row in matching:
        done_on = done.get(row.id)
        if day == today and (done_on is None or done_on >= today):
            return True
        if day != today and done_on == today:
            return True
    return False
