"""What ``traen chat status`` and ``traen chat cap`` read and write: one athlete's chat as counts, and its cap.

Counts and structure only, from the columns the read-only role may read (``traen.db.readonly_grants``): the
thread's cap and this month's spend, the epochs (number, kind, model, the release's digest), the messages by
kind, the turns by status and the latest reply's context size. Never a message's words.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.chat import cap, store
from traen.chat.request import context_tokens
from traen.db.coach_chat_models import CoachEpoch, CoachMessage, CoachTurn
from traen.timezone import athlete_local


def _cap_text(value: Decimal | None) -> str:
    return "none" if value is None else f"{value:.2f} USD a month"


def status_lines(s: Session, *, now: dt.datetime) -> list[str]:
    thread = store.thread_of(s)
    if thread is None:
        return ["thread: none (no message yet)"]
    lines = [f"thread: since {athlete_local(thread.created_at):%Y-%m-%d}; cap {_cap_text(thread.monthly_cap_usd)}; "
             f"spent this month {cap.month_spend(s, now=now):.2f} USD; weekly review "
             f"{'on' if thread.weekly_review else 'off'}"]
    epochs = s.execute(select(CoachEpoch.number, CoachEpoch.kind, CoachEpoch.model, CoachEpoch.effort,
                              CoachEpoch.release, CoachEpoch.first_seq, CoachEpoch.started_at)
                       .where(CoachEpoch.thread_id == thread.id).order_by(CoachEpoch.number)).all()
    lines.append(f"epochs: {len(epochs)}")
    for e in epochs[-3:]:
        started = athlete_local(e.started_at)
        lines.append(f"  epoch {e.number} ({e.kind}) from message {e.first_seq}, {started:%Y-%m-%d %H:%M}: "
                     f"{e.model} at {e.effort}, release {e.release[:12]}")
    kinds = dict(s.execute(select(CoachMessage.kind, func.count()).where(CoachMessage.thread_id == thread.id)
                           .group_by(CoachMessage.kind)).all())
    lines.append("messages: " + ", ".join(f"{k} {kinds[k]}" for k in sorted(kinds)) if kinds else "messages: none")
    statuses = dict(s.execute(select(CoachTurn.status, func.count()).where(CoachTurn.thread_id == thread.id)
                              .group_by(CoachTurn.status)).all())
    lines.append("turns: " + ", ".join(f"{k} {statuses[k]}" for k in sorted(statuses)) if statuses else "turns: none")
    errors = dict(s.execute(select(CoachTurn.error, func.count()).where(
        CoachTurn.thread_id == thread.id, CoachTurn.error.is_not(None)).group_by(CoachTurn.error)).all())
    if errors:
        lines.append("failures: " + ", ".join(f"{k} {errors[k]}" for k in sorted(errors)))
    usage = s.execute(select(CoachMessage.usage).where(CoachMessage.thread_id == thread.id,
                                                       CoachMessage.kind == "reply")
                      .order_by(CoachMessage.seq.desc()).limit(1)).scalar_one_or_none()
    if usage:
        read, total = int(usage.get("cache_read_tokens") or 0), context_tokens(usage)
        share = f", {read / total:.0%} read from the cache" if total else ""
        lines.append(f"latest reply: context {total:,} tokens{share}")
    return lines


def set_weekly_review(s: Session, on: bool) -> str:
    """Switch the athlete's weekly review on or off, making the thread when there is none yet."""
    from traen.config import get_settings

    thread = store.locked_thread(s, create=True, cap=get_settings().coach_monthly_cap_usd)
    thread.weekly_review = on
    s.flush()
    return f"weekly review: {'on' if on else 'off'}"


def set_cap(s: Session, value: float | None) -> str:
    """Set the athlete's monthly cap (None lifts it), making the thread when there is none yet."""
    thread = store.locked_thread(s, create=True, cap=value)
    thread.monthly_cap_usd = None if value is None else Decimal(str(value))
    s.flush()
    return f"cap: {_cap_text(thread.monthly_cap_usd)}"

