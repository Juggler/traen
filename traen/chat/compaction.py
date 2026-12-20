"""Epochs and compaction: when the conversation is summarized, and how the summary starts the next epoch.

**An epoch** freezes the model, effort, system prompt and tool definitions every request in it sends
(:func:`release_config` makes them for the release that is running). A thread's first message starts epoch 1.

**Compaction** sends the epoch's summary and a prefix of its messages with Anthropic's on-demand ``compaction``
parameter (``traen.chat.request.compaction_request``) and adopts the one ``compaction`` block it returns: a new
epoch whose ``summary`` is the block and whose context starts after the prefix, so the messages appended since
the request (the kept turns) follow the block verbatim, their thinking still valid. Two kinds:

- **nightly** (:func:`due_nightly`): between 03:00 and 05:00 on the athlete's clock, once the thread has been
  quiet for two hours, no turn is running and the epoch has messages; it summarizes every message, so it keeps
  none and the new epoch takes the release's prompt and tools. This is where a release's changes land.
- **size**: once a request's context passes ``coach_compact_at_tokens``, in the background; it keeps the latest
  :data:`KEEP_TURNS` turns, so the new epoch keeps the old one's prompt and tools (changing them would void the
  kept turns' thinking). A turn whose context passes ``coach_ceiling_tokens`` waits for it.

The prefix ends where a turn ended (the coach's last message of it). Should the API refuse a prefix that ends on
the coach's message, the prefix is cut back to end on the request before it, and that last answer is kept.
An epoch whose context holds no message yet takes the running release outright (:func:`swap_if_empty`): no
kept turn's thinking depends on it.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any, NamedTuple

import structlog
from sqlalchemy import select

from traen.chat import prompt, store
from traen.chat.request import FULL
from traen.db.coach_chat_models import TURN_START_KINDS, CoachEpoch, CoachMessage, CoachThread
from traen.db.identity import SEED_ATHLETE_NAME, Athlete
from traen.timezone import athlete_zone, zone_label

logger = structlog.get_logger(__name__)

KEEP_TURNS = 2
NIGHT_FROM, NIGHT_TO = 3, 5
QUIET = dt.timedelta(hours=2)


class Config(NamedTuple):
    """What an epoch freezes."""

    model: str
    effort: str
    system: str
    tools: list[dict[str, Any]]
    release: str


def athlete_identity(s, athlete_id: uuid.UUID) -> tuple[str | None, str]:
    """The athlete's name (None when it is the seed's placeholder) and their zone's name, in their scope."""
    athlete = s.get(Athlete, athlete_id)
    name = athlete.name if athlete is not None and athlete.name and athlete.name != SEED_ATHLETE_NAME else None
    return name, zone_label(athlete_zone())


def release_config(*, model: str, effort: str, name: str | None, zone: str, tools: list[dict[str, Any]]) -> Config:
    system = prompt.system_prompt(athlete_name=name, zone=zone)
    return Config(model, effort, system, tools,
                  prompt.release_digest(model=model, effort=effort, system=system, tools=tools))


def new_epoch(s, thread: CoachThread, *, number: int, kind: str, config: Config, summary: dict | None,
              first_seq: int) -> CoachEpoch:
    epoch = CoachEpoch(thread_id=thread.id, number=number, kind=kind, model=config.model, effort=config.effort,
                       system_prompt=config.system, tools=config.tools, release=config.release, summary=summary,
                       first_seq=first_seq)
    s.add(epoch)
    s.flush()
    return epoch


def config_of(epoch: CoachEpoch) -> Config:
    return Config(epoch.model, epoch.effort, epoch.system_prompt, epoch.tools, epoch.release)


def swap_if_empty(s, thread: CoachThread, epoch: CoachEpoch, config: Config) -> CoachEpoch:
    """An epoch with no message yet takes the running release (a new epoch, the same summary)."""
    if epoch.release == config.release or store.last_seq(s, thread) >= epoch.first_seq:
        return epoch
    return new_epoch(s, thread, number=epoch.number + 1, kind=epoch.kind, config=config, summary=epoch.summary,
                     first_seq=epoch.first_seq)


class Snapshot(NamedTuple):
    """A compaction's input: the epoch it summarizes and the messages of it that it carries."""

    epoch_id: uuid.UUID
    rows: list[CoachMessage]


def _turn_starts(rows: list[CoachMessage]) -> list[int]:
    return [i for i, r in enumerate(rows) if r.kind in TURN_START_KINDS]


def snapshot(s, thread: CoachThread, *, kind: str) -> Snapshot | None:
    """What a compaction of ``kind`` would summarize now, or None when it has nothing to do."""
    epoch = store.current_epoch(s, thread)
    if epoch is None:
        return None
    rows = store.context(s, epoch)
    if kind == "nightly":
        if not rows or rows[-1].role != "assistant":
            return None
        return Snapshot(epoch.id, rows)
    starts = _turn_starts(rows)
    if len(starts) <= KEEP_TURNS:
        return None
    prefix = rows[: starts[-KEEP_TURNS]]
    if not prefix or prefix[-1].role != "assistant":
        return None
    return Snapshot(epoch.id, prefix)


def trimmed(rows: list[CoachMessage]) -> list[CoachMessage]:
    """The prefix cut back to end on the request before its last answer (the fallback form)."""
    end = len(rows)
    while end and rows[end - 1].role == "assistant":
        end -= 1
    return rows[:end]


def adopt(s, thread: CoachThread, snap: Snapshot, rows: list[CoachMessage], block: dict[str, Any], *, kind: str,
          release: Config | None, form: str) -> CoachEpoch | None:
    """Start the next epoch from ``block``, unless another compaction got there first. ``rows`` is the prefix the
    request carried; the context resumes after it. A nightly compaction that kept nothing takes ``release``."""
    epoch = store.current_epoch(s, thread)
    if epoch is None or epoch.id != snap.epoch_id:
        return None
    first_seq = rows[-1].seq + 1 if rows else epoch.first_seq
    kept = store.last_seq(s, thread) >= first_seq
    config = config_of(epoch)
    # Kept turns keep the prompt they were written under, unless dropped thinking is allowed (the full form).
    if kind == "nightly" and release is not None and (not kept or form == FULL):
        config = release
    return new_epoch(s, thread, number=epoch.number + 1, kind=kind, config=config, summary=block, first_seq=first_seq)


def due_nightly(s, thread: CoachThread, *, now: dt.datetime) -> bool:
    """Whether tonight's compaction is due for this thread (in the athlete's scope)."""
    zone = athlete_zone()
    local = now.astimezone(zone)
    if not NIGHT_FROM <= local.hour < NIGHT_TO:
        return False
    epoch = store.current_epoch(s, thread)
    last = store.last_message(s, thread)
    if epoch is None or last is None or last.seq < epoch.first_seq:
        return False
    if store.active_turn(s, thread) is not None:
        return False
    last_at = last.created_at.replace(tzinfo=dt.timezone.utc)
    if now - last_at < QUIET:
        return False
    tonight = dt.datetime.combine(local.date(), dt.time(NIGHT_FROM), tzinfo=zone)
    started = epoch.started_at.replace(tzinfo=dt.timezone.utc)
    return started < tonight


def compaction_block(content: list[dict[str, Any]]) -> dict[str, Any] | None:
    for block in content:
        if isinstance(block, dict) and block.get("type") == "compaction":
            return block
    return None


def summary_text(block: dict[str, Any] | None) -> str | None:
    if not block:
        return None
    text = block.get("content")
    return text if isinstance(text, str) else None


def last_context_tokens(s, thread: CoachThread) -> int:
    """The context size of the latest request, from the latest stored reply of the current epoch."""
    from traen.chat.request import context_tokens

    epoch = store.current_epoch(s, thread)
    if epoch is None:
        return 0
    usage = s.execute(select(CoachMessage.usage).where(
        CoachMessage.thread_id == thread.id, CoachMessage.kind == "reply", CoachMessage.seq >= epoch.first_seq)
        .order_by(CoachMessage.seq.desc()).limit(1)).scalar_one_or_none()
    return context_tokens(usage)
