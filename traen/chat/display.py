"""The thread as the Coach screen shows it: the athlete's messages and, after each, the coach's answer.

The screen's message (``web/src/lib/coach.js`` states the contract) is
``{id, seq, role: "athlete" | "review" | "check" | "look" | "coach", created_at, turn_id, state, parts}``. An athlete
message is one stored message (its id and seq); a review message is the weekly review traen sent
(``traen.chat.review``), a check message what the check of it found (``traen.chat.check``) and a look message a look
between two reviews (``traen.chat.looks``), all with no parts: the screen names them, and their words are traen's, not
the athlete's. A look says what it was ``about``, in the athlete's words, and whether its answer is ``quiet``: folded
away, since nothing changed, nothing is asked and nobody waited for it. A look that failed and changed nothing is not
shown at all, nor its turn (``hidden``): its events are looked at again. A coach message is one turn's answer, gathered
from every reply of the turn in order: its text blocks as ``text`` parts and its tool calls as ``tool`` parts
(``name``, ``label`` and ``status``: ``running``, ``done`` or ``error``, from the call's result; a subagent's also the
coach's ``brief`` and the ``report``, :func:`tool_part`). Its id is
``reply-<turn id>``, its seq the seq of the turn's last stored reply, and its state the turn's: ``streaming`` while the
turn runs (no seq then, so it sorts last), else ``complete``, ``failed`` or ``stopped``. Thinking, any other tool's
result, clock lines and traen's own notes are not shown. A page is a run of opening messages (the athlete's and those
traen sent), each with its answer (:func:`page`).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.chat import store
from traen.chat.tools import SUBAGENT_TOOL, RunSubagent, label
from traen.coach.events import WORD_KINDS
from traen.db.coach_chat_models import (
    ACTIVE_TURN_STATUSES,
    TURN_START_KINDS,
    CoachLook,
    CoachMessage,
    CoachThread,
    CoachTurn,
)

#: What a look was about, in the athlete's words, by event kind (``traen.coach.events``).
LOOKED_AT = {
    "level": "your check-in answer",
    "answer": "your check-in answer",
    "comment": "your comment",
    "report": "your session report",
    "promise": "a follow-up your coach had promised",
    "wake_up": "a follow-up your coach had set",
    "due": "a follow-up your coach had set",
    "no_trace": "a key session with no recording",
    "gap": "days with nothing recorded",
    "short": "a key session recorded short",
    "late": "a recording that came in late",
    "test": "your test",
    "race": "your race",
}
_STATE = {"done": "complete", "failed": "failed", "stopped": "stopped"}


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat().replace("+00:00", "Z")


def reply_id(turn_id: uuid.UUID | str) -> str:
    return f"reply-{turn_id}"


def about(row: CoachLook) -> list[str]:
    """What the athlete reads the look was about, each thing once."""
    return list(dict.fromkeys(LOOKED_AT[e["kind"]] for e in row.events))


def promised(row: CoachLook) -> bool:
    """Whether the coach had told the athlete that it would look (a wake-up they wait for)."""
    return any(e["kind"] == "promise" for e in row.events)


def quiet(row: CoachLook) -> bool | None:
    """Whether the screen folds the answer away: nothing changed, nothing asked, and the athlete neither wrote what it
    answers nor waited for it. None while the look runs."""
    if row.outcome is None:
        return None
    return row.outcome == "no_change" and not promised(row) and not any(e["kind"] in WORD_KINDS for e in row.events)


def opening_message(row: CoachMessage, turn_id: uuid.UUID | None, *, look: CoachLook | None = None) -> dict[str, Any]:
    """A message a turn starts from, its kind its role: the athlete's, with their words, or one traen sent, with
    none; a look's with what it was about."""
    shown = {"id": str(row.id), "seq": row.seq, "role": row.kind,
             "created_at": iso(row.created_at), "turn_id": str(turn_id) if turn_id else None, "state": "complete",
             "parts": [{"type": "text", "text": row.search_text or ""}] if row.kind == "athlete" else []}
    if look is not None:
        shown |= {"about": about(look), "quiet": quiet(look)}
    return shown


def tool_part(call: dict[str, Any], status: str, result: str | None = None) -> dict[str, Any]:
    """One tool call as the screen draws it. A subagent's (``traen.chat.subagent``) is named by what it looks into, and
    holds what the coach asked of it and, once it has reported, the report: the athlete can open both. While the coach
    still writes the call, and where its arguments did not validate, it is a call like any other."""
    name = call.get("name") or ""
    part = {"type": "tool", "id": call.get("id"), "name": name, "label": label(name), "status": status}
    if name == SUBAGENT_TOOL:
        try:
            asked = RunSubagent.model_validate(call.get("input"))
        except ValidationError:
            return part
        part |= {"label": f"{label(name)}: {asked.title}", "brief": asked.brief}
        if status == "done":
            part["report"] = result
    return part


def reply_parts(rows: list[CoachMessage], *, active: bool) -> list[dict[str, Any]]:
    """A turn's parts in order, from its stored replies and the results of their calls."""
    results: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row.kind == "results" and isinstance(row.content, list):
            for block in row.content:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    results[block.get("tool_use_id")] = block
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
                result = results.get(block.get("id"))
                if result is None:
                    parts.append(tool_part(block, "running" if active else "error"))
                else:
                    parts.append(tool_part(block, "error" if result.get("is_error") else "done", result["content"]))
    return parts


def hidden(look: CoachLook | None) -> bool:
    """Whether the screen leaves a look out: it failed and changed nothing."""
    return look is not None and look.outcome == "failed" and not look.changes


def coach_message(turn: CoachTurn, rows: list[CoachMessage], *, look: CoachLook | None = None) -> dict[str, Any] | None:
    """The turn's answer, or None while it has nothing to show (the screen draws the turn's own row). A look's that
    failed after a change reads as stopped: there is nothing for the athlete to retry."""
    if hidden(look):
        return None
    active = turn.status in ACTIVE_TURN_STATUSES
    parts = reply_parts(rows, active=active)
    replies = [r for r in rows if r.kind == "reply"]
    if not parts:
        return None
    return {
        "id": reply_id(turn.id), "seq": None if active else max(r.seq for r in replies), "role": "coach",
        "created_at": iso(replies[0].created_at if replies else turn.started_at or turn.created_at),
        "turn_id": str(turn.id),
        "state": "streaming" if active else "stopped" if look is not None and turn.status == "failed"
        else _STATE.get(turn.status, "complete"),
        "parts": parts,
    }


def turn_view(turn: CoachTurn | None, *, look: CoachLook | None = None) -> dict[str, Any] | None:
    """A turn's status for the screen; ``hidden`` where it was a look the screen leaves out (:func:`hidden`)."""
    if turn is None:
        return None
    return {"id": str(turn.id), "status": turn.status, "error": turn.error} | ({"hidden": True} if hidden(look) else {})


def latest_turn(s: Session, thread: CoachThread) -> dict[str, Any] | None:
    """The thread's latest turn, whatever its status, as the screen reads it."""
    turn = store.latest_turn(s, thread)
    look = s.execute(select(CoachLook).where(CoachLook.turn_id == turn.id)).scalar_one_or_none() if turn else None
    return turn_view(turn, look=look)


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
    opening message and every finished answer whose seq is greater (a reconnect's replay), and the opening row of a
    look whose turn wrote anything past it."""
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
    looked = {row.turn_id: row for row in s.execute(select(CoachLook).where(
        CoachLook.turn_id.in_([t.id for t in turns.values()]))).scalars()}
    messages: list[dict[str, Any]] = []
    for athlete in athletes:
        turn = turns.get(athlete.seq)
        look = looked.get(turn.id) if turn is not None else None
        if hidden(look):
            continue
        if after is None or athlete.seq > after or look is not None:  # a look's row changes as it ends
            messages.append(opening_message(athlete, turn.id if turn else None, look=look))
        if turn is not None:
            answer = coach_message(turn, rows[turn.id], look=look)
            if answer is not None and (after is None or answer["seq"] is None or answer["seq"] > after):
                messages.append(answer)
    oldest = athletes[0].seq
    has_more = s.execute(select(CoachMessage.id).where(
        CoachMessage.thread_id == thread.id, CoachMessage.kind.in_(TURN_START_KINDS), CoachMessage.seq < oldest)
        .limit(1)
    ).first() is not None
    return messages, has_more
