"""The coach's wake-ups: when it asked to be woken, what wakes it, and how each one ends (``coach_wake_ups``).

The in-app coach acts only when a message comes. With a wake-up it brings one about: a note to itself, the latest day it
is to be woken, and at most one thing that wakes it sooner. It sets them with the chat's ``wake_ups`` tool. Code watches
for the moment and the coach decides what it means (ChronosBench, arXiv 2601.09382): what is due goes out in a look
(``traen.chat.looks``, which holds the hours and the limits a day).

**What wakes it sooner**, read from what traen stores each time it is asked (:func:`standing`):

- ``session``: a planned session is done, by the completion rule (``traen.plan.completion``). Its id stays when it is
  moved, so the wake-up follows it; one taken out of the plan leaves only the latest day.
- ``next``: a session of a kind is in: one on or after the day the wake-up was set, which reached traen after it was
  set. ``run`` is any run but a standing commitment's (a commute); ``run/long`` completes a planned long run.
- ``answer``: a check-in is answered after the wake-up was set, at the level it names (``traen.interactions.levels``),
  or at all where it names none.

What this coach entered itself (:data:`OWN`) does not wake it: it was in that conversation. The latest day holds
whatever comes or does not, and a wake-up that could not be sent on it stays open until it is.

**A wake-up ends once** (``ended``), and its row is otherwise never changed: it woke the coach (:func:`woke`; a look
that failed opens it again, :func:`reopen`), the coach closed it (:func:`close`), or it was due when a weekly review
began, which settles the days it was about (:func:`reviewed`). One the athlete was told of ends by no review: they wait
for an answer, so it is looked at, or closed by the coach.

:data:`AT_ONCE` and :data:`WITHIN` are conventions, limits on cost and attention and no training rule (E-S338). Weeks
ahead are the weekly review's to plan, and an agent that times itself alone sleeps through what it should have seen
(ReLiveGym, arXiv 2610.00710): so the reviews and the looks keep their own schedule, and a wake-up only adds to it.
"""

from __future__ import annotations

import datetime as dt
import secrets
import uuid
from collections.abc import Iterable, Sequence
from typing import Any, NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.coach.events import Event
from traen.db.coach_chat_models import WOKE, CoachWakeUp
from traen.db.interactions_models import Answer
from traen.db.models import ActivityResult, RawActivity
from traen.db.scoped import get_plan_session
from traen.enums import SportType
from traen.interactions import schedule
from traen.interactions.levels import parse_level, reaches
from traen.interactions.store import check_in_status, get_question
from traen.plan.completion import OFF_DAY_REACH, commitment_shaped_activity_ids, completions_between
from traen.plan.dates import weekday_name
from traen.plan.session_read import date_or_none, dated_rows, general_info
from traen.refusal import Refused
from traen.timezone import athlete_day, naive_utc, utc_bounds_for_local_days, utc_stamp

#: How many may be open at once, and how far ahead the latest day may lie.
AT_ONCE = 5
WITHIN = dt.timedelta(days=28)
#: The ``source`` on what the in-app coach records of the athlete's words (``traen.app.surface.channel_of``).
OWN = "chat"
#: What is said of a planned session that has no trace once its day is over: a look weighs it as the event it is
#: (``traen.chat.looks``).
NO_TRACE = "has no recording or log, and its day is over"


class Trigger(NamedTuple):
    """What wakes the coach before the latest day: one of ``WAKE_UP_TRIGGERS``, which one, and an answer's level."""

    kind: str
    ref: str
    level: str | None = None


class _Fact(NamedTuple):
    """What traen holds of the thing a wake-up waits for: ``said`` for the coach, and once it has come, since when
    (naive UTC) and its day."""

    said: str
    at: dt.datetime | None = None
    day: dt.date | None = None


class Standing(NamedTuple):
    """An open wake-up as it stands. ``due`` is since when it should wake the coach (naive UTC; None: not yet), ``by``
    how it then ends, ``day`` the day of what made it due, and ``said`` what traen holds of what it waits for (empty
    where it waits for its day alone)."""

    row: CoachWakeUp
    due: dt.datetime | None
    by: str | None
    day: dt.date
    said: str


def _on(day: dt.date) -> str:
    return f"{weekday_name(day)} {day.isoformat()}"


def _midnight(day: dt.date) -> dt.datetime:
    """The moment ``day`` begins on the athlete's clock, in naive UTC."""
    return naive_utc(utc_bounds_for_local_days(day, day)[0])


# ── what a wake-up waits for ──────────────────────────────────────────────────────────────────────────────────
class _Planned(NamedTuple):
    """The session a wake-up names, as the plan holds it now, and the activity that completes it: when that reached
    traen, who entered it, and its day."""

    name: str
    day: dt.date
    came: tuple[dt.datetime, str, dt.date] | None


def _planned(s: Session, ref: str) -> _Planned | None:
    row = get_plan_session(s, ref)
    day = date_or_none(row.iso_week, row.day) if row is not None else None
    if row is None or day is None:
        return None
    done = completions_between(s, day, day).get(ref)
    came = None
    if done is not None:
        at, by = s.execute(select(RawActivity.ingested_at, RawActivity.generated_by).where(
            RawActivity.id == done.activity.raw_activity_id)).one()
        came = (at, by, athlete_day(done.activity.started_at))
    return _Planned(f"Session {ref} ({row.sport}, {_on(day)})", day, came)


def _session_fact(s: Session, row: CoachWakeUp, today: dt.date) -> _Fact:
    planned = _planned(s, row.sooner_ref)
    if planned is None:
        return _Fact(f"Session {row.sooner_ref} is no longer in the plan.")
    if planned.came is None:
        return _Fact(f"{planned.name} {NO_TRACE if planned.day < today else 'has no recording or log yet'}.")
    at, by, day = planned.came
    if by == OWN:
        return _Fact(f"{planned.name} is logged, by you.")
    return _Fact(f"{planned.name} has a recording or log.", max(at, row.created_at), day)


def _next_fact(s: Session, row: CoachWakeUp, today: dt.date) -> _Fact:
    sport, _, workout = row.sooner_ref.partition("/")
    since = athlete_day(row.created_at)
    came = s.execute(
        select(ActivityResult, RawActivity.ingested_at, RawActivity.provider_activity_id)
        .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        .where(ActivityResult.sport_type == SportType(sport), ActivityResult.started_at >= _midnight(since),
               RawActivity.ingested_at > row.created_at, RawActivity.generated_by != OWN)
        .order_by(RawActivity.ingested_at)).all()
    if came:
        first, last = since - OFF_DAY_REACH, today + OFF_DAY_REACH
        completes = {done.activity.id: ref for ref, done in completions_between(s, first, last).items()}
        if workout:
            kind = {p.id for _day, p in dated_rows(s, first, last)[2]
                    if p.sport == sport and general_info(p).get("workout_type") == workout}
            came = [one for one in came if completes.get(one[0].id) in kind]
        else:
            commutes = commitment_shaped_activity_ids(s, [one[0] for one in came], resolving_session_ids=set())
            came = [one for one in came if one[0].id in completes or str(one[0].id) not in commutes]
    if not came:
        return _Fact(f"No {row.sooner_ref} session has come in since.")
    activity, at, key = came[0]
    day = athlete_day(activity.started_at)
    return _Fact(f"The next {row.sooner_ref} session is in: activity {key}, {_on(day)}.", at, day)


def _answer_fact(s: Session, row: CoachWakeUp, _today: dt.date) -> _Fact:
    answers = s.scalars(select(Answer).where(
        Answer.question_id == row.sooner_ref, Answer.source != OWN, Answer.created_at > utc_stamp(row.created_at))
        .order_by(Answer.created_at)).all()
    at_level = f" at {row.sooner_level}" if row.sooner_level else ""
    for answer in answers:
        if row.sooner_level is None or reaches(row.sooner_level, answer.value):
            day = dt.date.fromisoformat(answer.answer_date)
            return _Fact(f"Check-in {row.sooner_ref} has an answer{at_level}, for {_on(day)}.",
                         naive_utc(dt.datetime.fromisoformat(answer.created_at)), day)
    return _Fact(f"Check-in {row.sooner_ref} has had no answer{at_level} since.")


_FACTS = {"session": _session_fact, "next": _next_fact, "answer": _answer_fact}


def open_ones(s: Session) -> list[CoachWakeUp]:
    return list(s.scalars(select(CoachWakeUp).where(CoachWakeUp.ended.is_(None))
                          .order_by(CoachWakeUp.latest, CoachWakeUp.created_at, CoachWakeUp.id)))


def standing(s: Session, *, now: dt.datetime) -> list[Standing]:
    """Every open wake-up as it stands at ``now``, the soonest latest day first."""
    today = athlete_day(now)
    out = []
    for row in open_ones(s):
        fact = _FACTS[row.sooner](s, row, today) if row.sooner else _Fact("")
        begins = _midnight(row.latest) if row.latest <= today else None
        if fact.at is not None:
            due = fact.at if begins is None else min(fact.at, begins)
            out.append(Standing(row, due, "sooner", fact.day, fact.said))
        else:
            out.append(Standing(row, begins, None if begins is None else "latest", row.latest, fact.said))
    return out


# ── what the coach reads of one ───────────────────────────────────────────────────────────────────────────────
def _waits_for(row: CoachWakeUp) -> dict[str, str]:
    """What wakes it sooner, in the tool's own words, so that a wake-up can be set again as it was."""
    name = {"session": "session", "next": "next_session", "answer": "check_in"}.get(row.sooner)
    said = {name: row.sooner_ref} if name else {}
    return said | ({"answer": row.sooner_level} if row.sooner_level else {})


def view(one: Standing) -> dict[str, Any]:
    """An open wake-up as the tool answers it."""
    row = one.row
    out: dict[str, Any] = {"id": row.id, "note": row.note, "latest": row.latest.isoformat(), **_waits_for(row),
                           "athlete_waits": row.awaited, "set_on": athlete_day(row.created_at).isoformat()}
    if one.said:
        out["now"] = one.said
    if one.due is not None:
        out["due_since"] = athlete_day(one.due).isoformat()
    return out


def in_brief(one: Standing) -> str:
    """An open wake-up in a few words, for the chat's system line: ids and days, never its note, which is the coach's
    own text and may quote the athlete."""
    row = one.row
    said = [f"{_on(row.latest)} at the latest"]
    if row.sooner:
        waits = {"session": f"session {row.sooner_ref}", "next": f"the next {row.sooner_ref} session",
                 "answer": f"an answer to check-in {row.sooner_ref}"}[row.sooner]
        said.append(f"sooner with {waits}{f' at {row.sooner_level}' if row.sooner_level else ''}")
    if row.awaited:
        said.append("the athlete waits")
    if one.due is not None:
        said.append(f"due since {_on(athlete_day(one.due))}")
    return f"{row.id} ({', '.join(said)})"


def due(s: Session, *, now: dt.datetime) -> list[Event]:
    """The wake-ups that are due, as a look is sent them: the note in quotation marks, what traen holds of what it
    waited for, and whether the athlete waits."""
    found = []
    for one in standing(s, now=now):
        if one.due is None:
            continue
        row = one.row
        came = "" if one.by == "sooner" else " Its latest day has come."
        line = (f"Your wake-up {row.id}, set {_on(athlete_day(row.created_at))} for {_on(row.latest)} at the latest: "
                f"\"{' '.join(row.note.split())}\"{came}{f' {one.said}' if one.said else ''}"
                f"{' You told me that you would look.' if row.awaited else ''}")
        found.append(Event("promise" if row.awaited else "wake_up", row.id, one.day, one.due, line, by=one.by))
    return found


# ── setting one ───────────────────────────────────────────────────────────────────────────────────────────────
def _checked(s: Session, trigger: Trigger, *, latest: dt.date, today: dt.date) -> Trigger:
    """``trigger`` as it is stored, refused where it could never come: silently, the coach would wait for nothing."""
    if trigger.kind == "session":
        planned = _planned(s, trigger.ref)
        if planned is None:
            raise Refused(f"no session {trigger.ref!r} in the plan", code="NO_SUCH_SESSION")
        if planned.came is not None and planned.came[1] != OWN:
            raise Refused(f"{planned.name} already has a recording or log: there is nothing to wait for")
        if planned.day >= latest:
            raise Refused(f"{planned.name} is not before {_on(latest)}, and that morning wakes you whatever has come: "
                          "set a later latest day")
        if planned.day < today - OFF_DAY_REACH:
            raise Refused(f"{planned.name} is too long ago for a recording to be matched to it")
        return trigger
    if trigger.kind == "next":
        sport, workout = schedule.parse_session_kind(trigger.ref, "next_session")
        return trigger._replace(ref=f"{sport}/{workout}" if workout else sport)
    question = get_question(s, trigger.ref)
    if question is None:
        raise Refused(f"no check-in with id {trigger.ref!r}")
    if schedule.asked_on(question) == "not_asked" or check_in_status(
            question.active_from, question.active_to, today=today) == "ended":
        raise Refused(f"check-in {trigger.ref} is not asked any more")
    return trigger if trigger.level is None else trigger._replace(
        level=parse_level(question.kind, trigger.level, "answer"))


def add(s: Session, *, note: str, latest: dt.date, awaited: bool, trigger: Trigger | None,
        now: dt.datetime) -> CoachWakeUp:
    """Set a wake-up, or return the open one that says the same (a call that is run again). The caller holds the
    thread's lock (``traen.chat.store.locked_thread``), so two calls cannot pass :data:`AT_ONCE` together."""
    today = athlete_day(now)
    if not today < latest <= today + WITHIN:
        raise Refused(f"latest is a day from {_on(today + dt.timedelta(days=1))} to {_on(today + WITHIN)}, not "
                      f"{_on(latest)}")
    note = note.strip()
    if not note:
        raise Refused("note is empty: write what to look at and what it decides")
    if trigger is not None:
        trigger = _checked(s, trigger, latest=latest, today=today)
    says = {"note": note, "latest": latest, "awaited": awaited, "sooner": trigger and trigger.kind,
            "sooner_ref": trigger and trigger.ref, "sooner_level": trigger and trigger.level}
    held = open_ones(s)
    for row in held:
        if all(getattr(row, name) == value for name, value in says.items()):
            return row
    if len(held) >= AT_ONCE:
        raise Refused(f"{AT_ONCE} wake-ups are open, which is as many as there may be: close one in the same call "
                      f"({', '.join(row.id for row in held)})", code="WAKE_UPS_FULL")
    row = CoachWakeUp(id=f"wake_{secrets.token_hex(5)}", created_at=naive_utc(now), **says)
    s.add(row)
    s.flush()
    return row


# ── ending one ────────────────────────────────────────────────────────────────────────────────────────────────
def _end(rows: Iterable[CoachWakeUp], ended: str, *, now: dt.datetime, turn_id: uuid.UUID | None = None) -> None:
    for row in rows:
        row.ended, row.ended_at, row.turn_id = ended, naive_utc(now), turn_id


def close(s: Session, ids: Sequence[str], *, now: dt.datetime) -> list[str]:
    """Close the wake-ups of ``ids`` that are open and return their ids. One that has ended stays as it ended, so the
    coach may name the one that has just woken it; an id that is no wake-up's is refused."""
    rows = s.scalars(select(CoachWakeUp).where(CoachWakeUp.id.in_(ids)).order_by(CoachWakeUp.id)).all()
    if unknown := sorted(set(ids) - {row.id for row in rows}):
        raise Refused(f"no wake-up with id {', '.join(unknown)}", code="NO_SUCH_WAKE_UP")
    still = [row for row in rows if row.ended is None]
    _end(still, "closed", now=now)
    s.flush()
    return [row.id for row in still]


def woke(s: Session, found: Iterable[Event], turn_id: uuid.UUID, *, now: dt.datetime) -> None:
    """The wake-ups among ``found`` (:func:`due`) have woken the coach, in the look ``turn_id`` answers."""
    by = {event.ref: event.by for event in found if event.by is not None}
    for row in s.scalars(select(CoachWakeUp).where(CoachWakeUp.id.in_(by), CoachWakeUp.ended.is_(None))):
        _end([row], by[row.id], now=now, turn_id=turn_id)
    s.flush()


def reopen(s: Session, turn_id: uuid.UUID) -> None:
    """The look that ``turn_id`` answered failed: what woke the coach is still to be looked at."""
    for row in s.scalars(select(CoachWakeUp).where(CoachWakeUp.turn_id == turn_id, CoachWakeUp.ended.in_(WOKE))):
        row.ended = row.ended_at = row.turn_id = None
    s.flush()


def reviewed(s: Session, *, began: dt.datetime, now: dt.datetime) -> None:
    """A weekly review that began at ``began`` (naive UTC) is done: what the coach had set for itself alone and was due
    by then ends with it."""
    _end([one.row for one in standing(s, now=now)
          if one.due is not None and one.due <= began and not one.row.awaited], "reviewed", now=now)
    s.flush()
