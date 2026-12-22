"""What ``traen chat status``, ``cap`` and ``reprice`` read and write: one athlete's chat as counts, its cap, and
its ledger rows priced again.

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
from traen.db.cost_models import LLMCostEvent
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



_BUCKETS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")


def reprice(s: Session, *, write: bool) -> str:
    """Price the athlete's coach ledger rows again from the usage each stored (``detail``), and with ``write``
    correct the rows that differ: their token buckets, cost and rate revision. A summarization call's tokens
    sat outside the top-level counts and were priced at nothing until 12-22 (``drivers.anthropic._usage``)."""
    from traen.llm.accounting import cost_events_from_usage
    from traen.llm.drivers import stored_usage
    from traen.llm.models import Provider

    rows = s.scalars(select(LLMCostEvent).where(LLMCostEvent.consumer.like("coach:%"),
                                                LLMCostEvent.provider == "anthropic",
                                                LLMCostEvent.detail.is_not(None))).all()
    changed, before, after = 0, 0.0, 0.0
    for row in rows:
        (event,) = cost_events_from_usage(consumer=row.consumer, provider=row.provider, model=row.model,
                                          usage=stored_usage(Provider.ANTHROPIC, row.detail))
        if all(getattr(row, b) == getattr(event, b) for b in _BUCKETS) and row.cost_usd == event.cost_usd:
            continue
        changed, before, after = changed + 1, before + (row.cost_usd or 0), after + (event.cost_usd or 0)
        if write:
            for name in (*_BUCKETS, "cost_usd", "cost_source", "pricing_revision"):
                setattr(row, name, getattr(event, name))
    s.flush()
    return (f"reprice: {len(rows)} coach rows read, {changed} differ: {before:.2f} -> {after:.2f} USD"
            f"{' (written)' if write else ' (dry run)'}")
