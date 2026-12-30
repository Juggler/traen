"""Athlete-input channel tables — the dashboard's interactive layer.

Comments, check-ins (questions the athlete's Claude schedules) + the athlete's
answers, and the session stopwatch, in the one Postgres, athlete-scoped like
everything else (RLS). Written from the browser (athlete) and the athlete's own
Claude (the check-in tools), read by the dashboard REST layer and the
`list_interactions` tool.

Session completions retired (manual-completed-sessions): marking a session done
now materialises a real manual `ActivityResult` row (see traen/sync/manual.py),
so completion state lives with every other executed session.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base, NullableJSONB, UTCDateTime, UUIDPrimaryKeyMixin
from traen.db.identity import AthleteScopedMixin, athlete_id_column


class SessionTimer(Base):
    """The wall clock a session was executed against — started from the dashboard,
    stopped when the athlete saves the session.

    The row IS the timer: the browser holds no start instant of its own, so a
    reload, a dead connection, or a phone that sleeps mid-session cannot lose it.
    Elapsed time is always derived here from ``started_at``, never from the
    client's clock, and the athlete stays free to overwrite the duration the
    timer proposes.

    Natural key (athlete_id, session_id) — one timer per plan session; a restart
    overwrites rather than accumulating a history nobody reads.
    """

    __tablename__ = "session_timers"

    athlete_id: Mapped[uuid.UUID] = athlete_id_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(Text, primary_key=True)  # a plan session id (is_session_id)
    started_at: Mapped[str] = mapped_column(Text, nullable=False)  # ISO-8601 UTC
    # Null while the session is still running; set once by the save that ends it.
    ended_at: Mapped[str | None] = mapped_column(Text)


class SessionComment(AthleteScopedMixin, Base):
    """Free-text athlete comment on a plan session (many per session)."""

    __tablename__ = "session_comments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False, server_default="athlete")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class Question(AthleteScopedMixin, Base):
    """One question put to the athlete, over an active window.

    A **check-in** (``cadence="daily"``, no ``home``) is the shape written today: a
    recurring instrument, canonically a symptom score while a niggle is active, which
    the athlete's Claude creates with ``create_check_in`` and reads via
    ``list_interactions``.

    A **session check-in** (``cadence="sessions"``) is asked only on the days the plan
    holds a session of ``on_sport`` (and ``on_workout_type``, when set): "worst foot pain on
    today's long run" is ``run``/``long``.

    A one-shot (``cadence="once"``, usually with a ``home``) exists only on older rows, and
    is asked on no day: Today does not show it and ``list_interactions`` says so. They and
    their answers are kept as the athlete's data.

    Which days a check-in is asked is ONE rule, ``traen.interactions.schedule``; every
    reader (Today, missing days, the push, the plan measure) calls it, and the harness
    check ``confined-names`` fails a module outside it and the store that reads
    ``cadence`` or the ``on_*`` columns.
    """

    __tablename__ = "questions"

    id: Mapped[str] = mapped_column(Text, primary_key=True)  # q_<hex>
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)  # scale_0_10 | bool | text
    active_from: Mapped[str] = mapped_column(Text, nullable=False)  # ISO date
    active_to: Mapped[str] = mapped_column(Text, nullable=False)  # ISO date
    cadence: Mapped[str] = mapped_column(Text, nullable=False)  # daily | sessions | once
    # A session check-in's planned session: the sport and, optionally, the workout type,
    # each as the plan stores it (``general_info.workout_type``). Set exactly when
    # ``cadence`` is ``sessions`` (``ck_question_sessions``).
    on_sport: Mapped[str | None] = mapped_column(Text)
    on_workout_type: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text, nullable=False, server_default="agent")
    # How it reached the athlete: "card" answers in place on the dashboard;
    # "conversation" is only on older rows. Every check-in is a card (the column
    # default), so pre-existing rows are correct without a backfill.
    channel: Mapped[str] = mapped_column(Text, nullable=False, server_default="card")
    # "<slug>" or "<slug>#<section>": where a one-shot's answer was meant to go, on
    # older rows. Null for check-ins, whose answers are signal rather than knowledge.
    home: Mapped[str | None] = mapped_column(Text)
    # One athlete-facing line: why this is being asked, shown under the prompt.
    # An athlete asked something personal is owed the reason.
    why: Mapped[str | None] = mapped_column(Text)
    # The answer that has the in-app coach look before its weekly review (``traen.coach.events``): ``>=N`` or ``<=N``
    # on a 0-10 check-in, ``yes`` or ``no`` on a yes/no one (``traen.interactions.levels``). Its coach's own choice;
    # NULL: a number or a yes waits for the review.
    look_when: Mapped[str | None] = mapped_column(Text)
    # Which injury a MONITORING check-in measures: an `i_…` id inside the plan
    # macro's JSON, so NOT a foreign key. Nothing writes or reads it now
    # (``store.create_question`` takes none).
    injury_id: Mapped[str | None] = mapped_column(Text)
    # Which ACTIVITY a question is about (#322). Nothing writes or reads it now
    # (``store.create_question`` takes none). A real foreign key (unlike ``injury_id``,
    # whose target is JSON inside the macro): the raw row is the durable activity
    # handle every other per-activity record keys on, and a deleted self-report
    # unlinks the question rather than failing the delete.
    raw_activity_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("raw_activities.id", ondelete="SET NULL"), nullable=True
    )
    # Set on older one-shot rows when their answer was copied to ``home``. Nothing
    # reads or writes it now; the column stays with those rows.
    promoted_at: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    # The key ``answer_history`` names its question by, athlete and id together: a foreign-key
    # check bypasses row-level security, so a key on ``id`` alone would accept another
    # athlete's question (migration ``8f75de16fc5b``).
    __table_args__ = (
        UniqueConstraint("athlete_id", "id", name="uq_question_athlete_id"),
        CheckConstraint(
            "((cadence = 'sessions') = (on_sport IS NOT NULL)) AND (on_workout_type IS NULL OR on_sport IS NOT NULL)",
            name="ck_question_sessions",
        ),
    )


class Answer(AthleteScopedMixin, Base):
    """An athlete answer to a question, one per (question, date)."""

    __tablename__ = "answers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    question_id: Mapped[str] = mapped_column(ForeignKey("questions.id"), nullable=False, index=True)
    answer_date: Mapped[str] = mapped_column(Text, nullable=False)  # ISO date the answer is for
    value: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False, server_default="athlete")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (UniqueConstraint("question_id", "answer_date", name="uq_answer_question_date"),)


class AnswerHistory(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """What a check-in answer was before a different value replaced it: one row per replacement
    (migration ``8f75de16fc5b``).

    ``answers`` keeps one row per question and date and is overwritten in place when the athlete
    changes their answer; this row keeps the value it held. ``value``, ``source`` and
    ``answered_at`` (the replaced row's ``created_at``, verbatim) are copied as stored, never
    interpreted. Its one writer is ``traen.interactions.store.record_check_in_answer``, in the
    transaction that overwrites the answer, so the dashboard's card and the ``answer_check_in`` tool
    both keep it; the same value again writes none. Nothing reads it yet; no page reads it, so it
    is in ``traen.pages.cache.UNREAD_TABLES`` and carries no data-version trigger. Readable by the
    read-only role, as ``answers`` is.
    """

    __tablename__ = "answer_history"

    question_id: Mapped[str] = mapped_column(Text, nullable=False)
    answer_date: Mapped[str] = mapped_column(Text, nullable=False)  # ISO date the answer is for
    value: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    answered_at: Mapped[str] = mapped_column(Text, nullable=False)
    replaced_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)

    __table_args__ = (
        # Through (athlete_id, question_id): a foreign-key check bypasses row-level security, so
        # the athlete in the key is what keeps a row from naming another athlete's question.
        ForeignKeyConstraint(
            ["athlete_id", "question_id"], ["questions.athlete_id", "questions.id"], name="fk_answer_history_question",
        ),
        Index("ix_answer_history_question_date", "athlete_id", "question_id", "answer_date"),
    )


#: The kinds of input :class:`AthleteInput` counts (``ck_athlete_input_kind``), as part 1 of the brief
#: names them.
ATHLETE_INPUT_KINDS = ("answer", "comment", "report", "activity")


class AthleteInput(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """One input the athlete made in the app: a check-in answer, a session comment, a session report,
    an activity ticked, logged or taken back. Append-only (migration ``c4e8a1f6b2d9``).

    The athlete's words and numbers stay in their own tables; a row here holds only the ``kind``, the
    ``ref`` of what it was about (an id, never text) and when (``at``: the insert's own moment, which
    its writer sets with ``clock_timestamp()``, not its transaction's start). Its one writer is
    ``traen.interactions.input_log.note_input``, called in the transaction that stores the input, so
    the two land or fail together. Its count is the athlete-input mark the brief token signs
    (``traen.app.mcp.brief_token``): the app role may only insert and read it
    (``traen.db.readonly_grants.APPEND_ONLY_TABLES``), so the count only grows. No page reads it
    (``traen.pages.cache.UNREAD_TABLES``).
    """

    __tablename__ = "athlete_inputs"

    kind: Mapped[str] = mapped_column(Text, nullable=False)
    ref: Mapped[str] = mapped_column(Text, nullable=False)
    at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint("kind IN ('" + "', '".join(ATHLETE_INPUT_KINDS) + "')", name="ck_athlete_input_kind"),
        Index("ix_athlete_inputs_at", "athlete_id", "at"),
    )


class SwimParseJob(AthleteScopedMixin, Base):
    """One press of Send on a swim report — the parse as a job the server owns.

    A submit used to be a request that stayed open for the whole parse: three
    model samples in series at the highest effort, plus an escalation, against a
    browser that gave up after two minutes. The parse routinely outlived that,
    the spinner died, and the athlete's words died with it. Now the press writes
    THIS ROW and returns; a detached task (``traen/interactions/swim_jobs.py``)
    drives the parse to whatever end it reaches and lands the outcome here, so a
    closed tab, a dropped connection or a deploy in the middle changes nothing
    the athlete can see except how long they wait.

    ``text`` is the athlete's own words, verbatim, kept whatever happens to the
    parse — a failed job hands them back for rewording rather than asking for
    them again. ``status``:

    - ``queued`` — waiting for a process to pick it up (freshly submitted, or
      handed back by a process that was shutting down mid-parse).
    - ``running`` — a pump owns it; ``heartbeat_at`` proves the owner is alive.
      A heartbeat older than the stale window means the owner died without
      saying so, and the next sweep adopts the row.
    - ``draft`` — parsed, but the gate wants an answer; ``result`` holds the
      report and the gate view, and nothing is recorded until the athlete
      confirms (which settles this row to ``written``).
    - ``written`` — recorded as a manual activity; ``result`` carries what was
      stored, the settled table renders from the snapshot.
    - ``failed`` — ``error`` is the sentence the athlete reads, ``error_detail``
      what the operator needs.
    - ``cancelled`` — the athlete withdrew it while it ran.

    ``attempts`` counts claims, so a job a dying process keeps handing back is
    retried a bounded number of times and then fails with a reason, instead of
    looping across deploys forever. ``claim_token`` counts them too and binds a
    claimant's writes (``traen.job_queue``, migration ``b178fccabbc8``). ``dismissed_at`` is the athlete closing a
    finished job's read-back (Discard on a draft, dismissing a failure): the row
    stays for the ledger, the composer stops showing it.

    Timestamps are ``timestamptz`` rather than the ISO text the sibling tables
    use, because the stale-heartbeat rule is time ARITHMETIC evaluated in
    Postgres (``heartbeat_at < now() - interval``) and must not depend on how a
    Python clock formatted a string.
    """

    __tablename__ = "swim_parse_jobs"

    id: Mapped[str] = mapped_column(Text, primary_key=True)  # spj_<hex>
    session_id: Mapped[str] = mapped_column(Text, nullable=False, index=True)  # a plan session id (is_session_id)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # Frozen at submit, like the report freezes it: a job resumed after a deploy
    # parses against the same number the press was made with.
    css_seconds_per_100m: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    claim_token: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    progress_done: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    progress_total: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # {"report": …, "gate": …, "activity": …} once the job is a draft or written.
    result: Mapped[dict | None] = mapped_column(NullableJSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    dismissed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
