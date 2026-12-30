"""The weekly review: a message traen sends in the coach chat every week, in the night after Sunday.

The owner's ask (12-20, WORKLOG D301): the in-app coach runs his weekly review in the same endless conversation,
after the night's compaction, and the conversation is compacted again once the review is answered. So, in the
athlete's clock, on Monday between :data:`NIGHT_FROM` and :data:`REVIEW_UNTIL`:

1. the nightly compaction runs as every night (``traen.chat.compaction.due_nightly``), when it has anything to do;
2. then the review is due (:func:`due_review`) for a thread whose ``weekly_review`` is on: quiet for two hours, no
   turn running and no failed message of the athlete's last (their Retry stays), tonight's compaction no longer due, and
   no review sent since Monday began. traen appends :data:`PROMPT` as a ``user`` message of kind ``review`` with
   its clock line, and the turn runs like any other, every push held (``pushes_held``): the athlete reads what
   it wrote in its answer;
3. once that turn is done, the wake-ups that were due as the review began end with it (:func:`settle`), but those the
   athlete waits for: what they were about is settled, or the coach has set another;
4. then, while the athlete has not written since (:func:`due_after_review`), a fresh reader checks the review against
   what traen stores (``traen.chat.check``); what it finds goes to the coach as one more message, kind ``check``,
   answered the same way;
5. then the conversation is compacted again, within :data:`AFTER_REVIEW_WITHIN` of the review and once in a process.
   An answer to the check that failed holds it up as any failed reply does, until Retry or the athlete's next message.

:data:`PROMPT` is product text (tier 2), the owner's own wording fitted to a Monday-night run and to any athlete
(D323): it says that traen sent it and that the athlete reads the answer later, aims at the athlete's own goals, a
race or not, and goes on from what they logged where no Garmin is connected. The switch is all a review needs: a
thread with no message yet gets one too. A review message is no words of the athlete's: it is not searched (no
``search_text``) and the screen draws it as a "Weekly review" row. A review the monthly cap stops is skipped that
week.
"""

from __future__ import annotations

import datetime as dt
import uuid

import structlog
from sqlalchemy import select

from traen.chat import compaction, store
from traen.chat.compaction import NIGHT_FROM, QUIET
from traen.coach import wake_ups
from traen.db.coach_chat_models import REVIEW_KINDS, CoachMessage, CoachThread, CoachTurn
from traen.timezone import athlete_zone

logger = structlog.get_logger(__name__)

#: The review starts no later than this hour of Monday morning; a night too busy for it skips the week.
REVIEW_UNTIL = 8
#: How long after the review its check and the compaction after it may still start (a late answer, a restart).
AFTER_REVIEW_WITHIN = dt.timedelta(hours=6)

PROMPT = """\
Scheduled weekly review: traen sends this message every week in the night after Sunday, while I sleep, and I \
read your answer in the morning.

The aim: get me as far as possible towards my own goals, the open goals in traen, without getting me injured. \
Where a goal is a race, that means as fit and fast as possible for it, my A races first. Where it is something \
else, such as a skill, strength or a regular habit, the training serves that. If traen holds no open goal, go by \
what I have said I want, as the plan and my records tell it, and ask me only if nothing there does. Find the \
training that improves me most over the season; injury risk is a limit to manage, not the goal. Read traen \
fresh, not this conversation's memory.

1. Run sync_now, then the opening reads that Keeping the plan names. If sync_now says that Garmin is not \
connected, go on without it, from what I logged or ticked, my session reports, my comments and my check-in \
answers. If sync_now fails in any other way, or one of the reads fails, change nothing and tell me what failed.

2. The week that ended at midnight (in traen now "last week"):
- Did each key session I did do what it was for? Judge its key part by the facts in traen and what I said, and \
write it down as an assessment, with what follows for the next one like it. Where nothing recorded or said can \
tell, say that; it isn't a failure.
- What was the block meant to build, did I get that work done, and did I absorb it? Where I don't usually record \
or log a kind of session, a planned one with no trace may still have been done: ask me rather than count it as missed.
- Am I getting fitter, and closer to my goals? Judge the trend over several weeks from tests and comparable key \
sessions, or, for a goal that is no race, from its measures since it began and from what I tell you, with the \
verdict on its review day; read load, wellness and my reports over days, not one-off readings. Say when it's \
inconclusive.
- What worked, what didn't, and what should we learn, your coaching included?
- Settle what's due where the evidence allows, and name what this week should tell us.
If the week closes a block, judge the block against its goal too.

3. The week that starts today (in traen "this week"): given how I'm responding, does the block need more, less \
or different training? Complete the week if it's empty or partly planned. If it's planned, change it only where \
that would serve the block's goal better, such as after missed or failed key work, a multi-day trend of too \
much or too little load, or a new constraint. No change is a good outcome. Leave later weeks alone unless \
something forces a change.

4. Record the review in traen as a review item for the week that ended. Then go through your wake-ups (wake_ups): \
close those this review has settled, and set one where something this week should tell you more before the next review.

5. Respond with your verdict and this week's decision first; then the evidence, your reading and the lessons; \
what changed and why, or why the week stands; this week by day, session and minutes; numbered questions only I \
can answer, each with your recommendation, if there are any."""


def _review_night(now: dt.datetime) -> dt.datetime | None:
    """The start of this Monday on the athlete's clock (aware), when ``now`` is inside the review's hours."""
    zone = athlete_zone()
    local = now.astimezone(zone)
    if local.isoweekday() != 1 or not NIGHT_FROM <= local.hour < REVIEW_UNTIL:
        return None
    return dt.datetime.combine(local.date(), dt.time.min, tzinfo=zone)


def latest_review(s, thread: CoachThread) -> CoachMessage | None:
    """The latest review traen sent in this thread, answered or not."""
    return s.execute(select(CoachMessage).where(CoachMessage.thread_id == thread.id, CoachMessage.kind == "review")
                     .order_by(CoachMessage.seq.desc()).limit(1)).scalar_one_or_none()


def _utc(value: dt.datetime) -> dt.datetime:
    return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)


def due_review(s, thread: CoachThread, *, now: dt.datetime) -> bool:
    """Whether this week's review is due now (in the athlete's scope)."""
    monday = _review_night(now)
    if monday is None or not thread.weekly_review or store.active_turn(s, thread) is not None:
        return False
    latest_turn = store.latest_turn(s, thread)
    if latest_turn is not None and latest_turn.status == "failed" and s.execute(
            select(CoachMessage.kind).where(CoachMessage.thread_id == thread.id,
                                            CoachMessage.seq == latest_turn.athlete_seq)).scalar() == "athlete":
        return False
    last = store.last_message(s, thread)
    if last is not None and now - _utc(last.created_at) < QUIET:
        return False
    if compaction.due_nightly(s, thread, now=now):
        return False
    latest = latest_review(s, thread)
    return latest is None or _utc(latest.created_at) < monday


def settle(s, turn: CoachTurn, status: str, *, now: dt.datetime) -> None:
    """End what a review has settled as ``turn`` ends with ``status``; nothing when it answered none, or is not done.
    A wake-up that cannot be read never fails the review: they stay open, and wake the coach."""
    if status != "done" or s.execute(select(CoachMessage.id).where(
            CoachMessage.turn_id == turn.id, CoachMessage.kind == "review")).first() is None:
        return
    s.flush()
    try:
        with s.begin_nested():
            wake_ups.reviewed(s, began=turn.created_at, now=now)
    except Exception as exc:
        logger.warning("coach_review_wake_ups_failed", error_type=type(exc).__name__)


def athlete_wrote_since(s, thread: CoachThread) -> bool:
    """Whether the athlete has written since the latest review: the conversation is theirs again, and what the night
    still had to do about the review is not done."""
    review, written = latest_review(s, thread), store.previous_athlete_message(s, thread)
    return review is not None and written is not None and written.seq > review.seq


def due_after_review(s, thread: CoachThread, *, now: dt.datetime) -> uuid.UUID | None:
    """The turn the night goes on from, when what follows the review is due: the latest turn, done, that answered
    the review or its check. The review was sent less than :data:`AFTER_REVIEW_WITHIN` ago, the athlete has not
    written since, and it is still in the current epoch's context (in the athlete's scope)."""
    turn = store.latest_turn(s, thread)
    if turn is None or turn.status != "done":
        return None
    if s.execute(select(CoachMessage.kind).where(CoachMessage.thread_id == thread.id,
                                                 CoachMessage.seq == turn.athlete_seq)).scalar() not in REVIEW_KINDS:
        return None  # a look since (traen.chat.looks): the night is over
    review = latest_review(s, thread)
    if review is None or now - _utc(review.created_at) > AFTER_REVIEW_WITHIN or athlete_wrote_since(s, thread):
        return None
    epoch = store.current_epoch(s, thread)
    return turn.id if epoch is not None and epoch.first_seq <= review.seq else None
