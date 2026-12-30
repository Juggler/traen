"""A look between two weekly reviews: the coach checks whether something that happened changes the days ahead.

Roadmap idea 24. ``traen.coach.events`` says what happened, by fixed rules over what traen stores; this module says
when a look is due, what the coach is told, and what came of it. Code decides the timing and no model is asked whether
to look: models judge such moments poorly and speak up too often (ProAgentBench, arXiv 2602.04482; ProACT, arXiv
2607.03730; PRISM, arXiv 2602.01532). A look is a message of kind ``look`` that traen sends in the same conversation,
and the coach's answer to it is a turn like any other, with every push held (``pushes_held``).

**When** (:func:`due_look`, asked at every sweep), on the athlete's clock between :data:`LOOK_FROM` and
:data:`LOOK_UNTIL`, for a thread whose ``between_reviews`` is on:

- **Nothing is dealt with twice.** An event is closed by an earlier look that was sent it and did not fail; by a weekly
  review that finished after it; or by a coach, this one or the athlete's own Claude, who has since read the tool that
  shows it (:data:`SHOWN_BY`; a read in a turn that failed does not count). That the review is to come closes nothing:
  if none ran, the event is due again. State closes the rest (``traen.coach.events``): an item written again, a session
  judged, a recording that arrived.
- **What comes together is looked at together.** The athlete's input is left :data:`GROUP` to settle, and a look is sent
  every open event, also those that would not have started one.
- **It never talks over anyone**: no look while a turn runs, within :data:`CHAT_QUIET` of the athlete's last message,
  within :data:`OTHER_QUIET` of a call by their own Claude, or while an answer that failed still has its Retry
  (:data:`RETRY_STAYS`).
- **The review comes first where it is near**: with the weekly review on, nothing from :data:`REVIEW_NEAR_FROM` on
  Sunday until ``review.REVIEW_UNTIL`` on Monday, nor while the night's check or compaction is still to be done.
- **Limits**: a look that holds none of the athlete's own words runs at most :data:`A_DAY` a day and :data:`IN_SEVEN` in
  seven days. What the athlete writes is never held back by them. A look that failed leaves its events open and is tried
  again after :data:`FAILED_WAIT`, at most :data:`FAILED_A_DAY` times a day.

Every number here is a convention, a limit on cost and attention and no training rule: no trial compares how often a
plan is adjusted (E-S338).

**What comes of it** (:func:`settle`, :func:`close`): the coach ends a look with the ``close_look`` tool, which answers
with what the look changed, read from what the tools answered and not from its words. The outcome is code's: ``changed``
where a session or the plan's frame was written, else ``asked`` where the coach says it asks something, else
``no_change``, the normal result. Only the first two are told to the athlete, by one push with a fixed text
(:func:`to_tell`) between :data:`TELL_FROM` and :data:`TELL_UNTIL`, unless they are there or have written since.

The tools are frozen for an epoch (``traen.chat.compaction``), so after a release the first look waits for the next
nightly compaction to bring ``close_look``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable, Sequence
from typing import Any, NamedTuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.chat import cap, check, display, review, store
from traen.coach import events
from traen.coach.events import Event, Told
from traen.db.coach_chat_models import CoachLook, CoachMessage, CoachThread, CoachTurn
from traen.db.interactions_models import AthleteInput
from traen.db.tool_call_models import ToolCall
from traen.plan.dates import sunday_of
from traen.timezone import athlete_day, athlete_local, naive_utc

#: The hours of the athlete's day a look may start in, and be told of.
LOOK_FROM, LOOK_UNTIL = 6, 22
TELL_FROM, TELL_UNTIL = 7, 22
#: With the weekly review on, Sunday's events from this hour wait for it.
REVIEW_NEAR_FROM = 12
GROUP = dt.timedelta(minutes=45)
CHAT_QUIET = dt.timedelta(minutes=60)
OTHER_QUIET = dt.timedelta(minutes=30)
RETRY_STAYS = dt.timedelta(hours=24)
A_DAY, IN_SEVEN = 1, 3
FAILED_WAIT = dt.timedelta(hours=2)
FAILED_A_DAY = 2
#: How far back a look, a review or a read can still have closed an event: longer than any event is raised for.
BACK = dt.timedelta(days=events.WORD_DAYS + 1)
#: A look nobody could be told of within this is not told of any more: it stands in the chat.
TELL_WITHIN = dt.timedelta(hours=24)

CLOSE_TOOL = "close_look"
#: What an unfinished look's message is closed with, so the conversation goes on and the night can compact it.
FAILED_NOTE = "[This look did not finish. What it was about is still open.]"

#: The tool whose answer shows an event of each kind, whoever called it.
SHOWN_BY: dict[str, frozenset[str]] = {
    **dict.fromkeys(events.WORD_KINDS, frozenset({"list_interactions"})),
    **dict.fromkeys((*events.RECORD_KINDS, "race"), frozenset({"week_review"})),
    "test": frozenset({"test_review", "thresholds"}),
    "due": frozenset({"plan_brief"}),
}
#: The coaches whose read closes an event: this one, and the athlete's own Claude.
COACHES = ("coach", "mcp")
#: The plan items whose change moves training; any other is a record of it.
FRAME_KINDS = frozenset({"goal", "phase", "week", "rule"})


# ── what the coach is told (product text) ─────────────────────────────────────────────────────────────────────
OPENING = """\
Between two weekly reviews: traen sends this message, not me, because something happened that may bear on the days \
ahead. I may not be reading along. What is new, by fixed rules:"""

TASK = """\
Read each of these in traen first, fresh, not from this conversation's memory, and then the days still planned before \
the next weekly review. Decide one thing: does any of it change what those days should be? No change is a normal \
result.

- Change only what one of these bears on, by as much as it calls for and no more. Leave the rest of the week, and \
later weeks, to the weekly review."""

UNDONE = """\
- Work that was not done is not made up: don't squeeze it in, nor add it by lengthening another session. Move a key \
session only where it still fits with recovery around the other hard days; otherwise let it go."""

UNTRACED = """\
- Nothing recorded is not proof that I skipped it. traen's reads call such a session missed, and that only means that \
nothing was matched to it. Make only a change that is right either way; otherwise ask me."""

JUDGEMENT = """\
- One session or one reading says little about my fitness: say what would show a pattern, and leave that to the \
weekly review. What I tell you about how I feel, pain or illness is not such a reading: weigh it now.
- These rules see what fell short and what I said, never too much: look at the week's load before you add anything.
- Ask me one question at most, and only when my answer would change these days and nothing in traen gives it."""

CLOSING = """\
When you are done, call close_look, in a call of its own after your last write. Then answer in a few lines: what I \
wrote to you, if I did; what changed and why, or that the days stand; and the question, if there is one."""


def message(found: Sequence[Event]) -> str:
    """The look as traen sends it: the events by number, and how to weigh them."""
    kinds = {e.kind for e in found}
    rules = [TASK]
    if kinds & {"no_trace", "gap", "short"}:
        rules.append(UNDONE)
    if kinds & {"no_trace", "gap"}:
        rules.append(UNTRACED)
    rules.append(JUDGEMENT)
    listed = "\n".join(f"{n}. {e.line}" for n, e in enumerate(found, 1))
    return "\n\n".join([OPENING, listed, "\n".join(rules), CLOSING])


# ── when a look is due ────────────────────────────────────────────────────────────────────────────────────────
class _Look(NamedTuple):
    at: dt.datetime
    outcome: str | None
    events: list[dict[str, str]]

    @property
    def of_words(self) -> bool:
        return any(e["kind"] in events.WORD_KINDS for e in self.events)


def _looks(s: Session, *, since: dt.datetime) -> list[_Look]:
    rows = s.execute(select(CoachLook.created_at, CoachLook.outcome, CoachLook.events)
                     .where(CoachLook.created_at > since).order_by(CoachLook.created_at)).all()
    return [_Look(at, outcome, listed) for at, outcome, listed in rows]


def _closes_with_the_tool(s: Session, thread: CoachThread) -> bool:
    """Whether the look's turn will have ``close_look``: the epoch lists it, or holds no message yet and so takes the
    running release's tools as the look is sent."""
    epoch = store.current_epoch(s, thread)
    return epoch is None or store.last_seq(s, thread) < epoch.first_seq or any(
        tool.get("name") == CLOSE_TOOL for tool in epoch.tools)


def _undisturbed(s: Session, thread: CoachThread, *, now: dt.datetime) -> bool:
    """Whether neither coach is in a conversation, the athlete has stopped writing, and no answer waits for Retry."""
    at = naive_utc(now)
    if store.active_turn(s, thread) is not None:
        return False
    written = store.previous_athlete_message(s, thread)
    if written is not None and at - written.created_at < CHAT_QUIET:
        return False
    latest = store.latest_turn(s, thread)
    if latest is not None and latest.status == "failed" and at - latest.created_at < RETRY_STAYS and s.execute(
            select(CoachMessage.kind).where(CoachMessage.thread_id == thread.id,
                                            CoachMessage.seq == latest.athlete_seq)).scalar() != "look":
        return False
    typed = s.execute(select(func.max(AthleteInput.at))).scalar()
    if typed is not None and at - typed < GROUP:
        return False
    called = s.execute(select(func.max(ToolCall.called_at)).where(ToolCall.caller == "mcp")).scalar()
    return called is None or at - called >= OTHER_QUIET


def _review_near(thread: CoachThread, *, now: dt.datetime) -> bool:
    if not thread.weekly_review:
        return False
    local = athlete_local(now)
    return (local.isoweekday() == 7 and local.hour >= REVIEW_NEAR_FROM) or (
        local.isoweekday() == 1 and local.hour < review.REVIEW_UNTIL)


def _closed_until(s: Session, thread: CoachThread, *, since: dt.datetime) -> dict[str, dt.datetime]:
    """For each kind, the moment up to which its events are dealt with: the latest finished weekly review, or the
    latest read of a tool that shows them by either coach, outside a turn that failed."""
    reviewed = s.execute(select(func.max(CoachTurn.created_at)).join(
        CoachMessage, CoachMessage.turn_id == CoachTurn.id).where(
        CoachTurn.thread_id == thread.id, CoachMessage.kind == "review", CoachTurn.status == "done",
        CoachTurn.created_at > since)).scalar()
    failed = s.execute(select(CoachTurn.created_at, CoachTurn.finished_at).where(
        CoachTurn.thread_id == thread.id, CoachTurn.status == "failed", CoachTurn.created_at > since)).all()
    read: dict[str, dt.datetime] = {}
    for tool, caller, at in s.execute(select(ToolCall.tool, ToolCall.caller, ToolCall.called_at).where(
            ToolCall.called_at > since, ToolCall.caller.in_(COACHES), ToolCall.outcome == "ok",
            ToolCall.tool.in_(frozenset().union(*SHOWN_BY.values())))):
        if caller == "coach" and any(began <= at and (ended is None or at <= ended) for began, ended in failed):
            continue
        read[tool] = max(at, read.get(tool, at))
    return {kind: max((at for at in (reviewed, *(read.get(tool) for tool in tools)) if at is not None),
                      default=since) for kind, tools in SHOWN_BY.items()}


def _within_limits(looks: Iterable[_Look], *, now: dt.datetime) -> bool:
    """Whether a look that holds none of the athlete's words may run now."""
    at = naive_utc(now)
    ran = [one.at for one in looks if one.outcome != "failed" and not one.of_words]
    return (sum(athlete_day(one) == athlete_day(at) for one in ran) < A_DAY
            and sum(at - one < dt.timedelta(days=7) for one in ran) < IN_SEVEN)


def due_look(s: Session, thread: CoachThread, *, now: dt.datetime) -> list[Event]:
    """The events a look is due for now, or none (in the athlete's scope)."""
    if not thread.between_reviews or not LOOK_FROM <= athlete_local(now).hour < LOOK_UNTIL or _review_near(
            thread, now=now):
        return []
    if not _closes_with_the_tool(s, thread) or not _undisturbed(s, thread, now=now) or cap.reached(s, thread, now=now):
        return []
    at = naive_utc(now)
    since = at - BACK
    looks = _looks(s, since=since)
    failed = [one.at for one in looks if one.outcome == "failed"]
    if failed and (at - failed[-1] < FAILED_WAIT
                   or sum(athlete_day(one) == athlete_day(at) for one in failed) >= FAILED_A_DAY):
        return []

    closed = _closed_until(s, thread, since=since)
    told = [Told(e["kind"], e["ref"], one.at) for one in looks if one.outcome != "failed" for e in one.events]
    sent: dict[tuple[str, str], dt.datetime] = {(one.kind, one.ref): one.at for one in told}

    def still_open(kind: str, ref: str, began: dt.datetime) -> bool:
        return began > max(closed[kind], sent.get((kind, ref), since))

    today = athlete_day(now)
    until = sunday_of(today) if thread.weekly_review else today + dt.timedelta(days=6)
    found = events.open_events(s, now=now, until=until, told=told, still_open=still_open)
    if any(e.kind in events.WORD_KINDS for e in found) or _within_limits(looks, now=now):
        return found
    return []


# ── the record ────────────────────────────────────────────────────────────────────────────────────────────────
def record(s: Session, turn: CoachTurn, found: Sequence[Event], *, now: dt.datetime) -> CoachLook:
    row = CoachLook(turn_id=turn.id, events=[e.stored() for e in found], created_at=naive_utc(now))
    s.add(row)
    s.flush()
    return row


def of_turn(s: Session, turn_id: uuid.UUID) -> CoachLook | None:
    return s.execute(select(CoachLook).where(CoachLook.turn_id == turn_id)).scalar_one_or_none()


def _written(s: Session, turn_id: uuid.UUID) -> tuple[list[str], list[str]]:
    """What a turn wrote so far, by id: what changed training (a session, the plan's frame), and what was recorded."""
    wrote = check.written(display._turn_rows(s, [turn_id])[turn_id])
    changed = [ref for ref, one in wrote.items() if ref.startswith("s_") or one.kind in FRAME_KINDS]
    return changed, [ref for ref in wrote if ref not in changed]


def close(s: Session, thread_id: uuid.UUID, *, mattered: list[int], asks_athlete: bool) -> dict[str, Any] | None:
    """What the coach says as it ends the look its running turn answers, and what that look has written; None when no
    look is running."""
    row = s.execute(select(CoachLook).join(CoachTurn, CoachTurn.id == CoachLook.turn_id).where(
        CoachTurn.thread_id == thread_id, CoachTurn.status == "running")).scalar_one_or_none()
    if row is None:
        return None
    row.asks = asks_athlete
    row.mattered = sorted({n for n in mattered if 1 <= n <= len(row.events)})
    changed, recorded = _written(s, row.turn_id)
    return {"changed": changed, "recorded": recorded,
            "note": "Say no more was changed than this names." if changed else "Nothing in the plan's days changed."}


def settle(s: Session, thread: CoachThread, turn: CoachTurn, status: str) -> CoachLook | None:
    """Record what came of the look ``turn`` answered as it ends with ``status``; None when it answered none. A failed
    one is closed with a note: its events stay open, and there is nothing for the athlete to retry."""
    row = of_turn(s, turn.id)
    if row is None:
        return None
    changed, _recorded = _written(s, turn.id)
    row.changes = len(changed)
    if status != "done":
        row.outcome = status
        if status == "failed":
            store.close_open_reply(s, thread, note=FAILED_NOTE, turn_id=turn.id, always=True)
    else:
        row.outcome = "changed" if changed else "asked" if row.asks else "no_change"
    s.flush()
    return row


# ── telling the athlete ───────────────────────────────────────────────────────────────────────────────────────
class Tell(NamedTuple):
    """A look the athlete is told of: whether the plan changed, and whether they are asked something."""

    turn_id: uuid.UUID
    changed: bool
    asks: bool


def to_tell(s: Session, thread: CoachThread, *, now: dt.datetime, watching: bool) -> Tell | None:
    """The latest finished look the athlete is still to be told of, each marked so it is told of once. None outside the
    hours for it, and where they need no push: ``watching`` the chat, or having written in it since."""
    if not TELL_FROM <= athlete_local(now).hour < TELL_UNTIL:
        return None
    at = naive_utc(now)
    rows = s.scalars(select(CoachLook).where(
        CoachLook.outcome.in_(("changed", "asked", "failed", "stopped")), CoachLook.told_at.is_(None),
        CoachLook.created_at > at - TELL_WITHIN).order_by(CoachLook.created_at)).all()
    tell = None
    written = store.previous_athlete_message(s, thread)
    for row in rows:
        row.told_at = at
        if (row.changes or row.outcome == "asked") and not watching and (
                written is None or written.created_at < row.created_at):
            tell = Tell(row.turn_id, bool(row.changes), bool(row.asks))
    return tell
