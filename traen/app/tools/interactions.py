"""Interaction tools — the athlete's input channel, read and written on their behalf.

Published: ``list_interactions``, the one read of what the athlete said, and the
check-in verbs ``create_check_in``, ``update_check_in`` and ``answer_check_in``. A
check-in is a question on the athlete's dashboard, asked daily or on the days the plan holds a
given session (``traen.interactions.schedule``); the verbs schedule, move, end
and answer one through the athlete's own Claude (the conversation that calls them is the
one reading the answers). Athlete-scoped like every tool.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import Field
from sqlalchemy import select

from traen.app.surface import write_channel
from traen.app.tools.entry import athlete_scope, scoped_session, tool_entry
from traen.config import get_settings
from traen.db.coach_chat_models import CoachThread
from traen.interactions import schedule, store
from traen.interactions.levels import parse_level
from traen.notifications.dispatch import notify_check_in, notify_check_in_changed, notify_later
from traen.refusal import Refused
from traen.timezone import athlete_today

_KINDS = {"scale_0_10", "bool", "text"}


#: How far back ``list_interactions`` reads when no ``since`` is given, in the athlete's
#: days: two weeks is what a conversation picking up the plan needs, and it bounds the read.
DEFAULT_SINCE_DAYS = 14
_CheckInKind = Literal["scale_0_10", "bool", "text"]


# The one read of the athlete's own input since the dashboard routes stopped waking a
# routine: the router used to escalate a health word in a comment or an answer to the
# same day, and nothing does now, so the flags put those words in front of the reader.
# The health screen, the illness episode, message replies and health holds left with the
# agents that kept them (``b5ff3d60:wiki/overall-project/mcp-pivot/tool-review.md``, §4.7).
# Each question is named once (_each_question_once).
def list_interactions(
    since: Annotated[str | None, Field(description=(
        "First day to read (ISO date); default 14 days before the athlete's today."
    ))] = None,
) -> dict:
    """The athlete's input since a date: check-ins with window, status and unanswered days; answers for or
    given since, by question_id (plus prompt and kind if its check-in is unlisted); comments with their session;
    session reports; flags on words naming illness, pain or low energy availability. Read it before changing the
    plan; manage check-ins with create_check_in, update_check_in and answer_check_in."""
    from traen.interactions import athlete_input

    start = dt.date.fromisoformat(store.iso_date(since, "since")) if since is not None else None
    with tool_entry() as s:
        today = athlete_today()
        view = athlete_input.list_interactions(s, start or today - dt.timedelta(days=DEFAULT_SINCE_DAYS), today=today)
        return _each_question_once(view.model_dump(mode="json", exclude_none=True))


#: What an answer drops when the result lists its check-in, which carries both.
_QUESTION_FIELDS = ("prompt", "kind")


def _each_question_once(view: dict) -> dict:
    """The read with each question named once (WORKLOG D203): an answer whose check-in is listed
    in the same result's ``check_ins`` carries its ``question_id``, ``date`` and ``value`` (and
    ``given_on`` when it has one), and the question's ``prompt`` and ``kind`` stay on the check-in.
    An answer whose check-in is not listed (its window ended before ``since``, or the question is
    not visible in this scope) keeps whatever the view gave it.

    Every answer carried its question's text and kind, the ``check_ins`` beside them already held
    both, and a daily check-in answered every day repeated its question on each answer: about a
    third of a 14-day read. The view (``athlete_input.list_interactions``) still pairs each answer
    with its question for the readers inside traen."""
    listed = {check_in["id"] for check_in in view.get("check_ins", ())}
    view["answers"] = [
        {key: value for key, value in answer.items() if key not in _QUESTION_FIELDS}
        if answer["question_id"] in listed else answer
        for answer in view.get("answers", ())
    ]
    return view


#: What a check-in with a ``look_when`` says while nobody looks: a new thread's looks are off, and the coach must not
#: rely on them.
LOOKS_OFF = "looks between reviews are off: an answer at look_when waits for whoever reads it next"


def looks_off(s) -> bool:
    """Whether nobody looks between reviews: switched off for this athlete, or for everyone."""
    return not (get_settings().coach_looks and s.execute(select(CoachThread.between_reviews)).scalar_one_or_none())


def _check_in_view(s, row, *, today: dt.date, asked_today: bool) -> dict:
    """The check-in as create_check_in and update_check_in return it; ``asked_today`` is
    ``schedule.asked_today`` for it, which the caller reads once for the push too."""
    out = {"id": row.id, "prompt": row.prompt, "kind": row.kind, "active_from": row.active_from,
           "active_to": row.active_to, "status": store.check_in_status(row.active_from, row.active_to, today=today),
           "asked": schedule.describe(row)}
    if row.why:
        out["why"] = row.why
    if row.look_when:
        out["look_when"] = row.look_when
        if looks_off(s):
            out["look_when_note"] = LOOKS_OFF
    if schedule.asked_on(row) == "sessions" and out["status"] != "ended":
        upcoming = schedule.schedule(s, row, today, today=today, answered=set())
        if not asked_today and upcoming.next_asked is None:
            label = schedule.on_session_label(row)
            out["note"] = f"no {label} session is planned in its window yet; it is asked once one is"
        elif upcoming.next_asked is not None:
            out["next_asked"] = upcoming.next_asked.isoformat()
    return out


def _on_session(value: str | None):
    """``on_session`` as the store takes it: (sport, workout type or None), None for daily, or
    ``store.UNCHANGED`` when not given; a sport or type the plan cannot hold is refused."""
    if value is None:
        return store.UNCHANGED
    try:
        return schedule.parse_on_session(value)
    except ValueError as exc:
        raise Refused(str(exc)) from exc


# Replaces create_question for the athlete's own Claude: daily, or on the days the plan holds a
# session (``on_session``, checked against the plan's sports and workout types: a misspelt type
# would match no session and the check-in would be asked on no day); a one-off is a one-day
# window. With no injury link, owner, settling line, asking budget or register
# entry. Two conversations do not share memory, so the duplicate guard is what stops a
# retried call or a second conversation putting one question on the dashboard twice.
# A check-in this call created that is asked today tells the athlete's phone, after the
# commit and off the call's thread (`notify_later`). One it found already scheduled sends
# nothing, and so does one first asked on a later day: a push points at the dashboard, and
# Today shows a check-in only on its asked days (`schedule.asked_today`; nothing pushes when a
# later asked day comes). A found one whose schedule differs keeps its own, and says so.
def create_check_in(
    prompt: Annotated[str, Field(description='The question, e.g. "Left knee pain 0-10?".')],
    kind: Annotated[_CheckInKind, Field(description="0-10 score, yes/no, or free text.")],
    active_to: Annotated[str, Field(description="Last day asked (ISO date).")],
    active_from: Annotated[str | None, Field(description="First day asked (ISO date); default today.")] = None,
    why: Annotated[str | None, Field(description="Shown under the question: why it is asked.")] = None,
    on_session: Annotated[str | None, Field(description=(
        'Ask only on days the plan holds this session: "run" or "run/long" (sport/its workout_type).'
    ))] = None,
    look_when: Annotated[str | None, Field(description=(
        'Answer the app\'s coach looks at before its weekly review: ">=N", "<=N", "yes" or "no".'
    ))] = None,
) -> dict:
    """Schedule a check-in on the athlete's dashboard, asked daily, or on on_session's planned days, from active_from
    (default today) through active_to. Returns it with its id; the same question (wording and kind) already scheduled is
    returned as it is (existing: true). Answers show in list_interactions."""
    if kind not in _KINDS:
        raise Refused(f"kind must be one of {sorted(_KINDS)}")
    prompt = prompt.strip()
    if not prompt:
        raise Refused("prompt must not be empty")
    active_to = store.iso_date(active_to, "active_to")
    first = store.iso_date(active_from, "active_from") if active_from is not None else None
    why = (why or "").strip() or None
    on = _on_session(on_session)
    on = None if on is store.UNCHANGED else on
    level = parse_level(kind, look_when) if look_when is not None else None
    with athlete_scope() as athlete_id, scoped_session() as s:
        today = athlete_today()
        if active_to < today.isoformat():
            raise Refused(f"active_to {active_to} has passed (today is {today}): an ended check-in asks nothing")
        first = first or today.isoformat()
        if active_to < first:
            raise Refused(f"active_to {active_to} is before active_from {first}")
        row, created = store.create_check_in(
            s, prompt=prompt, kind=kind, active_from=first, active_to=active_to, why=why, source=write_channel(),
            today=today, on_session=on, look_when=level,
        )
        asked = schedule.asked_today(s, row, today=today)
        out = _check_in_view(s, row, today=today, asked_today=asked) | {"existing": not created}
        wanted_days = "/".join(part for part in on if part) if on else None
        if not created and ((row.active_from, row.active_to) != (first, active_to)
                            or schedule.on_session_label(row) != wanted_days or row.look_when != level):
            out["note"] = "already scheduled and unchanged: change its window, days or look_when with update_check_in"
    if created and asked:
        notify_later(athlete_id, notify_check_in, out["id"], out["prompt"])
    return out


# Replaces reschedule_question and end_question. Ending keeps an earlier end (the fix of
# 2026-10-16: moving it forward re-opened days the check-in had stopped asking, which
# then read as missed), and stamps nothing else — so a repeat changes nothing.
# A move that brings a check-in onto Today tells the athlete's phone, by create_check_in's
# rule (after the commit, off the call's thread, only what Today shows: `schedule.asked_today`):
# one already on Today whose end moves looks the same there, so it sends nothing, nor does a
# repeat, an end, or a move to a later start. `on_session` changes which days it is asked
# ("daily" for every day); only before its first day (an asked check-in's past would be rewritten:
# end it and create another), not on an ended one, and not with end.
def update_check_in(
    question_id: Annotated[str, Field(description="Check-in id (q_…) from list_interactions.")],
    active_from: Annotated[str | None, Field(description="New first day (ISO date).")] = None,
    active_to: Annotated[str | None, Field(description="New last day (ISO date).")] = None,
    end: Annotated[bool, Field(description="Stop it; pass no dates with it.")] = False,
    on_session: Annotated[str | None, Field(description='As in create_check_in; "daily" asks every day.')] = None,
    look_when: Annotated[str | None, Field(description='As in create_check_in; "none" clears it.')] = None,
) -> dict:
    """Move a check-in's window, set its days before it starts (on_session), or stop it with end=true (last day becomes
    yesterday). Answers are kept. One that ended before yesterday is not re-opened: schedule it again with
    create_check_in. Returns the check-in with its window and status."""
    first = store.iso_date(active_from, "active_from") if active_from is not None else None
    last = store.iso_date(active_to, "active_to") if active_to is not None else None
    on = _on_session(on_session)
    with athlete_scope() as athlete_id, scoped_session() as s:
        today = athlete_today()
        before = store.get_question(s, question_id)
        was_on_today = before is not None and schedule.asked_today(s, before, today=today)
        row = store.update_check_in(
            s, question_id, active_from=first, active_to=last, end=end, today=today, on_session=on,
            look_when=look_when,
        )
        on_today = schedule.asked_today(s, row, today=today)
        out = _check_in_view(s, row, today=today, asked_today=on_today)
    if not was_on_today and on_today:
        notify_later(athlete_id, notify_check_in_changed, out["id"], out["prompt"])
    return out


# The answer the athlete gives in conversation ("knee's a 3 today"). Without it a day
# they answered aloud reads as missing. No input router: the conversation recording it is
# the one reading it. It is the athlete's own statement, recorded with the calling surface
# as its source.
def answer_check_in(
    question_id: Annotated[str, Field(description="Check-in id (q_…) from list_interactions.")],
    value: Annotated[str, Field(description="0-10, yes/no, or the athlete's words, by the check-in's kind.")],
    date: Annotated[str | None, Field(description="Day it answers (ISO date); default today.")] = None,
) -> dict:
    """Record the athlete's answer to a check-in for one day (default today), e.g. "knee's a 3 today". The day must
    be in its window and not in the future; a 0-10 check-in takes a whole number, a yes/no one yes or no. Answering a
    day again replaces its answer."""
    day = store.iso_date(date, "date") if date is not None else None
    with tool_entry() as s:
        today = athlete_today()
        return store.record_check_in_answer(
            s, question_id, value, day or today.isoformat(), source=write_channel(), today=today,
        )
