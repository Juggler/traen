"""The athlete's running shoes, a planned session's shoe and the athlete's shoe on an activity (WP45, D108).

Three athlete-scoped tables (RLS forced, migration ``c4e8a2f6b913``), each carrying the page-version trigger
(``traen.pages.cache``), because the pages will read them. The rules that read them (which run wants which
shoe, what a recorded run's shoe is, how far a shoe has run) are ``traen.shoes``; this module only stores.

**Nothing here is ever deleted.** A shoe is retired (``retired_at``), never removed; a planned session's shoe
and an activity's shoe are settings, updated in place, and clearing one stores NULL in ``shoe_id``. The shoe
foreign keys carry the athlete (``(athlete_id, shoe_id)`` -> ``shoes(athlete_id, id)``), so a row can never
name another athlete's shoe, whatever a caller passes: a foreign-key check does not go through row-level
security.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    Enum,
    Float,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin
from traen.db.identity import AthleteScopedMixin, athlete_id_column
from traen.enums import ShoeType

#: Who set a planned session's shoe: the pick job (PR 3) or the athlete. The athlete's word is never
#: overwritten by the job.
SHOE_CHOOSERS = ("job", "athlete")

_SHOE_TYPE = Enum(
    ShoeType, native_enum=False, create_constraint=False, length=20,
    values_callable=lambda kinds: [kind.value for kind in kinds],
)


class Shoe(AthleteScopedMixin, UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One running shoe of the athlete's.

    ``starting_km`` is the distance it had run before traen counted it (the athlete's own figure, and how a
    drifting watch is corrected); ``counts_from`` is the athlete's local date it was added, the first day a run
    adds to it. ``warn_at_km`` is the athlete's own limit, a whole number of kilometres printed as entered, and
    has NO default for any type (science pre-review
    "Must change 4", E-S51): traen suggests no number. ``first_choice`` breaks a tie between two shoes of one
    type; at most one active shoe per type and athlete holds it (``uq_shoe_first_choice``). Retired, never
    deleted: ``retired_at`` keeps the history, and un-retiring clears it.
    """

    __tablename__ = "shoes"

    name: Mapped[str] = mapped_column(Text, nullable=False)
    shoe_type: Mapped[ShoeType] = mapped_column(_SHOE_TYPE, nullable=False)
    starting_km: Mapped[float] = mapped_column(Float, nullable=False, server_default=text("0"))
    warn_at_km: Mapped[int | None] = mapped_column(Integer)
    first_choice: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"), default=False)
    counts_from: Mapped[date] = mapped_column(Date, nullable=False)
    retired_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (
        CheckConstraint("char_length(name) BETWEEN 1 AND 60 AND name ~ '[^[:space:]]'", name="ck_shoe_name"),
        CheckConstraint(
            "shoe_type IN ('race', 'track_spikes', 'tempo', 'daily', 'max_cushion', 'trail', 'other')",
            name="ck_shoe_type",
        ),
        CheckConstraint("starting_km >= 0", name="ck_shoe_starting_km"),
        CheckConstraint("warn_at_km IS NULL OR warn_at_km > 0", name="ck_shoe_warn_at_km"),
        # The target of the athlete-carrying foreign keys below.
        UniqueConstraint("athlete_id", "id", name="uq_shoe_athlete_id"),
        Index(
            "uq_shoe_first_choice", "athlete_id", "shoe_type", unique=True,
            postgresql_where=text("first_choice AND retired_at IS NULL"),
        ),
    )


class SessionShoe(Base):
    """The shoe of one planned session: who chose it, by which rule row, from which content.

    Keyed by the session's id as text with NO foreign key to ``plan_sessions``: removing a session deletes its
    row and ``plan_revert`` brings it back on the same id, so a key with a foreign key would lose the pick. A
    session removed and created anew gets a new id, and its shoe is chosen again.

    ``chosen_by`` is ``job`` (the pick job, PR 3; then ``rule_row`` names the table row,
    ``traen.shoes.rules.RuleRow``, and a shoe is named: ``ck_session_shoe_job``) or ``athlete``. When the athlete
    confirms, changes or clears the shoe, the kind the job read for the session's present content stays in
    ``rule_row`` (WP46 PR 2: the offer to pin names it); a row the athlete set before any job pick, or over a pick
    made for other content, has none. ``content_hash``
    is ``traen.shoes.store.session_content_hash`` of the session the pick was made from, so a later change to
    the session can be seen. A setting: a change updates the row in place, and the athlete clearing it stores
    NULL in ``shoe_id`` (the athlete's word "no shoe"), never a deletion.
    """

    __tablename__ = "session_shoes"

    athlete_id: Mapped[uuid.UUID] = athlete_id_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(Text, primary_key=True)
    shoe_id: Mapped[uuid.UUID | None] = mapped_column()
    rule_row: Mapped[str | None] = mapped_column(String(20))
    chosen_by: Mapped[str] = mapped_column(String(10), nullable=False)
    content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    #: A job pick's fingerprint of the rules' version and the athlete's active shoes it was made from
    #: (``store.shoes_fingerprint``): when it changes, the sweep re-picks from the stored row with no model call;
    #: ``store.found_none`` of it when that re-pick found no shoe. A row the athlete set keeps the value the job
    #: pick before it had (NULL if there was none), which nothing reads: the athlete's pick is always shown.
    shoes_hash: Mapped[str | None] = mapped_column(Text)
    #: Who named the kind in ``rule_row`` (WP46 PR 3, migration ``b3e7a1d5c829``; ``KIND_SOURCES``): ``model``
    #: (the pick job's call), ``plan`` (the plan's workout type by the fixed rule, ``rules.plain_rule_row``,
    #: because the model gave no kind; the line beside the pick says so), later ``athlete``. NULL on a row stored
    #: before the column, read as the model's.
    kind_source: Mapped[str | None] = mapped_column(String(10))
    chosen_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["athlete_id", "shoe_id"], ["shoes.athlete_id", "shoes.id"], name="fk_session_shoe_shoe",
        ),
        CheckConstraint("chosen_by IN ('job', 'athlete')", name="ck_session_shoe_chosen_by"),
        CheckConstraint(
            "chosen_by <> 'job' OR (shoe_id IS NOT NULL AND rule_row IS NOT NULL)", name="ck_session_shoe_job",
        ),
        CheckConstraint(
            "kind_source IS NULL OR kind_source IN ('model', 'plan', 'athlete')", name="ck_session_shoe_kind_source",
        ),
    )


#: Who named a pick's kind (``SessionShoe.kind_source``): the model, the plan's workout type, the athlete.
KIND_SOURCES = ("model", "plan", "athlete")


class ActivityShoe(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """The athlete's own choice of shoe on one recorded activity.

    Keyed like ``activity_flags``, by the provider's activity (``provider`` + ``provider_activity_id``) with no
    foreign key, so a retransform (which re-mints every result row) and a resync that drops and brings back a
    raw both find it again. A choice made on a self-report keeps its ``man_`` key and follows the recording that
    supersedes it: ``traen.shoes.store`` reads it through ``RawActivity.superseded_by``, so the sync path writes
    nothing here.

    **A setting, updated in place**: one row per activity (``uq_activity_shoe_key``); a change rewrites
    ``shoe_id`` and ``chosen_at``, and clearing stores NULL (the athlete's word "no shoe", which still wins
    over the planned session's shoe). Never deleted.
    """

    __tablename__ = "activity_shoes"

    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    provider_activity_id: Mapped[str] = mapped_column(String(255), nullable=False)
    shoe_id: Mapped[uuid.UUID | None] = mapped_column()
    chosen_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["athlete_id", "shoe_id"], ["shoes.athlete_id", "shoes.id"], name="fk_activity_shoe_shoe",
        ),
        Index("uq_activity_shoe_key", "athlete_id", "provider", "provider_activity_id", unique=True),
    )


#: Why a pin ended: its shoe was retired, the athlete set another shoe for the kind, or went back to traen's order.
PIN_END_REASONS = ("retired", "replaced", "removed")


class ShoePin(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """The athlete's pin: "this shoe for every run of that kind" (WP46 PR 2, migration ``f2a6c8e4b179``).

    ``rule_row`` is a kind of run (``traen.shoes.rules.RuleRow``, as text: the kinds are add-only, so no CHECK
    lists them), never ``test`` (found by the plan's own test fields) nor the ``only_shoe`` marker
    (``ck_shoe_pin_kind``). At most one OPEN pin per kind (``uq_shoe_pin_open``). **Never deleted**: a pin is
    ended in place, ``ended_at`` with its ``end_reason`` (``PIN_END_REASONS``; ``ck_shoe_pin_end``), and the
    ended ones are the history the card reads ("Changed: <shoe> retired"). The shoe key carries the athlete. The
    rules that read pins are ``traen.shoes`` (``rules.shoe_for_kind``, ``store.set_pin``). Profile reads it, so
    it carries the page-version trigger.
    """

    __tablename__ = "shoe_pins"

    rule_row: Mapped[str] = mapped_column(String(20), nullable=False)
    shoe_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    set_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    end_reason: Mapped[str | None] = mapped_column(String(10))

    __table_args__ = (
        ForeignKeyConstraint(["athlete_id", "shoe_id"], ["shoes.athlete_id", "shoes.id"], name="fk_shoe_pin_shoe"),
        CheckConstraint("rule_row NOT IN ('test', 'only_shoe')", name="ck_shoe_pin_kind"),
        CheckConstraint(
            "(ended_at IS NULL) = (end_reason IS NULL) "
            "AND (end_reason IS NULL OR end_reason IN ('retired', 'replaced', 'removed'))",
            name="ck_shoe_pin_end",
        ),
        Index("uq_shoe_pin_open", "athlete_id", "rule_row", unique=True, postgresql_where=text("ended_at IS NULL")),
    )


#: A pick job's states: waiting, owned by a worker, settled with a pick or with none, or given up.
PICK_JOB_STATES = ("queued", "running", "done", "failed")


class ShoePickJob(AthleteScopedMixin, Base):
    """One request for the shoe-pick job to name the row of one planned run's content (WP45, PR 3).

    The queue of ``traen.shoes.pick_job``, worked like ``swim_parse_jobs``: the row is the truth and a task in
    the app process the worker; every transition is a conditional UPDATE, a ``running`` row whose heartbeat has
    gone stale is adopted, and ``attempts`` counts claims (bounded) since the job was last queued: a re-queue
    sets it back to 0. ``claim_token`` counts every claim and is never set back: a claimant's writes are bound
    to it (``traen.job_queue``, migration ``b178fccabbc8``). No page reads it (``traen.pages.cache.UNREAD_TABLES``),
    so it carries no page-version trigger.

    **One job per session and content** (``uq_shoe_pick_job_content``): ``content_hash`` is
    ``traen.shoes.store.session_content_hash`` of the session when it was queued, so a session is asked about
    once per content and prompt revision: a refused or invalid answer is not asked again until the session or
    the prompt changes (``prompt_revision``: the same row is queued again), while a job that never reached the
    model is queued again after a rest (``pick_job.RETRY_AFTER``). ``outcome`` is how
    it ended: ``picked``, ``no_shoe`` (the row named, but no shoe of its chain), ``skipped`` (the session
    changed, went, or the athlete chose meanwhile), ``gave_up``, or the call's failure
    (``refused``, ``truncated``, ``invalid``, ``unavailable``); ``rule_row`` the row the model named, if it did.
    Holds no athlete-provided text: a session id, a hash, codes.
    """

    __tablename__ = "shoe_pick_jobs"

    id: Mapped[str] = mapped_column(Text, primary_key=True)  # spk_<hex>
    session_id: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    claim_token: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    outcome: Mapped[str | None] = mapped_column(String(20))
    rule_row: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: The prompt revision (``traen.llm.shoe_pick.PROMPT_REVISION``) the job was settled at by the model or by
    #: the session (WP46 PR 3, migration ``b3e7a1d5c829``): every outcome but a job that never reached the model
    #: (``unavailable``, ``gave_up``, retried on their own clock). NULL on a job settled before the column, read
    #: as an older revision: the sweep queues the same row again (``traen.shoes.pick_job``).
    prompt_revision: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (
        CheckConstraint("status IN ('queued', 'running', 'done', 'failed')", name="ck_shoe_pick_job_status"),
        Index("uq_shoe_pick_job_content", "athlete_id", "session_id", "content_hash", unique=True),
    )
