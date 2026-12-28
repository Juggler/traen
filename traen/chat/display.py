"""The thread as the Coach screen shows it: the athlete's messages and, after each, the coach's answer.

The screen's message (``web/src/lib/coach.js`` states the contract) is
``{id, seq, role: "athlete" | "review" | "check" | "coach", created_at, turn_id, state, parts}``. An athlete message
is one stored message (its id and seq); a review message is the weekly review traen sent (``traen.chat.review``) and a
check message what the check of it found (``traen.chat.check``), both with no parts: the screen names them, and their
words are traen's, not the athlete's. A coach message is one turn's answer, gathered from every reply of the turn in
order: its text blocks as ``text`` parts and its tool calls as ``tool`` parts (``name``, ``label`` and ``status``:
``running``, ``done`` or ``error``, from the call's result). Its id is ``reply-<turn id>``, its seq the seq of
the turn's last stored reply, and its state the turn's: ``streaming`` while the turn runs (no seq then, so it
sorts last), else ``complete``, ``failed`` or ``stopped``. Thinking, tool results, clock lines and traen's own
notes are not shown. A page is a run of opening messages (the athlete's and those traen sent), each with its answer
(:func:`page`).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.chat.tools import label
from traen.db.coach_chat_models import ACTIVE_TURN_STATUSES, TURN_START_KINDS, CoachMessage, CoachThread, CoachTurn

_STATE = {"done": "complete", "failed": "failed", "stopped": "stopped"}


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat().replace("+00:00", "Z")


def reply_id(turn_id: uuid.UUID | str) -> str:
    return f"reply-{turn_id}"


def opening_message(row: CoachMessage, turn_id: uuid.UUID | None) -> dict[str, Any]:
    """A message a turn starts from, its kind its role: the athlete's, with their words, or one traen sent, with
    none."""
    return {"id": str(row.id), "seq": row.seq, "role": row.kind,
            "created_at": iso(row.created_at), "turn_id": str(turn_id) if turn_id else None, "state": "complete",
            "parts": [{"type": "text", "text": row.search_text or ""}] if row.kind == "athlete" else []}


def reply_parts(rows: list[CoachMessage], *, active: bool) -> list[dict[str, Any]]:
    """A turn's parts in order, from its stored replies and the results of their calls."""
    results: dict[str, bool] = {}
    for row in rows:
        if row.kind == "results" and isinstance(row.content, list):
            for block in row.content:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    results[block.get("tool_use_id")] = bool(block.get("is_error"))
    parts: list[dict[str, Any]] = []
    for row in rows:
        if row.kind != "reply" or not isinstance(row.content, list):
            continue
        for block in row.content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and block.get("text"):
                parts.append({"type": "text", "text": block["text"]})
            elif block.get("type") == "tool_use":
                call_id = block.get("id")
                if call_id in results:
                    status = "error" if results[call_id] else "done"
                else:
                    status = "running" if active else "error"
                parts.append({"type": "tool", "id": call_id, "name": block.get("name"),
                              "label": label(block.get("name") or ""), "status": status})
    return parts


def coach_message(turn: CoachTurn, rows: list[CoachMessage]) -> dict[str, Any] | None:
    """The turn's answer, or None while it has nothing to show (the screen draws the turn's own row)."""
    active = turn.status in ACTIVE_TURN_STATUSES
    parts = reply_parts(rows, active=active)
    replies = [r for r in rows if r.kind == "reply"]
    if not parts:
        return None
    return {
        "id": reply_id(turn.id), "seq": None if active else max(r.seq for r in replies), "role": "coach",
        "created_at": iso(replies[0].created_at if replies else turn.started_at or turn.created_at),
        "turn_id": str(turn.id), "state": "streaming" if active else _STATE.get(turn.status, "complete"),
        "parts": parts,
    }


def turn_view(turn: CoachTurn | None) -> dict[str, Any] | None:
    if turn is None:
        return None
    return {"id": str(turn.id), "status": turn.status, "error": turn.error}


def _turn_rows(s: Session, turn_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[CoachMessage]]:
    found: dict[uuid.UUID, list[CoachMessage]] = {t: [] for t in turn_ids}
    if not turn_ids:
        return found
    for row in s.execute(select(CoachMessage).where(CoachMessage.turn_id.in_(turn_ids),
                                                    CoachMessage.kind.in_(("reply", "results")))
                         .order_by(CoachMessage.seq)).scalars():
        found[row.turn_id].append(row)
    return found


def page(s: Session, thread: CoachThread, *, before: int | None = None, limit: int = 40,
         after: int | None = None) -> tuple[list[dict[str, Any]], bool]:
    """Up to ``limit`` opening messages before seq ``before`` (the latest when None), each with its answer,
    oldest first, and whether older ones exist. With ``after``, only what changed past that seq: every
    opening message and every finished answer whose seq is greater (a reconnect's replay)."""
    query = select(CoachMessage).where(CoachMessage.thread_id == thread.id, CoachMessage.kind.in_(TURN_START_KINDS))
    if before is not None:
        query = query.where(CoachMessage.seq < before)
    if after is not None:
        # An answer past `after` may belong to an opening message before it: start from the opening message
        # of the oldest turn with a reply past `after`.
        first = s.execute(select(CoachTurn.athlete_seq).join(CoachMessage, CoachMessage.turn_id == CoachTurn.id)
                          .where(CoachTurn.thread_id == thread.id, CoachMessage.seq > after)
                          .order_by(CoachTurn.athlete_seq).limit(1)).scalar_one_or_none()
        floor = min(after + 1, first) if first is not None else after + 1
        query = query.where(CoachMessage.seq >= floor)
    athletes = list(reversed(list(s.execute(query.order_by(CoachMessage.seq.desc()).limit(limit)).scalars())))
    if not athletes:
        return [], False
    seqs = [r.seq for r in athletes]
    turns = {t.athlete_seq: t for t in s.execute(select(CoachTurn).where(
        CoachTurn.thread_id == thread.id, CoachTurn.athlete_seq.in_(seqs))).scalars()}
    rows = _turn_rows(s, [t.id for t in turns.values()])
    messages: list[dict[str, Any]] = []
    for athlete in athletes:
        turn = turns.get(athlete.seq)
        if after is None or athlete.seq > after:
            messages.append(opening_message(athlete, turn.id if turn else None))
        if turn is not None:
            answer = coach_message(turn, rows[turn.id])
            if answer is not None and (after is None or answer["seq"] is None or answer["seq"] > after):
                messages.append(answer)
    oldest = athletes[0].seq
    has_more = s.execute(select(CoachMessage.id).where(
        CoachMessage.thread_id == thread.id, CoachMessage.kind.in_(TURN_START_KINDS), CoachMessage.seq < oldest)
        .limit(1)
    ).first() is not None
    return messages, has_more
