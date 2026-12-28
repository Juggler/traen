"""The chat's reads and writes of its four tables, each in the session it is handed, inside the athlete's scope.

Every message is appended (:func:`append`) with the next ``seq`` of its thread; nothing here updates or deletes
one. A thread's appends are serialised by a row lock on the thread (:func:`locked_thread`), taken by every
writer before it reads the last seq, so two writers cannot take the same seq or interleave a turn.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.db.coach_chat_models import (
    ACTIVE_TURN_STATUSES,
    CoachEpoch,
    CoachMessage,
    CoachThread,
    CoachTurn,
)

#: What traen writes as the coach's side of a turn that ended without a reply, so the next athlete message
#: never follows an unanswered one (a ``role: "system"`` line must be followed by an assistant turn).
STOPPED_NOTE = "[The athlete stopped this reply here.]"
UNANSWERED_NOTE = "[No reply was given to this message: the answer failed and the athlete moved on.]"
#: A tool call that never ran: the reply was stopped, cut off, or its turn moved on.
TOOL_NOT_RUN = "This tool call did not run: the reply ended before it."


def thread_of(s: Session) -> CoachThread | None:
    """The athlete's thread, or None before their first message."""
    return s.execute(select(CoachThread)).scalar_one_or_none()


def locked_thread(s: Session, *, create: bool = False, cap: float | None = None) -> CoachThread | None:
    """The athlete's thread, row-locked for this transaction. With ``create``, made first when there is none,
    with ``cap`` as its monthly cap in USD (None: no cap)."""
    thread = s.execute(select(CoachThread).with_for_update()).scalar_one_or_none()
    if thread is None and create:
        s.add(CoachThread(monthly_cap_usd=None if cap is None else Decimal(str(cap))))
        s.flush()
        thread = s.execute(select(CoachThread).with_for_update()).scalar_one()
    return thread


def current_epoch(s: Session, thread: CoachThread) -> CoachEpoch | None:
    return s.execute(
        select(CoachEpoch).where(CoachEpoch.thread_id == thread.id).order_by(CoachEpoch.number.desc()).limit(1)
    ).scalar_one_or_none()


def last_seq(s: Session, thread: CoachThread) -> int:
    """The thread's last seq, 0 when it holds none."""
    return s.execute(select(func.coalesce(func.max(CoachMessage.seq), 0)).where(
        CoachMessage.thread_id == thread.id)).scalar_one()


def append(
    s: Session, thread: CoachThread, *, role: str, kind: str, content: list | str, turn_id: uuid.UUID | None = None,
    search_text: str | None = None, model: str | None = None, stop_reason: str | None = None,
    usage: dict | None = None,
) -> CoachMessage:
    """Append one message at the thread's next seq. The caller holds the thread's lock (:func:`locked_thread`)."""
    row = CoachMessage(
        thread_id=thread.id, seq=last_seq(s, thread) + 1, role=role, kind=kind, content=content, turn_id=turn_id,
        search_text=search_text or None, model=model, stop_reason=stop_reason, usage=usage,
    )
    s.add(row)
    s.flush()
    return row


def context(s: Session, epoch: CoachEpoch) -> list[CoachMessage]:
    """The messages a request in ``epoch`` replays after its summary, oldest first."""
    return list(s.execute(
        select(CoachMessage).where(CoachMessage.thread_id == epoch.thread_id, CoachMessage.seq >= epoch.first_seq)
        .order_by(CoachMessage.seq)
    ).scalars())


def turn(s: Session, turn_id: uuid.UUID, *, lock: bool = False) -> CoachTurn | None:
    query = select(CoachTurn).where(CoachTurn.id == turn_id)
    return s.execute(query.with_for_update() if lock else query).scalar_one_or_none()


def latest_turn(s: Session, thread: CoachThread) -> CoachTurn | None:
    return s.execute(
        select(CoachTurn).where(CoachTurn.thread_id == thread.id).order_by(CoachTurn.created_at.desc(),
                                                                          CoachTurn.athlete_seq.desc()).limit(1)
    ).scalar_one_or_none()


def active_turn(s: Session, thread: CoachThread) -> CoachTurn | None:
    return s.execute(
        select(CoachTurn).where(CoachTurn.thread_id == thread.id, CoachTurn.status.in_(ACTIVE_TURN_STATUSES))
    ).scalar_one_or_none()


def last_message(s: Session, thread: CoachThread) -> CoachMessage | None:
    return s.execute(
        select(CoachMessage).where(CoachMessage.thread_id == thread.id).order_by(CoachMessage.seq.desc()).limit(1)
    ).scalar_one_or_none()


def previous_athlete_message(s: Session, thread: CoachThread) -> CoachMessage | None:
    """The athlete's latest message: the one the clock line measures the gap from."""
    return s.execute(
        select(CoachMessage).where(CoachMessage.thread_id == thread.id, CoachMessage.kind == "athlete")
        .order_by(CoachMessage.seq.desc()).limit(1)
    ).scalar_one_or_none()


def unanswered_tool_uses(message: CoachMessage) -> list[dict[str, Any]]:
    """The ``tool_use`` blocks of an assistant message (its calls, each needing a result next)."""
    if message.role != "assistant" or not isinstance(message.content, list):
        return []
    return [b for b in message.content if isinstance(b, dict) and b.get("type") == "tool_use"]


def tool_results(calls: list[dict[str, Any]], text: str) -> list[dict[str, Any]]:
    """An error result for each call: what the history takes when a call never ran."""
    return [{"type": "tool_result", "tool_use_id": c["id"], "content": text, "is_error": True} for c in calls]


def close_open_reply(s: Session, thread: CoachThread, *, note: str, turn_id: uuid.UUID | None,
                     always: bool = False) -> None:
    """End the thread on an assistant message, so an athlete message may follow: answer a call left without a
    result, then write ``note`` when the last message is not the coach's (with ``always``, also after a reply
    of the coach's: a stopped reply's words stay, and the note says they stop there; the API reads two assistant
    messages in a row as one turn). Nothing when the thread already ends on a note."""
    last = last_message(s, thread)
    if last is None or last.kind == "note":
        return
    calls = unanswered_tool_uses(last)
    if calls:
        last = append(s, thread, role="user", kind="results", content=tool_results(calls, TOOL_NOT_RUN),
                      turn_id=turn_id)
    if last.role != "assistant" or always:
        append(s, thread, role="assistant", kind="note", content=[{"type": "text", "text": note}], turn_id=turn_id)


def text_of(content: list | str) -> str:
    """The text blocks of a message, as paragraphs."""
    if isinstance(content, str):
        return content
    return "\n\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"
                       and b.get("text"))


def says_nothing(content: list) -> bool:
    """Whether a reply holds neither a tool call nor a word: only thinking, blank text, or no block at all."""
    return not text_of(content).strip() and not any(b.get("type") == "tool_use" for b in content)


def month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
