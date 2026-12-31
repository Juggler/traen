"""What ``traen chat status``, ``cap``, ``review``, ``looks`` and ``reprice`` read and write: one athlete's chat as
counts, its cap, its two switches, and its ledger rows priced again.

Counts and structure only, from the columns the read-only role may read (``traen.db.readonly_grants``): the
thread's cap and this month's spend, the epochs (number, kind, model, the release's digest), the messages by
kind, the turns by status, the latest reply's context size, how often the evidence reviews were read, the subagents
and what they called, the latest checks of a weekly review, the looks between reviews, the coach's wake-ups and the
latest second opinions. Never a message's words.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.app import tools as app_tools
from traen.chat import cap, store
from traen.chat.check import PLAN_WRITES
from traen.chat.request import context_tokens
from traen.chat.subagent import CONSUMER as SUBAGENT_CONSUMER
from traen.chat.subagent import EVIDENCE_TOOL, SUBAGENT_CALLER
from traen.chat.tools import COACH_CALLER, SUBAGENT_TOOL
from traen.coach.events import EVENT_KINDS
from traen.db.coach_chat_models import CoachEpoch, CoachLook, CoachMessage, CoachThread, CoachTurn, CoachWakeUp
from traen.db.cost_models import LLMCostEvent
from traen.db.tool_call_models import ToolCall
from traen.opinion import store as opinions
from traen.timezone import athlete_day, athlete_local, naive_utc

#: How many checked reviews ``status`` lists.
CHECKS_SHOWN = 8
#: The days ``status`` counts the reads of the evidence reviews, and the subagents, over.
EVIDENCE_DAYS = 28
SUBAGENT_DAYS = 28
#: The days ``status`` counts the looks between reviews and the wake-ups over.
LOOK_DAYS = 28
#: The consumer a turn's requests are priced under (``traen.chat.runtime``).
TURN_CONSUMER = "coach:turn"


def _cap_text(value: Decimal | None) -> str:
    return "none" if value is None else f"{value:.2f} USD a month"


def status_lines(s: Session, *, now: dt.datetime) -> list[str]:
    thread = store.thread_of(s)
    if thread is None:
        return ["thread: none (no message yet)", *opinions.status_lines(s)]
    lines = [f"thread: since {athlete_local(thread.created_at):%Y-%m-%d}; cap {_cap_text(thread.monthly_cap_usd)}; "
             f"spent this month {cap.month_spend(s, now=now):.2f} USD; weekly review "
             f"{'on' if thread.weekly_review else 'off'}; looks between reviews "
             f"{'on' if thread.between_reviews else 'off'}"]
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
    lines += [_evidence_line(s, thread, now=now), *_subagent_lines(s, now=now)]
    return [*lines, *_check_lines(s, thread, now=now), *_look_lines(s, now=now), *_wake_up_lines(s, now=now),
            *opinions.status_lines(s)]


def _counted(n: int, one: str) -> str:
    return f"{n} {one if n == 1 else one + 's'}"


def _evidence_line(s: Session, thread: CoachThread, *, now: dt.datetime) -> str:
    """Whether the coach reads the evidence reviews when it plans: its answered reads, and of the turns that changed
    the plan, how many had read a theme before the first change. Which theme is not known: the call record keeps no
    argument. A theme read in an earlier turn can still be in the coach's context, so the share is a floor."""
    since = naive_utc(now - dt.timedelta(days=EVIDENCE_DAYS))
    calls = s.execute(select(ToolCall.tool, ToolCall.called_at).where(
        ToolCall.caller == COACH_CALLER, ToolCall.outcome == "ok", ToolCall.called_at >= since,
        ToolCall.tool.in_([EVIDENCE_TOOL, *PLAN_WRITES])).order_by(ToolCall.called_at)).all()
    turns = s.execute(select(CoachTurn.created_at, CoachTurn.finished_at).where(
        CoachTurn.thread_id == thread.id, CoachTurn.created_at >= since)).all()
    changed = informed = 0
    for began, ended in turns:
        tools = [tool for tool, at in calls if began <= at and (ended is None or at <= ended)]
        first = next((n for n, tool in enumerate(tools) if tool in PLAN_WRITES), None)
        if first is not None:
            changed += 1
            informed += EVIDENCE_TOOL in tools[:first]
    reads = sum(tool == EVIDENCE_TOOL for tool, _ in calls)
    return (f"evidence, the last {EVIDENCE_DAYS} days: {_counted(reads, 'theme')} read; "
            f"{informed} of the {_counted(changed, 'turn')} that changed the plan read one first")


def _subagent_lines(s: Session, *, now: dt.datetime) -> list[str]:
    """The subagents the coach started (``traen.chat.subagent``): how each run ended, what they cost and the longest,
    then the tools they called, most used first. What the owner judges them by: whether the coach uses them, and
    whether for the athlete's recordings or for the literature. Which question is not known: the call record keeps no
    argument."""
    since = now - dt.timedelta(days=SUBAGENT_DAYS)
    runs = s.execute(select(ToolCall.outcome, ToolCall.duration_ms).where(
        ToolCall.caller == COACH_CALLER, ToolCall.tool == SUBAGENT_TOOL, ToolCall.called_at >= naive_utc(since))).all()
    if not runs:
        return []
    spent = s.execute(select(func.coalesce(func.sum(LLMCostEvent.cost_usd), 0.0)).where(
        LLMCostEvent.consumer == SUBAGENT_CONSUMER, LLMCostEvent.occurred_at >= since.isoformat())).scalar_one()
    called = Counter(s.execute(select(ToolCall.tool).where(
        ToolCall.caller == SUBAGENT_CALLER, ToolCall.called_at >= naive_utc(since))).scalars())
    line = (f"subagents, the last {SUBAGENT_DAYS} days: {_counted(len(runs), 'run')} "
            f"({_by(Counter(run.outcome for run in runs))}), {spent:.2f} USD, the longest "
            f"{max(run.duration_ms for run in runs) / 60_000:.1f} min")
    return [line, *(["  they called: " + ", ".join(f"{tool} {n}" for tool, n in called.most_common())]
                    if called else [])]


def _check_lines(s: Session, thread: CoachThread, *, now: dt.datetime) -> list[str]:
    """The latest checked weekly reviews (``traen.chat.check``), oldest first, a line each: the review's day, how its
    check ended, what it checked and found and, where the coach was told, how the turn that answered it ended and
    the writes it made, by tool. What the owner judges the check by."""
    lines = []
    for turn in s.scalars(select(CoachTurn).where(
            CoachTurn.thread_id == thread.id, CoachTurn.check_status.is_not(None))
            .order_by(CoachTurn.athlete_seq.desc()).limit(CHECKS_SHOWN)).all():
        line = f"  {athlete_day(turn.created_at)}: {turn.check_status}"
        if turn.check_points is not None:
            line += f", {turn.check_points} checked, {_counted(turn.check_findings, 'finding')}"
        if turn.check_error:
            line += f" ({'not sent: ' if turn.check_status == 'found' else ''}{turn.check_error})"
        elif turn.check_status == "found":
            line += "; " + _answer_text(s, thread, turn, now=now)
        lines.append(line)
    return [f"review checks, the latest {CHECKS_SHOWN}:", *reversed(lines)] if lines else []


def _answer_text(s: Session, thread: CoachThread, review_turn: CoachTurn, *, now: dt.datetime) -> str:
    """The turn that answered this review's check: its status, and its answered calls of tools that write."""
    answer = s.scalars(select(CoachTurn).join(CoachMessage, CoachMessage.turn_id == CoachTurn.id).where(
        CoachMessage.thread_id == thread.id, CoachMessage.kind == "check", CoachMessage.seq > review_turn.athlete_seq)
        .order_by(CoachMessage.seq).limit(1)).one()
    writes = s.execute(select(ToolCall.tool, func.count()).where(
        ToolCall.caller == COACH_CALLER, ToolCall.outcome == "ok",
        ToolCall.tool.in_([name for name, fn in app_tools.iter_tools() if not app_tools.is_read_only(fn)]),
        ToolCall.called_at >= answer.created_at, ToolCall.called_at <= (answer.finished_at or now))
        .group_by(ToolCall.tool).order_by(ToolCall.tool)).all()
    by_tool = f" ({', '.join(f'{tool} {n}' for tool, n in writes)})" if writes else ""
    return f"answer {answer.status}, {_counted(sum(n for _, n in writes), 'write')}{by_tool}"


def _turn_cost(s: Session, began: dt.datetime, ended: dt.datetime) -> float:
    """What the chat's turns cost between two moments: one turn runs at a time, so this is that turn's."""
    first, last = (at.replace(tzinfo=dt.UTC).isoformat() for at in (began, ended))
    return s.execute(select(func.coalesce(func.sum(LLMCostEvent.cost_usd), 0.0)).where(
        LLMCostEvent.consumer == TURN_CONSUMER, LLMCostEvent.occurred_at >= first,
        LLMCostEvent.occurred_at <= last)).scalar_one()


def _look_lines(s: Session, *, now: dt.datetime) -> list[str]:
    """The looks between two weekly reviews (``traen.chat.looks``) by outcome, with what the coach spent on them, then
    each kind of event: how many a look was sent, and in how many the coach said that it mattered. What the owner
    judges the rules by: a kind that never matters should not start a look."""
    since = naive_utc(now - dt.timedelta(days=LOOK_DAYS))
    rows = s.execute(select(CoachLook.events, CoachLook.outcome, CoachLook.mattered, CoachTurn.started_at,
                            CoachTurn.finished_at).join(CoachTurn, CoachTurn.id == CoachLook.turn_id)
                     .where(CoachLook.created_at >= since)).all()
    if not rows:
        return []
    came = Counter(row.outcome or "running" for row in rows)
    spent = sum(_turn_cost(s, row.started_at, row.finished_at) for row in rows if row.started_at and row.finished_at)
    sent: Counter[str] = Counter()
    mattered: Counter[str] = Counter()
    for row in rows:
        kinds = [e["kind"] for e in row.events]
        sent.update(kinds)
        mattered.update(kinds[n - 1] for n in row.mattered or () if n <= len(kinds))
    return [f"looks between reviews, the last {LOOK_DAYS} days: {len(rows)} "
            f"({_by(came)}), {spent:.2f} USD",
            "  events sent (mattered): " + ", ".join(f"{k} {sent[k]} ({mattered[k]})" for k in EVENT_KINDS if sent[k])]


def _by(counted: Counter[str]) -> str:
    return ", ".join(f"{name} {counted[name]}" for name in sorted(counted))


def _wake_up_lines(s: Session, *, now: dt.datetime) -> list[str]:
    """The coach's wake-ups (``traen.coach.wake_ups``) by the day they were set: how many, how many the athlete was told
    of, what they wait for, how they ended and what the looks they woke it with came to. What the owner judges them by:
    whether the coach sets any, and whether one leads to anything. The note is not read: the read-only role may not."""
    since = naive_utc(now - dt.timedelta(days=LOOK_DAYS))
    rows = s.execute(select(CoachWakeUp.awaited, CoachWakeUp.sooner, CoachWakeUp.ended, CoachLook.outcome)
                     .outerjoin(CoachLook, CoachLook.turn_id == CoachWakeUp.turn_id)
                     .where(CoachWakeUp.created_at >= since)).all()
    if not rows:
        return []
    line = (f"  ended: {_by(Counter(row.ended or 'still open' for row in rows))}")
    if came := Counter(row.outcome for row in rows if row.outcome):
        line += f"; their looks: {_by(came)}"
    return [f"wake-ups, the last {LOOK_DAYS} days: {len(rows)} set, {sum(row.awaited for row in rows)} the athlete "
            f"waits for; sooner on: {_by(Counter(row.sooner or 'nothing' for row in rows))}", line]


def set_between_reviews(s: Session, on: bool) -> str:
    """Switch the looks between two weekly reviews on or off, making the thread when there is none yet."""
    from traen.config import get_settings

    thread = store.locked_thread(s, create=True, cap=get_settings().coach_monthly_cap_usd)
    thread.between_reviews = on
    s.flush()
    return f"looks between reviews: {'on' if on else 'off'}"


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
