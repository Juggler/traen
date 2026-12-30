"""A look between two weekly reviews: the coach checks whether something that happened changes the days ahead.

Roadmap idea 24. ``traen.coach.events`` says what happened, by fixed rules over what traen stores; this module says
when a look is due, what the coach is told, and what came of it. Code decides the timing and no model is asked whether
to look: models judge such moments poorly and speak up too often (ProAgentBench, arXiv 2602.04482; ProACT, arXiv
2607.03730; PRISM, arXiv 2602.01532). What the coach may do is ask ahead to be woken, for a day or for one thing that
comes (``traen.coach.wake_ups``): a wake-up that is due is an event like the others. A look is a message of kind
``look`` that traen sends in the same conversation, and the coach's answer to it is a turn like any other, with every
push held (``pushes_held``).

**When** (:func:`due_look`, asked at every sweep), on the athlete's clock between :data:`LOOK_FROM` and
:data:`LOOK_UNTIL`, for a thread whose ``between_reviews`` is on:

- **Nothing is dealt with twice.** An event is closed by an earlier look that was sent it and did not fail; by a weekly
  review that finished after it; or by a coach, this one or the athlete's own Claude, who has since read the tool that
  shows it (:data:`SHOWN_BY`; a read in a turn that failed does not count). The call record keeps no argument, so a
  read of the week closes only what lies in the week it was made in, which the tool shows when no other is asked for.
  That the review is to come closes nothing: if none ran, the event is due again. State closes the rest
  (``traen.coach.events``): an item written again, a session judged, a recording that arrived; and a wake-up, whose
  row says how it ended.
- **What comes together is looked at together.** The athlete's input is left :data:`GROUP` to settle, and so is what a
  wake-up waited for: the athlete's word on a session mostly comes after its recording. A look is sent every open event,
  also those that would not have started one.
- **It never talks over anyone**: no look while a turn runs, within :data:`CHAT_QUIET` of the athlete's last message,
  within :data:`OTHER_QUIET` of a call by their own Claude, or while an answer that failed still has its Retry
  (:data:`RETRY_STAYS`).
- **The review comes first where it is near**: with the weekly review on, nothing from :data:`REVIEW_NEAR_FROM` on
  Sunday until ``review.REVIEW_UNTIL`` on Monday, nor while the night's check or compaction is still to be done. On
  Sunday only a wake-up the athlete waits for does not wait.
- **Limits** (:func:`_may_start`): what the athlete writes is never held back. A wake-up and a day the coach set
  (:data:`SET_KINDS`) start one look a day, and a second where the athlete waits for it (:data:`WOKEN_A_DAY`). What is
  only measured starts at most :data:`A_DAY` a day and :data:`IN_SEVEN` in seven days. The last two count apart, so
  that neither is lost behind the other in a busy week, and a look that holds the athlete's words counts in none. A look
  that failed leaves its events open and is tried again after :data:`FAILED_WAIT`, at most :data:`FAILED_A_DAY` times a
  day.

Every number here is a convention, a limit on cost and attention and no training rule: no trial compares how often a
plan is adjusted (E-S338).

**What comes of it** (:func:`settle`, :func:`close`): the coach ends a look with the ``close_look`` tool, which answers
with what the look changed, read from what the tools answered and not from its words. The outcome is code's: ``changed``
where a session or the plan's frame was written, else ``asked`` where the coach says it asks something, else
``no_change``, the normal result. The athlete is told of the first two, and of any look at what the coach had told them
it would look at, by one push with a fixed text (:func:`to_tell`) between :data:`TELL_FROM` and :data:`TELL_UNTIL`,
unless they are there or have written since.

The tools are frozen for an epoch (``traen.chat.compaction``), so after a release the first look waits for the next
nightly compaction to bring ``close_look``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable, Collection, Iterable, Sequence
from typing import Any, NamedTuple

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.chat import cap, check, display, review, store
from traen.coach import events, wake_ups
from traen.coach.events import Event, Told
from traen.db.coach_chat_models import CoachLook, CoachMessage, CoachThread, CoachTurn
from traen.db.interactions_models import AthleteInput
from traen.db.tool_call_models import ToolCall
from traen.plan.dates import iso_week_of, sunday_of
from traen.timezone import athlete_day, athlete_local, naive_utc

logger = structlog.get_logger(__name__)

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
#: Looks a day for what the coach set itself, and with the one the athlete waits for.
WOKEN_A_DAY, WITH_A_PROMISE = 1, 2
FAILED_WAIT = dt.timedelta(hours=2)
FAILED_A_DAY = 2
#: How far back a look, a review or a read can still have closed an event: longer than any event is raised for.
BACK = dt.timedelta(days=events.WORD_DAYS + 1)
#: A look nobody could be told of within this is not told of any more: it stands in the chat.
TELL_WITHIN = dt.timedelta(hours=24)

CLOSE_TOOL = "close_look"
#: What an unfinished look's message is closed with, so the conversation goes on and the night can compact it.
FAILED_NOTE = "[This look did not finish. What it was about is still open.]"

#: The tool that reads one ISO week, the current one unless told another.
WEEK_TOOL = "week_review"
#: The tool whose answer shows an event of each kind, whoever called it.
SHOWN_BY: dict[str, frozenset[str]] = {
    **dict.fromkeys(events.WORD_KINDS, frozenset({"list_interactions"})),
    **dict.fromkeys((*events.RECORD_KINDS, "race"), frozenset({WEEK_TOOL})),
    "test": frozenset({"test_review"}),
    "due": frozenset({"plan_brief"}),
    **dict.fromkeys(events.WAKE_KINDS, frozenset()),  # its own row says whether it is open: no read closes it
}
#: What the coach set itself: a wake-up, and the day an item is to be checked.
SET_KINDS = frozenset({*events.WAKE_KINDS, "due"})
#: The coaches whose read closes an event: this one, and the athlete's own Claude.
COACHES = ("coach", "mcp")
#: The plan items whose change moves training; any other is a record of it.
FRAME_KINDS = frozenset({"goal", "phase", "week", "rule"})


# ── what the coach is told (product text) ─────────────────────────────────────────────────────────────────────
class _Until(NamedTuple):
    """What the message says of the days ahead and of what waits, with the weekly review on or off."""

    opening: str
    days: str
    later: str
    pattern: str
    after_a_gap: str


REVIEWED = _Until(
    "Between two weekly reviews: traen", "still planned before the next weekly review", "to the weekly review",
    "leave that to the weekly review", "is for the weekly review")
UNREVIEWED = _Until("traen", "planned over the next seven days", "as they are", "wait for one", "can wait")

OPENING = """\
{opening} sends this message, not me, because {why}. I may not be reading along. What is new, by fixed rules:"""

HAPPENED = "something happened that may bear on the days ahead"
WOKEN = "you asked to be woken now"
WOKEN_AND = "you asked to be woken now, and something else happened that may bear on the days ahead"

TASK = """\
Read each of these in traen first, fresh, not from this conversation's memory, and then the days {days}. Decide one \
thing: does any of it change what those days should be? No change is a normal result.

- Change only what one of these bears on, by as much as it calls for and no more. Leave the rest of the week, and \
later weeks, {later}."""

SETTLE = """\
- Settle what your note asks with what traen holds now, which may not be what you expected when you wrote it. If it \
cannot be settled yet, set another wake-up."""

PROMISED = """\
- Where you told me that you would look, say what you found, also when nothing changes."""

UNDONE = """\
- Work that was not done is not squeezed into these days, nor added by lengthening another session. Move a key session \
only where it still fits with recovery around the other hard days; otherwise let it go."""

SHORT = """\
- A short recording is not proof that I stopped early: a session can be split over two recordings, or a watch can \
stop. Look for another recording that day first."""

UNTRACED = """\
- Nothing recorded is not proof that I skipped it, nor that I won't do it a day late. traen's reads call such a \
session missed, and that only means that nothing was matched to it. Make only a change that is right either way; \
otherwise ask me."""

GAP = """\
- After several days without training, some coaches put easy days before the next hard session (advice, not tested): \
see whether that session still stands where it is. Whether part of the lost work comes back over later weeks \
{after_a_gap}."""

READING = """\
- One ordinary session or one reading says little about my fitness: say what would show a pattern, and {pattern}. What \
I tell you about how I feel, pain or illness is not such a reading: weigh it now."""

TESTED = """\
- A test or a race says more than an ordinary session: read it with its own error."""

CARE = """\
- These rules see what fell short and what I said, never too much: look at the week's load before you add anything.
- Ask me one question at most, and only when my answer would change these days and nothing in traen gives it."""

CLOSING = """\
When you are done, call close_look, in a call of its own after your last write. Then answer in a few lines: what I \
wrote to you, if I did; what changed and why, or that the days stand; and the question, if there is one."""


def message(found: Sequence[Event], *, reviewed: bool) -> str:
    """The look as traen sends it: the events by number, and how to weigh them. ``reviewed``: whether a weekly review
    comes after it."""
    kinds = {e.kind for e in found}
    woken = kinds & set(events.WAKE_KINDS)
    why = HAPPENED if not woken else WOKEN if woken == kinds else WOKEN_AND
    if any(e.kind in events.WAKE_KINDS and wake_ups.NO_TRACE in e.line for e in found):
        kinds.add("no_trace")  # the session a wake-up waited for is one, whether or not the rules raised it
    rules = [TASK, *(text for text, about in (
        (SETTLE, set(events.WAKE_KINDS)), (PROMISED, {"promise"}), (UNDONE, {"no_trace", "gap", "short"}),
        (SHORT, {"short"}), (UNTRACED, {"no_trace", "gap"}), (GAP, {"gap"}),
    ) if kinds & about), READING, *([TESTED] if kinds & {"test", "race"} else []), CARE]
    listed = "\n".join(f"{n}. {e.line}" for n, e in enumerate(found, 1))
    until = (REVIEWED if reviewed else UNREVIEWED)._asdict()
    return "\n\n".join([OPENING.format(why=why, **until), listed, "\n".join(rules).format(**until), CLOSING])


# ── when a look is due ────────────────────────────────────────────────────────────────────────────────────────
class _Look(NamedTuple):
    at: dt.datetime
    outcome: str | None
    events: list[dict[str, str]]

    def holds(self, kinds: Collection[str]) -> bool:
        return any(e["kind"] in kinds for e in self.events)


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


def _reviews_eve(thread: CoachThread, *, now: dt.datetime) -> bool:
    local = athlete_local(now)
    return thread.weekly_review and local.isoweekday() == 7 and local.hour >= REVIEW_NEAR_FROM


def _reviews_morning(thread: CoachThread, *, now: dt.datetime) -> bool:
    local = athlete_local(now)
    return thread.weekly_review and local.isoweekday() == 1 and local.hour < review.REVIEW_UNTIL


def _closed(s: Session, thread: CoachThread, *, since: dt.datetime) -> Callable[[str, dt.date, dt.datetime], bool]:
    """Whether an event of a kind, about a day and first told at a moment, has been dealt with since: by a weekly
    review that finished, or by a coach's read of a tool that shows it (the module docstring)."""
    reviewed = s.execute(select(func.max(CoachTurn.created_at)).join(
        CoachMessage, CoachMessage.turn_id == CoachTurn.id).where(
        CoachTurn.thread_id == thread.id, CoachMessage.kind == "review", CoachTurn.status == "done",
        CoachTurn.created_at > since)).scalar()
    failed = s.execute(select(CoachTurn.created_at, CoachTurn.finished_at).where(
        CoachTurn.thread_id == thread.id, CoachTurn.status == "failed", CoachTurn.created_at > since)).all()
    read = [(tool, at) for tool, caller, at in s.execute(select(
        ToolCall.tool, ToolCall.caller, ToolCall.called_at).where(
        ToolCall.called_at > since, ToolCall.caller.in_(COACHES), ToolCall.outcome == "ok",
        ToolCall.tool.in_(frozenset().union(*SHOWN_BY.values()))))
        if not (caller == "coach" and any(began <= at and (ended is None or at <= ended) for began, ended in failed))]

    def closed(kind: str, day: dt.date, began: dt.datetime) -> bool:
        return (reviewed is not None and began <= reviewed) or any(
            began <= at and tool in SHOWN_BY[kind]
            and (tool != WEEK_TOOL or iso_week_of(athlete_day(at)) == iso_week_of(day)) for tool, at in read)

    return closed


def _may_start(found: Iterable[Event], looks: Iterable[_Look], *, now: dt.datetime, reviews_eve: bool) -> bool:
    """Whether one of the events ``found`` may start a look now (the module docstring, "Limits" and "The review")."""
    at, kinds = naive_utc(now), {e.kind for e in found}
    ran = [one for one in looks if one.outcome != "failed" and not one.holds(events.WORD_KINDS)]
    today = [one for one in ran if athlete_day(one.at) == athlete_day(at)]
    woken = sum(one.holds(SET_KINDS) for one in today)
    if "promise" in kinds and woken < WITH_A_PROMISE:
        return True
    if reviews_eve or not kinds:
        return False
    if kinds & set(events.WORD_KINDS) or (kinds & SET_KINDS and woken < WOKEN_A_DAY):
        return True
    in_seven = [one for one in ran if at - one.at < dt.timedelta(days=7) and not one.holds(SET_KINDS)]
    return bool(kinds - SET_KINDS) and len(today) - woken < A_DAY and len(in_seven) < IN_SEVEN


def _woken_by(s: Session, *, now: dt.datetime) -> list[Event]:
    """The wake-ups that are due. One that cannot be read never holds back what the athlete wrote: none is sent then,
    and they are read again at the next sweep."""
    try:
        with s.begin_nested():
            return wake_ups.due(s, now=now)
    except Exception as exc:
        logger.warning("coach_wake_ups_unread", error_type=type(exc).__name__)
        return []


def due_look(s: Session, thread: CoachThread, *, now: dt.datetime) -> list[Event]:
    """The events a look is due for now, or none (in the athlete's scope)."""
    if not thread.between_reviews or not LOOK_FROM <= athlete_local(now).hour < LOOK_UNTIL or _reviews_morning(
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

    closed = _closed(s, thread, since=since)
    told = [Told(e["kind"], e["ref"], one.at) for one in looks if one.outcome != "failed" for e in one.events]
    sent: dict[tuple[str, str], dt.datetime] = {(one.kind, one.ref): one.at for one in told}

    def still_open(kind: str, ref: str, day: dt.date, began: dt.datetime) -> bool:
        return began > max(since, sent.get((kind, ref), since)) and not closed(kind, day, began)

    today = athlete_day(now)
    until = sunday_of(today) if thread.weekly_review else today + dt.timedelta(days=6)
    found = events.in_order([
        *events.open_events(s, now=now, until=until, told=told, still_open=still_open), *_woken_by(s, now=now)])
    settled = [e for e in found if e.by != "sooner" or at - e.at >= GROUP]
    return found if _may_start(settled, looks, now=now, reviews_eve=_reviews_eve(thread, now=now)) else []


# ── the record ────────────────────────────────────────────────────────────────────────────────────────────────
def record(s: Session, turn: CoachTurn, found: Sequence[Event], *, now: dt.datetime) -> CoachLook:
    """The look that ``turn`` answers, with what it was sent: the wake-ups among it have woken the coach."""
    row = CoachLook(turn_id=turn.id, events=[e.stored() for e in found], created_at=naive_utc(now))
    s.add(row)
    wake_ups.woke(s, found, turn.id, now=now)
    s.flush()
    return row


def of_turn(s: Session, turn_id: uuid.UUID) -> CoachLook | None:
    return s.execute(select(CoachLook).where(CoachLook.turn_id == turn_id)).scalar_one_or_none()


def _written(s: Session, turn_id: uuid.UUID) -> tuple[list[str], list[str]]:
    """What a turn wrote so far, by id: what changed training (a session, the plan's frame), and what was recorded."""
    wrote = check.written(display._turn_rows(s, [turn_id])[turn_id])
    # plan_revert of one item answers with no kind: said to have changed something, never hidden as "no change".
    changed = [ref for ref, one in wrote.items()
               if ref.startswith("s_") or one.kind is None or one.kind in FRAME_KINDS]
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
            wake_ups.reopen(s, turn.id)
    else:
        row.outcome = "changed" if changed else "asked" if row.asks else "no_change"
    s.flush()
    return row


# ── telling the athlete ───────────────────────────────────────────────────────────────────────────────────────
class Tell(NamedTuple):
    """What the athlete is told of: the latest look's turn, whether the plan changed and whether something is asked.
    Neither: the coach has looked at what it had told them it would."""

    turn_id: uuid.UUID
    changed: bool
    asks: bool


def to_tell(s: Session, thread: CoachThread, *, now: dt.datetime, watching: bool) -> Tell | None:
    """The finished looks the athlete is still to be told of, as one, each marked so it is told of once. None outside
    the hours for it, and where they need no push: ``watching`` the chat, or having written in it since."""
    if not TELL_FROM <= athlete_local(now).hour < TELL_UNTIL:
        return None
    at = naive_utc(now)
    rows = [row for row in s.scalars(select(CoachLook).where(
        CoachLook.outcome.is_not(None), CoachLook.told_at.is_(None), CoachLook.created_at > at - TELL_WITHIN,
    ).order_by(CoachLook.created_at)) if row.outcome != "no_change" or display.promised(row)]
    tells = []
    written = store.previous_athlete_message(s, thread)
    for row in rows:
        row.told_at = at
        if (row.changes or row.outcome in ("asked", "no_change")) and not watching and (
                written is None or written.created_at < row.created_at):
            tells.append(row)
    if not tells:
        return None
    return Tell(tells[-1].turn_id, any(row.changes for row in tells), any(row.asks for row in tells))
