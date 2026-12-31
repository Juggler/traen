"""The clock line: the ``role: "system"`` message traen writes after every message that starts a turn.

It is code-written and kept forever, like every message, and states facts only: the athlete's local date and
time and zone, when their previous message was and how long ago (for an athlete who has not written yet, the latest
weekly review), what others changed in traen since then, as counts, and the coach's own open wake-ups. It rides after
the newest message, so it never breaks the cached prefix, and the athlete cannot forge it (a system message is the
operator's channel). Example::

    Now: Saturday 2026-12-19, 21:36 (Europe/Copenhagen). Previous message: today 14:24, 7 h 12 min ago.
    Since then in traen: 1 activity received, 2 plan changes by others, 1 session comment.
    Your open wake-ups: wake_0a1b2c3d4e (Friday 2026-12-25 at the latest, sooner with session s_x, the athlete waits).

**What is counted** (:data:`COUNTS`) is what the coach would plan on without knowing: activities received,
activities ticked, logged or taken back in the app, plan changes, the athlete's own changes of a goal or of their week
on their Profile, check-in answers, session comments and session reports. What this coach did itself is not news to it
and is left out, by its two marks (:data:`COACH_CALLER`, :data:`COACH_CHANNEL`).

**What the line may claim.** With nothing counted it names what was counted (``no new activity, plan change by
others, ...``) and never says that nothing changed: sleep, wellness and settings are not counted. A count that
could not be read is named (``Not read: ...``), so a missing one never reads as none.

**The wake-ups** (``traen.coach.wake_ups``) are named every time, by id and day: a model still knows what it meant to
do long after it has stopped acting on it (TriggerBench, arXiv 2606.23459). Their notes stay in the ``wake_ups`` tool's
answer: a note may quote the athlete, and nothing of theirs speaks as the operator.

**Where the counting starts**: :data:`~traen.interactions.input_log.INPUT_SLACK` before the previous message, as
``plan_brief`` does. A row holds the moment it was written and is seen once its transaction commits, so one written
just before a message can land just after that message's line was read, and counted from the message itself it would
be in neither line. What landed in those seconds may be counted twice; missing it is the worse error.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import NamedTuple

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from traen.app.surface import channel_of
from traen.chat.tools import COACH_CALLER
from traen.coach import wake_ups
from traen.db.interactions_models import Answer, AthleteInput, SessionComment
from traen.db.models import RawActivity
from traen.db.session_report_models import SessionReport
from traen.interactions.input_log import APP, INPUT_SLACK, inputs_since
from traen.plan.changes import changes_by_others, item_changes_by
from traen.plan.dates import weekday_name
from traen.timezone import utc_stamp

logger = structlog.get_logger(__name__)

#: The ``source`` on what this coach records of the athlete's words (an answer, an activity); its plan changes
#: and its latest write of a report carry :data:`COACH_CALLER`.
COACH_CHANNEL = channel_of(COACH_CALLER)


def _aware(value: dt.datetime) -> dt.datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=dt.timezone.utc)


def gap_text(seconds: float) -> str:
    """"7 h 12 min", "3 days 4 h", "45 s": how long, in the two largest units that matter."""
    seconds = max(0, int(seconds))
    days, rest = divmod(seconds, 86_400)
    hours, rest = divmod(rest, 3_600)
    minutes, secs = divmod(rest, 60)
    if days:
        return f"{days} day{'s' if days != 1 else ''}" + (f" {hours} h" if hours else "")
    if hours:
        return f"{hours} h" + (f" {minutes} min" if minutes else "")
    if minutes:
        return f"{minutes} min"
    return f"{secs} s"


def _day_word(then: dt.date, today: dt.date) -> str:
    if then == today:
        return "today"
    if then == today - dt.timedelta(days=1):
        return "yesterday"
    return f"{weekday_name(then)} {then.isoformat()}"


def _activities_received(s: Session, since: dt.datetime) -> int:
    """Activities that came in from outside the app: a recording, or one the plugin's Claude logged. Each is
    counted once. A self-report its recording replaced is not one more, and an activity the athlete ticked,
    logged or changed in the app since then is counted there (:func:`_activities_in_the_app`), and so is the
    recording that replaced it."""
    noted = select(AthleteInput.ref).where(AthleteInput.kind == "activity", AthleteInput.at > since)
    replaced = aliased(RawActivity)
    recordings = select(replaced.superseded_by).where(
        replaced.superseded_by.is_not(None), replaced.provider_activity_id.in_(noted))
    return s.execute(select(func.count()).select_from(RawActivity).where(
        RawActivity.ingested_at > since, RawActivity.superseded_by.is_(None),
        RawActivity.generated_by.not_in((APP, COACH_CHANNEL)),
        RawActivity.provider_activity_id.not_in(noted), RawActivity.provider_activity_id.not_in(recordings),
    )).scalar_one()


def _activities_in_the_app(s: Session, since: dt.datetime) -> int:
    """The app's own log of the athlete's input: it also holds an un-tick, whose activity is gone, and a later
    change to a ticked session's log, which no new activity shows."""
    return inputs_since(s, since).get("activity", 0)


def _plan_changes(s: Session, since: dt.datetime) -> int:
    return changes_by_others(s, since, than=(COACH_CALLER, APP))


def _own_changes(s: Session, since: dt.datetime) -> int:
    """The athlete's own writes in the plan store: a goal or an entry in their week, the items the app lets them
    change."""
    return item_changes_by(s, since, APP)


def _check_in_answers(s: Session, since: dt.datetime) -> int:
    return s.execute(select(func.count()).select_from(Answer).where(
        Answer.created_at > utc_stamp(since), Answer.source != COACH_CHANNEL)).scalar_one()


def _session_comments(s: Session, since: dt.datetime) -> int:
    """Every comment: the dashboard is their one writer (``store.add_comment``)."""
    return s.execute(select(func.count()).select_from(SessionComment).where(
        SessionComment.created_at > utc_stamp(since))).scalar_one()


def _session_reports(s: Session, since: dt.datetime) -> int:
    """Reports on an activity that still stands, by their latest writer (``updated_by``, which a report from
    before that column lacks: then who entered it)."""
    return s.execute(select(func.count()).select_from(SessionReport).where(
        SessionReport.raw_activity_id.is_not(None), SessionReport.updated_at > since,
        func.coalesce(SessionReport.updated_by, SessionReport.source).not_in((COACH_CALLER, COACH_CHANNEL)),
    )).scalar_one()


class Counted(NamedTuple):
    """One count of the line: its words for one and for more, its name after ``no new``, and its read."""

    one: str
    many: str
    name: str
    read: Callable[[Session, dt.datetime], int]


#: What the line counts, in the order it says it.
COUNTS = (
    Counted("activity received", "activities received", "activity", _activities_received),
    Counted("activity ticked, logged or taken back in the app", "activities ticked, logged or taken back in the app",
            "activity", _activities_in_the_app),
    Counted("plan change by others", "plan changes by others", "plan change by others", _plan_changes),
    Counted("change of a goal or their week by the athlete in the app",
            "changes of a goal or their week by the athlete in the app",
            "change of a goal or their week by the athlete", _own_changes),
    Counted("check-in answer", "check-in answers", "check-in answer", _check_in_answers),
    Counted("session comment", "session comments", "session comment", _session_comments),
    Counted("session report", "session reports", "session report", _session_reports),
)


def _since_then(s: Session, since: dt.datetime) -> str:
    """What the line says of traen after ``since`` (the module docstring, "What the line may claim"). Each read
    has its own savepoint: one that fails takes neither the others nor the message with it."""
    changed: list[str] = []
    unread: list[Counted] = []
    for counted in COUNTS:
        try:
            with s.begin_nested():
                n = counted.read(s, since)
        except Exception as exc:  # a count is a courtesy: the line goes out without it, and says so
            logger.warning("coach_clock_count_failed", error_type=type(exc).__name__)
            unread.append(counted)
            continue
        if n:
            changed.append(f"{n} {counted.one if n == 1 else counted.many}")
    # What to name when nothing changed: each name once (two counts are of activities), and none that a failed
    # read stands behind.
    failed = {counted.name for counted in unread}
    names = [name for name in dict.fromkeys(counted.name for counted in COUNTS) if name not in failed]
    said = ""
    if changed:
        said = f" Since then in traen: {', '.join(changed)}."
    elif names:
        said = f" Since then in traen: no new {_either(names)}."
    if unread:
        said += f" Not read: {', '.join(counted.many for counted in unread)}."
    return said


def _open_wake_ups(s: Session, now: dt.datetime) -> str:
    """The coach's open wake-ups, or nothing where there are none. A read that fails is said, as a count's is."""
    try:
        with s.begin_nested():
            named = [wake_ups.in_brief(one) for one in wake_ups.standing(s, now=now)]
    except Exception as exc:
        logger.warning("coach_clock_wake_ups_failed", error_type=type(exc).__name__)
        return " Not read: your wake-ups."
    return f" Your open wake-ups: {'; '.join(named)}." if named else ""


def _either(names: list[str]) -> str:
    """"a, b or c", or the one name there is."""
    return " or ".join(part for part in (", ".join(names[:-1]), names[-1]) if part)


def clock_line(s: Session, *, now: dt.datetime, zone: dt.tzinfo, zone_name: str,
               previous: dt.datetime | None) -> str:
    """The line for a message sent at ``now`` (UTC), after one sent at ``previous`` (or none)."""
    local = _aware(now).astimezone(zone)
    line = f"Now: {weekday_name(local.date())} {local.date().isoformat()}, {local:%H:%M} ({zone_name})."
    if previous is None:
        return f"{line} This is the first message here."
    before = _aware(previous).astimezone(zone)
    line += (f" Previous message: {_day_word(before.date(), local.date())} {before:%H:%M}, "
             f"{gap_text((_aware(now) - _aware(previous)).total_seconds())} ago.")
    return line + _since_then(s, previous - INPUT_SLACK) + _open_wake_ups(s, _aware(now))
