"""The clock line: the ``role: "system"`` message traen writes after every athlete message.

It is code-written and kept forever, like every message, and states facts only: the athlete's local date and
time and zone, when their previous message was and how long ago, and what changed in traen since then, as
counts (activities received, plan changes by anyone but this coach, check-in answers). It rides after the
newest message, so it never breaks the cached prefix, and the athlete cannot forge it (a system message is the
operator's channel). Example::

    Now: Saturday 2026-12-19, 21:36 (Europe/Copenhagen). Previous message: today 14:24, 7 h 12 min ago.
    Since then in traen: 1 activity received, 2 plan changes by others, 1 check-in answer.
"""

from __future__ import annotations

import datetime as dt

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.db.coach_models import PlanRevision
from traen.db.interactions_models import Answer
from traen.db.models import RawActivity

logger = structlog.get_logger(__name__)

_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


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
    return f"{_DAYS[then.weekday()]} {then.isoformat()}"


def _changes_since(s: Session, since: dt.datetime) -> list[str]:
    """What changed in traen since ``since``, as counted phrases; a count that cannot be read is left out."""
    stamp = _aware(since).astimezone(dt.timezone.utc).isoformat()
    counts: list[tuple[int, str, str]] = []
    reads = (
        (lambda: s.execute(select(func.count()).select_from(RawActivity).where(
            RawActivity.ingested_at > since)).scalar_one(), "activity received", "activities received"),
        (lambda: s.execute(select(func.count()).select_from(PlanRevision).where(
            PlanRevision.ts > stamp, PlanRevision.author != "coach")).scalar_one(),
         "plan change by others", "plan changes by others"),
        (lambda: s.execute(select(func.count()).select_from(Answer).where(Answer.created_at > stamp)).scalar_one(),
         "check-in answer", "check-in answers"),
    )
    for read, one, many in reads:
        try:
            with s.begin_nested():
                n = int(read())
        except Exception as exc:  # a count is a courtesy: the line goes out without it
            logger.warning("coach_clock_count_failed", error_type=type(exc).__name__)
            continue
        if n:
            counts.append((n, one, many))
    return [f"{n} {one if n == 1 else many}" for n, one, many in counts]


def clock_line(s: Session, *, now: dt.datetime, zone: dt.tzinfo, zone_name: str,
               previous: dt.datetime | None) -> str:
    """The line for an athlete message sent at ``now`` (UTC), after one sent at ``previous`` (or none)."""
    local = _aware(now).astimezone(zone)
    line = f"Now: {_DAYS[local.weekday()]} {local.date().isoformat()}, {local:%H:%M} ({zone_name})."
    if previous is None:
        return f"{line} This is the athlete's first message here."
    before = _aware(previous).astimezone(zone)
    line += (f" Previous message: {_day_word(before.date(), local.date())} {before:%H:%M}, "
             f"{gap_text((_aware(now) - _aware(previous)).total_seconds())} ago.")
    changes = _changes_since(s, previous)
    if not changes:
        return f"{line} Nothing changed in traen since."
    return f"{line} Since then in traen: {', '.join(changes)}."
