"""What happened since the last weekly review that may be worth a look before the next one (roadmap idea 24).

Fixed rules over what traen stores: no model reads anything here. :func:`open_events` returns the events nobody has
dealt with; when a look is due, and what the coach is told, is ``traen.chat.looks``. An event carries ids, days and a
line written here: never the athlete's words, which the coach reads with its own tools. The coach's own wake-ups
(:data:`WAKE_KINDS`) are events too, with a rule of their own: ``traen.coach.wake_ups``.

**The list is a convention** (E-S340: no source ranks events by their need of a prompt look), and so is every number
below. What stands behind each kind:

- ``comment``, ``report``, ``answer``: words the athlete wrote in the app, on a session, in a session report, as a
  free-text check-in answer. A report of symptoms has the best support of any event (E-S124, E-S222), and code cannot
  tell one from a routine note, so every note is treated alike: nothing holds it back but the grouping of what is
  written together. A report whose ratings alone change is no words.
- ``level``: a check-in answer that reaches the level its coach set for it (``traen.interactions.levels``), raised
  again on a later day only once an answer in between did not, or when it goes further: a pain that sits at its level
  is read over time (E-S23). traen ships no level, and an unanswered day is no answer.
- ``short``: a key session recorded well short of its plan: its status reads ``partial``, but not where every planned
  rep was done at its length, and never on ``modified``. **What it cannot see:** a session split over two recordings
  or cut by the watch, which reads short too; a session inside the 80 to 120 % that reads done (reps may be missing in
  it); and a run, ride or swim typed in or ticked, whose minutes were never recorded.
- ``no_trace``: a key session whose day is over with no recording or log of it. Unknown, never "missed" (E-S26,
  E-S327). For an athlete with a watch it waits until the watch has reported from after that day and a sync has
  finished since; and it is raised only where the athlete usually records that sport: :data:`TRACED_OF_LAST`. A
  session done a day late is still to come then, and a bike computer that has not uploaded says nothing.
- ``gap``: :data:`GAP_DAYS` planned days in a row with nothing recorded, under the same two conditions. One event
  until training is recorded again, however long it lasts.
- ``test``, ``race``: a planned test or a goal's race that has been done. The line names the threshold traen holds
  now, not what the test read.
- ``due``: the day a coach set itself: an episode's next check, a hypothesis's check. An ongoing goal's review day, a
  rule's and a dated ask wait for the weekly review.
- ``late``: a recording or a log that arrived for a session an earlier look was told had none.

``no_trace`` and ``gap`` leave out a day a recorded illness or injury explains (``items_read.explained_days``), a day
the athlete said holds no training at all (``items_read.days_without_time``) and a session of a sport that was closed to
them (``items_read.closed_sports``): the coach knows why nothing is there. None of them counts for what is usual. A
weekday whose usual time is 0 explains nothing: a session planned on it was meant to be done.

**What is no event**, on purpose: a night or a run of nights of HRV, resting heart rate or sleep (E-S339, E-S80); load,
form and their ratios (E-S35); a rating of effort alone, which moves by about a point on its own (E-S336); an easy
session missed or cut. These are read as trends, in the weekly review, in a look made for another reason, or on a day
the coach set. The rules see shortfalls, never too much: a run far longer than any before it (E-S07), or a hard
session nobody planned, or a key one done late, close to the next hard one (E-S22), is no event either, and the coach
is told so.

The kinds a session gives (:data:`RECORD_KINDS`) are raised only while something is still planned before the next
review: what their haste is about is that a session can only be moved for some days.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable, Collection, Iterable, Sequence
from typing import NamedTuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.analytics.adherence import DURATION_TOLERANCE_PCT
from traen.analytics.sync_health import last_sync, watch_reading
from traen.db.coach_models import PlanSession
from traen.db.interactions_models import Answer, AthleteInput, Question, SessionComment
from traen.db.models import ActivityResult, AnchorId, AnchorSport, RawActivity, WellnessObservation
from traen.db.session_report_models import SessionReport
from traen.garmin.store import key_status
from traen.interactions.levels import reaches, stays_at
from traen.plan.completion import Completion, completions_between
from traen.plan.dates import iso_week_of, weekday_name
from traen.plan.items_read import (
    assessment_holders,
    closed_sports,
    days_without_time,
    due_items,
    explained_days,
    open_goals,
)
from traen.plan.session_read import dated_rows, general_info
from traen.schemas.execution import SessionExecutionReport
from traen.schemas.interval_adherence import BoutOutcome
from traen.schemas.plan_vocabulary import is_key_session
from traen.timezone import athlete_day, athlete_local, athlete_zone, naive_utc

#: The events that are the athlete's own word: no daily or weekly limit holds them back.
WORD_KINDS = ("level", "answer", "comment", "report")
#: A wake-up that is due (``traen.coach.wake_ups``): one the coach told the athlete of, and one for itself alone.
WAKE_KINDS = ("promise", "wake_up")
#: What a planned session gives: raised only while something is still planned.
RECORD_KINDS = ("no_trace", "gap", "short", "late")
#: Every kind, in the order a look lists them: the athlete's word first. The read-only role reads a stored event's
#: kind (``coach_looks``), so no kind names an illness or an injury: ``due`` is an episode's or a hypothesis's day.
EVENT_KINDS = (*WORD_KINDS, *WAKE_KINDS, "due", *RECORD_KINDS, "test", "race")

#: How far back an event is still raised: the athlete's words and a day a coach set; and what is about one session,
#: which can only be moved for some days.
WORD_DAYS = 7
SESSION_DAYS = 4
#: Planned days in a row with nothing recorded that make a gap.
GAP_DAYS = 3
#: A session with no trace says something only where one is usual: of the last four planned sessions of its sport, at
#: least three were recorded or logged. Fewer than four planned: not known, so not raised.
TRACED_OF_LAST = (3, 4)
#: How far back those four are looked for.
USUAL_WITHIN_DAYS = 56

#: The threshold a test of each sport is about.
_ANCHORS = {
    "bike": (AnchorSport.CYCLING, AnchorId.FTP),
    "run": (AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE),
    "swim": (AnchorSport.SWIMMING, AnchorId.CSS),
}


class Event(NamedTuple):
    """One thing that happened. ``ref`` names it by an id, ``day`` is its day on the athlete's calendar, ``at`` the
    moment traen could first tell (naive UTC), and ``line`` what the coach is told (product text; a wake-up's quotes its
    note). ``by`` is how a wake-up ends once a look has been sent it, None on any other event."""

    kind: str
    ref: str
    day: dt.date
    at: dt.datetime
    line: str
    by: str | None = None

    def stored(self) -> dict[str, str]:
        """What a look keeps of it: no line, no text."""
        return {"kind": self.kind, "ref": self.ref, "day": self.day.isoformat()}


class Told(NamedTuple):
    """An event an earlier look was sent, and when that look began (naive UTC)."""

    kind: str
    ref: str
    at: dt.datetime


#: Whether nobody has dealt with an event yet: its kind, its ref, its day and the moment it could first be told.
StillOpen = Callable[[str, str, dt.date, dt.datetime], bool]


class _Planned(NamedTuple):
    id: str
    day: dt.date
    sport: str
    key: bool
    test: bool


def _weekday(day: dt.date) -> str:
    return f"{weekday_name(day)} {day.isoformat()}"


def _midnight(day: dt.date) -> dt.datetime:
    """The moment ``day`` begins on the athlete's clock, in naive UTC."""
    return naive_utc(dt.datetime.combine(day, dt.time.min, tzinfo=athlete_zone()))


# ── the athlete's words ───────────────────────────────────────────────────────────────────────────────────────
def _word_events(s: Session, *, since: dt.datetime, still_open: StillOpen) -> list[Event]:
    """What the athlete wrote in the app since ``since``, one event for each thing written about, at its latest
    write. Only what they make in the app is there (``traen.interactions.input_log``): what they told either coach,
    that conversation holds."""
    latest: dict[tuple[str, str], dt.datetime] = {}
    for kind, ref, at in s.execute(select(AthleteInput.kind, AthleteInput.ref, func.max(AthleteInput.at)).where(
            AthleteInput.at > since, AthleteInput.kind.in_(("comment", "answer", "report")))
            .group_by(AthleteInput.kind, AthleteInput.ref)):
        latest[kind, ref] = at
    readers = {"comment": _comment, "answer": _answer, "report": _report}
    found = [event for (kind, ref), at in latest.items() if (event := readers[kind](s, ref, at)) is not None]
    return [event for event in found if event.at > since and still_open(event.kind, event.ref, event.day, event.at)]


def _comment(s: Session, ref: str, at: dt.datetime) -> Event | None:
    session_id = s.execute(select(SessionComment.session_id).where(SessionComment.id == int(ref))).scalar_one_or_none()
    if session_id is None:
        return None
    return Event("comment", ref, athlete_day(at), at,
                 f"I commented on session {session_id}, {_clock(at)} (list_interactions has it).")


def _answer(s: Session, ref: str, at: dt.datetime) -> Event | None:
    question_id, _, day = ref.rpartition(":")
    row = s.execute(select(Question.kind, Question.look_when, Answer.value).join(
        Answer, Answer.question_id == Question.id).where(
        Question.id == question_id, Answer.answer_date == day)).one_or_none()
    if row is None:
        return None
    before = s.execute(select(Answer.value).where(Answer.question_id == question_id, Answer.answer_date < day)
                       .order_by(Answer.answer_date.desc()).limit(1)).scalar_one_or_none()
    if row.kind == "text":
        kind, said = "answer", f"I answered check-in {question_id} in words"
    elif reaches(row.look_when, row.value) and not stays_at(row.look_when, before, row.value):
        kind, said = "level", (f"My answer to check-in {question_id} reached the level set for it "
                               f"(look_when {row.look_when})")
    else:
        return None
    return Event(kind, ref, dt.date.fromisoformat(day), at, f"{said}, for {day}, {_clock(at)} (list_interactions).")


def _report(s: Session, ref: str, at: dt.datetime) -> Event | None:
    row = s.execute(select(SessionReport.notes, SessionReport.gi_note, SessionReport.fuelling_note,
                           SessionReport.words_at, ActivityResult.planned_session_id,
                           RawActivity.provider_activity_id)
                    .join(RawActivity, RawActivity.id == SessionReport.raw_activity_id)
                    .join(ActivityResult, ActivityResult.raw_activity_id == RawActivity.id)
                    .where(SessionReport.id == uuid.UUID(ref))).first()
    if row is None or row.words_at is None or not any((row.notes, row.gi_note, row.fuelling_note)):
        return None
    at = row.words_at  # not the input's own moment: a rating changed later is no words
    of = f"session {row.planned_session_id}" if row.planned_session_id else f"activity {row.provider_activity_id}"
    return Event("report", ref, athlete_day(at), at,
                 f"I wrote about {of} in its report, {_clock(at)} (list_interactions has it).")


def _clock(at: dt.datetime) -> str:
    local = athlete_local(at)
    return f"{_weekday(local.date())} at {local:%H:%M}"


# ── the plan against the record ───────────────────────────────────────────────────────────────────────────────
def _planned(s: Session, start: dt.date, end: dt.date) -> list[_Planned]:
    """The planned sessions dated ``start`` to ``end``, by day."""
    out: list[_Planned] = []
    _weeks, _rows, dated = dated_rows(s, start, end)
    for day, row in dated:
        row: PlanSession
        info = general_info(row)
        sport = row.sport or ""
        out.append(_Planned(row.id, day, sport, is_key_session(sport, info), info.get("workout_type") == "test"))
    return out


class _Trace(NamedTuple):
    """How traen learns that a day is over with nothing in it."""

    watch: bool
    #: The end of the last sync that finished; None when none has.
    synced: dt.datetime | None
    #: Each day the watch reported on, with the moment that first reached traen.
    readings: dict[dt.date, dt.datetime]

    def known_from(self, day: dt.date, now: dt.datetime) -> dt.datetime | None:
        """The moment an empty ``day`` could be told from one not synced yet; None while it cannot. With a watch:
        once it has reported on a later day and a sync has finished since. Without one: a full day after, since a log
        may come the evening after."""
        if not self.watch:
            at = _midnight(day + dt.timedelta(days=2))
            return at if at <= now else None
        later = [at for reported, at in self.readings.items() if reported > day]
        if not later or self.synced is None or self.synced < min(later):
            return None
        return max(min(later), _midnight(day + dt.timedelta(days=1)))


def _trace(s: Session, *, since: dt.date) -> _Trace:
    if key_status(s) is None:
        return _Trace(False, None, {})
    finished = last_sync(s).finished
    readings = {day: at for day, at in s.execute(
        select(WellnessObservation.date, func.min(WellnessObservation.created_at))
        .where(WellnessObservation.date >= since, watch_reading()).group_by(WellnessObservation.date))}
    return _Trace(True, finished.completed_at if finished else None, readings)


def _usually_traced(telling: Sequence[_Planned], done: Collection[str], sport: str, before: dt.date) -> bool:
    """Whether the athlete usually records ``sport``: from its planned sessions before ``before`` that tell."""
    need, of = TRACED_OF_LAST
    last = [p for p in telling if p.sport == sport and p.day < before][-of:]
    return len(last) == of and sum(p.id in done for p in last) >= need


def _record_events(
    s: Session, *, today: dt.date, now: dt.datetime, until: dt.date, told: Iterable[Told], still_open: StillOpen,
) -> list[Event]:
    """The events of the planned sessions: tests done, and what :data:`RECORD_KINDS` name while something is still
    planned from today to ``until``."""
    first = today - dt.timedelta(days=USUAL_WITHIN_DAYS)
    planned = _planned(s, first, until)
    done = completions_between(s, first, today)
    arrived = _arrivals(s, done)
    recent = [p for p in planned if today - dt.timedelta(days=SESSION_DAYS) <= p.day <= today]
    events = [_test(s, p, arrived[p.id], today) for p in recent
              if p.test and p.id in done and still_open("test", p.id, p.day, arrived[p.id])]
    if not any(p.day >= today and p.id not in done for p in planned):
        return events

    past = [p for p in planned if p.day < today]
    closed = closed_sports(s, first, today)
    explained = explained_days(s, first, today, today=today) | days_without_time(s, first, today)
    # What tells whether something was trained: a recording, or an empty session nothing explains.
    telling = [p for p in past if p.id in done or (p.day not in explained and p.sport not in closed.get(p.day, ()))]
    latest = _latest_recorded(s)
    # What was usual is read up to the last recording: the empty days after it are what is asked about.
    blank = [p for p in telling if p.id not in done
             and _usually_traced(telling, done, p.sport, min(p.day, latest + dt.timedelta(days=1)))]
    trace = _trace(s, since=today - dt.timedelta(days=WORD_DAYS + GAP_DAYS))

    since = max([latest, *(day for day in explained if day < today)])
    empty = sorted({p.day for p in blank if p.day > since})
    gap = _gap(empty, trace, today=today, now=now)
    if gap is not None and still_open(gap.kind, gap.ref, gap.day, gap.at):
        events.append(gap)
    for p in blank:
        if not p.key or p not in recent or (len(empty) >= GAP_DAYS and p.day >= empty[0]):
            continue  # a gap is one event, however long it lasts
        at = trace.known_from(p.day, now)
        if at is not None and still_open("no_trace", p.id, p.day, at):
            events.append(Event("no_trace", p.id, p.day, at,
                                f"No recording or log of key session {p.id} ({p.sport}, {_weekday(p.day)})."))
    events += _late(planned, done, arrived, told, still_open)
    events += _short(s, [p for p in recent if p.key and p.id in done], done, arrived, today, still_open)
    return events


def _arrivals(s: Session, done: dict[str, Completion]) -> dict[str, dt.datetime]:
    """When the activity that completes each session reached traen."""
    raws = {c.activity.raw_activity_id for c in done.values()}
    at = {raw: when for raw, when in s.execute(
        select(RawActivity.id, RawActivity.ingested_at).where(RawActivity.id.in_(raws)))} if raws else {}
    return {ref: at[c.activity.raw_activity_id] for ref, c in done.items() if c.activity.raw_activity_id in at}


def _latest_recorded(s: Session) -> dt.date:
    """The day of the last activity traen holds, planned or not."""
    latest = s.execute(select(func.max(ActivityResult.started_at))).scalar()
    return athlete_day(latest) if latest is not None else dt.date(2000, 1, 1)


def _gap(empty: Sequence[dt.date], trace: _Trace, *, today: dt.date, now: dt.datetime) -> Event | None:
    """The planned days with nothing recorded that run up to today (``empty``), once there are :data:`GAP_DAYS` of
    them. Any activity ends it, planned or not, and so does a day an episode or the athlete's own week
    explains. Its ref and day are its first
    day, so it stays one event as it grows; it is no longer raised once its last counted day is a week old."""
    if len(empty) < GAP_DAYS or empty[GAP_DAYS - 1] < today - dt.timedelta(days=WORD_DAYS):
        return None
    at = trace.known_from(empty[GAP_DAYS - 1], now)
    if at is None:
        return None
    return Event("gap", empty[0].isoformat(), empty[0], at,
                 f"Nothing recorded or logged since {_weekday(empty[0])}: {len(empty)} planned days in a row.")


def _late(planned: Sequence[_Planned], done: Collection[str], arrived: dict[str, dt.datetime], told: Iterable[Told],
          still_open: StillOpen) -> list[Event]:
    """Sessions an earlier look was told had no trace, which have one now."""
    by_id = {p.id: p for p in planned}
    doubted: dict[str, dt.datetime] = {}
    for one in told:
        if one.kind == "no_trace" and one.ref in by_id:
            doubted[one.ref] = one.at
        elif one.kind == "gap":
            first, last = dt.date.fromisoformat(one.ref), athlete_day(one.at)
            doubted |= {p.id: one.at for p in planned if first <= p.day < last}
    return [
        Event("late", ref, by_id[ref].day, arrived[ref],
              f"A recording or log has arrived for session {ref} ({by_id[ref].sport}, {_weekday(by_id[ref].day)}), "
              "which an earlier look was told had none.")
        for ref, looked in doubted.items()
        if ref in done and ref in arrived and arrived[ref] > looked
        and still_open("late", ref, by_id[ref].day, arrived[ref])
    ]


def _work_whole(report: SessionExecutionReport) -> bool:
    """Whether every planned rep was done at its length, so that the shortfall is in the easy minutes around them: read
    from the live comparison, rep by rep, since a rep cut to half its length still pairs with its plan."""
    if not report.adherence_applicable:
        return False
    reps = [c for c in (report.comparison or {}).get("bout_comparisons") or ()
            if c["planned"] is not None and c["outcome"] != BoutOutcome.NOT_REACHED]
    return bool(reps) and all(
        c["actual"] is not None
        and min(c["duration_delta_pct"] or 0, c["distance_delta_pct"] or 0) >= -DURATION_TOLERANCE_PCT for c in reps)


def _short(s: Session, sessions: Sequence[_Planned], done: dict[str, Completion], arrived: dict[str, dt.datetime],
           today: dt.date, still_open: StillOpen) -> list[Event]:
    """The key sessions recorded well short, but those with an assessment: a coach has judged them."""
    from traen.analytics.execution import build_activity_execution_report

    waiting = [p for p in sessions if p.id in arrived and still_open("short", p.id, p.day, arrived[p.id])]
    judged = assessment_holders(s, [p.id for p in waiting])
    events = []
    for p in waiting:
        if p.id in judged:
            continue
        report = build_activity_execution_report(s, done[p.id].activity, as_of=today, summary_only=True)
        if report is None or report.session_id != p.id or report.status != "partial":
            continue
        if _work_whole(report):
            continue
        events.append(Event("short", p.id, p.day, arrived[p.id],
                            f"Key session {p.id} ({p.sport}, {_weekday(p.day)}) was recorded well short of its plan. "
                            f"Judge it by its key part (week_review with detail, week {iso_week_of(p.day)}), not by "
                            "its status."))
    return events


def _test(s: Session, p: _Planned, at: dt.datetime, today: dt.date) -> Event:
    line = f"Test session {p.id} ({p.sport}, {_weekday(p.day)}) is done."
    if p.sport in _ANCHORS:
        line += f" {_threshold_now(s, p.sport, today)}"
    return Event("test", p.id, p.day, at, line)


def _threshold_now(s: Session, sport: str, today: dt.date) -> str:
    """The threshold the pipeline holds for ``sport`` now: what training goes by, whatever the test read."""
    from traen.analytics.threshold_state.status import anchor_statuses
    from traen.analytics.zones_view import normalise_as_of

    anchor_sport, anchor_id = _ANCHORS[sport]
    standing = anchor_statuses(s, as_of=normalise_as_of(today), sports=(anchor_sport,),
                               anchor_ids=[anchor_id]).get(anchor_id)
    if standing is None or standing.display is None:
        return "traen holds no threshold for the sport."
    source = standing.anchor.source_date if standing.anchor else None
    return (f"The threshold traen holds now: {standing.name} {standing.display}, {standing.status.value}"
            + (f", from {source.isoformat()}" if source else "")
            + ". Go by it, not by the test's own figure; a change inside the test's error is no reason to change "
              "sessions (test_review).")


# ── a race, and a day a coach set ─────────────────────────────────────────────────────────────────────────────
def _race_events(s: Session, *, today: dt.date, still_open: StillOpen) -> list[Event]:
    """A goal's event whose day is over with something recorded on it, while the goal is still open."""
    events = []
    for goal in open_goals(s):
        if goal.ongoing or goal.on is None or goal.id is None:
            continue
        if not today - dt.timedelta(days=SESSION_DAYS) <= goal.on < today:
            continue
        begins, ends = _midnight(goal.on), _midnight(goal.on + dt.timedelta(days=1))
        came = s.execute(select(func.max(RawActivity.ingested_at)).join(
            ActivityResult, ActivityResult.raw_activity_id == RawActivity.id).where(
            ActivityResult.started_at >= begins, ActivityResult.started_at < ends)).scalar()
        if came is not None and still_open("race", goal.id, goal.on, max(came, ends)):
            events.append(Event("race", goal.id, goal.on, max(came, ends),
                                f"The event of goal {goal.id} was on {_weekday(goal.on)}, and there is a recording or "
                                "log from that day."))
    return events


def _due_events(s: Session, *, today: dt.date, still_open: StillOpen) -> list[Event]:
    """The days a coach set itself that have come. One written again since is dealt with."""
    says = {"episode": "The next check set for episode {id} was due {day}.",
            "hypothesis": "The check set for hypothesis {id} was due {day}. If it cannot be settled yet, leave it."}
    events = []
    for item in due_items(s, tuple(says), first=today - dt.timedelta(days=WORD_DAYS), last=today):
        at = _midnight(item.due_on)
        if item.updated_at < at and still_open("due", item.id, item.due_on, at):
            events.append(Event("due", item.id, item.due_on, at,
                                says[item.kind].format(id=item.id, day=_weekday(item.due_on))))
    return events


# ── the one read ──────────────────────────────────────────────────────────────────────────────────────────────
def open_events(s: Session, *, now: dt.datetime, until: dt.date, told: Iterable[Told],
                still_open: StillOpen) -> list[Event]:
    """Every event nobody has dealt with, as a look lists them (:data:`EVENT_KINDS`), in the athlete's scope.
    ``until``: the last day before the next weekly review. ``told``: what earlier looks were sent, for a recording
    that arrives after one."""
    today, at = athlete_day(now), naive_utc(now)
    events = [
        *_word_events(s, since=at - dt.timedelta(days=WORD_DAYS), still_open=still_open),
        *_record_events(s, today=today, now=at, until=until, told=list(told), still_open=still_open),
        *_race_events(s, today=today, still_open=still_open),
        *_due_events(s, today=today, still_open=still_open),
    ]
    return in_order(events)


def in_order(events: Iterable[Event]) -> list[Event]:
    """``events`` as a look lists them."""
    return sorted(events, key=lambda e: (EVENT_KINDS.index(e.kind), e.at, e.ref))
