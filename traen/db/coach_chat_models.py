"""The in-app coach chat's tables (WORKLOG D298): one thread per athlete, kept whole and verbatim.

- ``coach_threads``: one row per athlete. ``monthly_cap_usd`` is what the chat may spend in a calendar month
  (``traen.chat.cap``); NULL is no cap.
- ``coach_epochs``: a span of the thread between two compactions. It freezes what every request in it sends
  before the conversation (the system prompt, the tool definitions, the model and its effort), so the
  prompt cache's prefix stays byte-identical across the span, and holds the ``compaction`` block it starts
  from (``summary``, NULL for the first epoch) and the first message its context replays (``first_seq``).
  ``kept`` is the latest messages before it, words only, as the request sends them after the summary (NULL: none).
  A new epoch takes the release's prompt and tools only when it keeps no message (``traen.chat.compaction``).
- ``coach_messages``: every Messages API message of the thread, in order (``seq``), exactly as it was sent
  or received (``content``, the wire JSON): the athlete's words, the clock line after each, the coach's
  replies with their thinking and tool calls, the tool results, the athlete card of a day's first message
  (``traen.chat.card``), and the notes traen writes when a reply
  never came. Append-only: the app role holds no UPDATE or DELETE on it
  (``traen.db.readonly_grants.APPEND_ONLY_TABLES``), because a thinking block is bound to the exact history
  before it. ``search_text`` is the words ``search_conversation`` finds (the athlete's and the coach's, never
  a tool result), and ``search_vector`` its index.
- ``coach_turns``: one per message that starts a turn (:data:`TURN_START_KINDS`), the coach's answer to it:
  ``queued``, ``running``, then ``done``, ``failed`` (a retry runs it again) or ``stopped``. ``error`` is a code,
  never text. At most one turn of a thread is active (``uq_coach_turn_active``). The turn that answers a weekly
  review also holds the record of its check (``check_*``, ``traen.chat.check``): codes and counts, never text.
- ``coach_looks``: one per look between two weekly reviews (``traen.chat.looks``): the turn that ran it, the events it
  was sent for and what came of it. Ids, days, kinds and counts, never text, so the read-only role reads all of it.
- ``coach_wake_ups``: one per time the coach asked to be woken (``traen.coach.wake_ups``): the note it left itself, the
  latest day, what may wake it sooner, and how it ended. A row is ended once and otherwise never changed: a wake-up that
  is replaced is closed and a new one set. The app role cannot delete one (``NO_DELETE_TABLES``).

The read-only role reads these by column only (``COLUMN_FENCED_TABLES``): structure, counts and token usage,
never ``content``, ``search_text``, ``summary``, ``kept`` or a wake-up's ``note``. No page reads them
(``traen.pages.cache.UNREAD_TABLES``).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base, NullableJSONB, UTCDateTime, UUIDPrimaryKeyMixin
from traen.db.identity import AthleteScopedMixin

#: A message's API role, and what traen made it from.
MESSAGE_ROLES = ("user", "assistant", "system")
MESSAGE_KINDS = ("athlete", "clock", "reply", "results", "note", "review", "check", "look", "card")
#: What traen sends in the night after Sunday: the weekly review (``traen.chat.review``), and what the check of it
#: found (``traen.chat.check``).
REVIEW_KINDS = ("review", "check")
#: The ``user`` messages traen sends, which the athlete did not type: those of the review's night, and a look between
#: two reviews (``traen.chat.looks``).
SCHEDULED_KINDS = (*REVIEW_KINDS, "look")
#: The kinds a turn starts from: the athlete's message, or one traen sends.
TURN_START_KINDS = ("athlete", *SCHEDULED_KINDS)
#: A turn's life: queued, running, then one of the three ends.
TURN_STATUSES = ("queued", "running", "done", "failed", "stopped")
ACTIVE_TURN_STATUSES = ("queued", "running")
#: The check of a weekly review: running, then nothing to correct, something found, or not finished.
CHECK_STATUSES = ("running", "clean", "found", "failed")
#: What came of a look: the plan changed, the athlete was asked something, neither, or it did not finish.
LOOK_OUTCOMES = ("changed", "asked", "no_change", "failed", "stopped")
#: What may wake the coach before a wake-up's latest day: a planned session done, the next session of a kind, an answer
#: to a check-in.
WAKE_UP_TRIGGERS = ("session", "next", "answer")
#: How a wake-up ended. It woke the coach, because what it waited for came (``sooner``) or on its latest day; or the
#: coach closed it, or a weekly review came once it was due.
WOKE = ("sooner", "latest")
WAKE_UP_ENDS = (*WOKE, "closed", "reviewed")
#: Why an epoch began: the thread's start, the nightly compaction, the size compaction.
EPOCH_KINDS = ("start", "nightly", "size")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class CoachThread(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """The athlete's one conversation with the in-app coach."""

    __tablename__ = "coach_threads"

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    monthly_cap_usd: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    #: Whether traen sends this athlete's weekly review (``traen.chat.review``): off for a new thread, set with
    #: ``traen chat review``; when it came, it was switched on where the cap was lifted (the owner's, D300).
    weekly_review: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    #: Whether the coach looks between two reviews when something happens (``traen.chat.looks``): off for a new thread,
    #: set with ``traen chat looks``; when it came, it was switched on where the weekly review was.
    between_reviews: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))

    __table_args__ = (UniqueConstraint("athlete_id", name="uq_coach_thread_athlete"),)


class CoachEpoch(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """A span of the thread between two compactions, and the request prefix it froze."""

    __tablename__ = "coach_epochs"

    thread_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("coach_threads.id", ondelete="CASCADE"), nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    effort: Mapped[str] = mapped_column(String(10), nullable=False)
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    tools: Mapped[list] = mapped_column(JSONB, nullable=False)
    #: A digest of model, effort, system prompt and tools: equal digests send the same prefix.
    release: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[dict | None] = mapped_column(NullableJSONB)
    kept: Mapped[str | None] = mapped_column(Text)
    first_seq: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint("thread_id", "number", name="uq_coach_epoch_number"),
        CheckConstraint(_in("kind", EPOCH_KINDS), name="ck_coach_epoch_kind"),
    )


class CoachMessage(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """One Messages API message of the thread, verbatim. Never updated, never deleted."""

    __tablename__ = "coach_messages"

    thread_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("coach_threads.id", ondelete="CASCADE"), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(10), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    #: The message's ``content`` as the API took or gave it: a list of blocks, or a system message's string.
    content: Mapped[list | str] = mapped_column(JSON, nullable=False)
    turn_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("coach_turns.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    search_text: Mapped[str | None] = mapped_column(Text)
    search_vector = mapped_column(
        TSVECTOR, Computed("to_tsvector('simple'::regconfig, coalesce(search_text, ''))", persisted=True)
    )
    #: A reply's request: the model that served, why it stopped, and its token buckets (numbers only).
    model: Mapped[str | None] = mapped_column(Text)
    stop_reason: Mapped[str | None] = mapped_column(String(40))
    usage: Mapped[dict | None] = mapped_column(NullableJSONB)

    __table_args__ = (
        UniqueConstraint("thread_id", "seq", name="uq_coach_message_seq"),
        CheckConstraint(_in("role", MESSAGE_ROLES), name="ck_coach_message_role"),
        CheckConstraint(_in("kind", MESSAGE_KINDS), name="ck_coach_message_kind"),
        Index("ix_coach_message_search", "search_vector", postgresql_using="gin"),
        Index("ix_coach_message_turn", "turn_id"),
    )


class CoachTurn(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """The coach's answer to one message that starts a turn."""

    __tablename__ = "coach_turns"

    thread_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("coach_threads.id", ondelete="CASCADE"), nullable=False)
    #: The seq of the message this turn answers.
    athlete_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="queued")
    error: Mapped[str | None] = mapped_column(String(40))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    stop_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: The runner's pulse while it runs: a ``running`` turn whose pulse is stale lost its runner (a restart) and
    #: is adopted (``traen.chat.runtime``).
    heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: The check of the review this turn answered (``traen.chat.check``), all NULL on any other turn and on a review
    #: not checked. ``check_error``: the code of a check that failed, or of findings that could not be sent.
    check_status: Mapped[str | None] = mapped_column(String(10))
    check_error: Mapped[str | None] = mapped_column(String(40))
    #: How many figures and promises the reader says it checked, and how many did not match.
    check_points: Mapped[int | None] = mapped_column(Integer)
    check_findings: Mapped[int | None] = mapped_column(Integer)
    check_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (
        CheckConstraint(_in("status", TURN_STATUSES), name="ck_coach_turn_status"),
        CheckConstraint(f"check_status IS NULL OR {_in('check_status', CHECK_STATUSES)}",
                        name="ck_coach_turn_check_status"),
        Index("ix_coach_turn_thread", "thread_id", "created_at"),
        Index(
            "uq_coach_turn_active", "thread_id", unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )


class CoachLook(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """One look between two weekly reviews: the turn that ran it, what it was sent for, and what came of it."""

    __tablename__ = "coach_looks"

    turn_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("coach_turns.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    #: The events, in the order the coach was given them: ``{kind, ref, day}`` each (``traen.coach.events``), ids and
    #: days only.
    events: Mapped[list] = mapped_column(JSONB, nullable=False)
    #: NULL while its turn runs.
    outcome: Mapped[str | None] = mapped_column(String(10))
    #: How many plan items and sessions its turn changed, read from what the tools answered.
    changes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    #: What the coach said as it closed the look (``close_look``): whether it asks the athlete something, and the
    #: numbers of the events that mattered to its decision. NULL when it did not say.
    asks: Mapped[bool | None] = mapped_column(Boolean)
    mattered: Mapped[list | None] = mapped_column(NullableJSONB)
    #: When the athlete was told of a look that changed or asked something, or no longer needed to be.
    told_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (
        UniqueConstraint("turn_id", name="uq_coach_look_turn"),
        CheckConstraint(f"outcome IS NULL OR {_in('outcome', LOOK_OUTCOMES)}", name="ck_coach_look_outcome"),
        Index("ix_coach_look_created", "athlete_id", "created_at"),
    )


class CoachWakeUp(AthleteScopedMixin, Base):
    """One time the coach asked to be woken: what it is to look at, the latest day, and what may wake it sooner."""

    __tablename__ = "coach_wake_ups"

    id: Mapped[str] = mapped_column(Text, primary_key=True)  # wake_<hex>
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    #: What the coach is to look at, in its own words: the one column that holds text.
    note: Mapped[str] = mapped_column(Text, nullable=False)
    #: Whether the coach told the athlete that it would look: they then hear what it found, a change or none.
    awaited: Mapped[bool] = mapped_column(Boolean, nullable=False)
    latest: Mapped[date] = mapped_column(Date, nullable=False)
    #: What may wake it sooner, and which: a plan session's id, a kind of session (``run/long``), a check-in's id.
    sooner: Mapped[str | None] = mapped_column(String(10))
    sooner_ref: Mapped[str | None] = mapped_column(Text)
    #: The answer that wakes it, as ``traen.interactions.levels`` spells a level; NULL is any answer.
    sooner_level: Mapped[str | None] = mapped_column(Text)
    #: NULL while it is open.
    ended: Mapped[str | None] = mapped_column(String(10))
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: The turn of the look it woke the coach with (``coach_looks.turn_id``).
    turn_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("coach_turns.id"))

    # Each constraint is true or false, never NULL, which a CHECK would let through.
    __table_args__ = (
        CheckConstraint(f"sooner IS NULL OR {_in('sooner', WAKE_UP_TRIGGERS)}", name="ck_coach_wake_up_sooner"),
        CheckConstraint("(sooner IS NULL) = (sooner_ref IS NULL)", name="ck_coach_wake_up_ref"),
        CheckConstraint("sooner_level IS NULL OR sooner IS NOT DISTINCT FROM 'answer'", name="ck_coach_wake_up_level"),
        CheckConstraint(f"ended IS NULL OR {_in('ended', WAKE_UP_ENDS)}", name="ck_coach_wake_up_ended"),
        CheckConstraint("(ended IS NULL) = (ended_at IS NULL)", name="ck_coach_wake_up_ended_at"),
        CheckConstraint(f"(turn_id IS NOT NULL) = (ended IS NOT NULL AND {_in('ended', WOKE)})",
                        name="ck_coach_wake_up_turn"),
    )
