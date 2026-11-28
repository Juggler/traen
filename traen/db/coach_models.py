"""SQLAlchemy ORM models for the canonical plan tables.

These hold authored coaching data that cannot be regenerated (unlike the Garmin
mirror tables in models.py). They share the one `Base` metadata — a single
Postgres database is the source of truth — and the schema is created and evolved
by Alembic migrations.

Every table is athlete-scoped (step 2b). The former ``singleton`` rows
(``coach_meta``, ``plan_macro``) are now one-row-per-athlete, keyed by
``athlete_id``; the natural-key table (``plan_weeks``) folds ``athlete_id`` into its
composite primary key so two athletes can share an ``iso_week``. RLS scopes every
read/write to the athlete on the connection, so no query carries a ``WHERE athlete_id``
filter.

`prescription` is stored verbatim: the structured-authoring tree is the product.
"""

from __future__ import annotations

import re
import secrets
import string
import uuid

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from traen.db.base import Base, NullableJSON, NullableJSONB
from traen.db.identity import AthleteScopedMixin, athlete_id_column


class CoachMeta(Base):
    __tablename__ = "coach_meta"

    # One row per athlete (was a global singleton keyed 1).
    athlete_id: Mapped[uuid.UUID] = athlete_id_column(primary_key=True)
    # Neither bumped nor read: the plan writes stopped numbering themselves here. Kept, and
    # seeded 0 (NOT NULL, no default), because the image a deploy replaces still bumps it for
    # the 45 to 50 seconds it runs on the new schema; it leaves in a later release, with the
    # table, which then holds nothing anything reads (`wiki/operations.md`, "two releases").
    change_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[str | None] = mapped_column(Text)


class PlanMacro(Base):
    __tablename__ = "plan_macro"

    # One row per athlete (was a global singleton keyed 1).
    athlete_id: Mapped[uuid.UUID] = athlete_id_column(primary_key=True)
    goal_races: Mapped[list | None] = mapped_column(NullableJSON)
    blocks: Mapped[list | None] = mapped_column(NullableJSON)
    weekly_availability: Mapped[dict | None] = mapped_column(NullableJSON)
    # Dated exceptions to weekly_availability (gap 20): a camp, a trip, a pool
    # closure. Its own column rather than nested inside weekly_availability,
    # which is typed dict[str, float] with a weekday-key validator.
    availability_windows: Mapped[list | None] = mapped_column(NullableJSON)
    athlete_profile: Mapped[dict | None] = mapped_column(NullableJSON)
    notes: Mapped[str | None] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[str | None] = mapped_column(Text)


class PlanWeek(Base):
    __tablename__ = "plan_weeks"

    athlete_id: Mapped[uuid.UUID] = athlete_id_column(primary_key=True)
    iso_week: Mapped[str] = mapped_column(Text, primary_key=True)
    notes: Mapped[str | None] = mapped_column(Text)
    # Declared microcycle shape (alternating | clustered | double_day | shock);
    # vocabulary enforced at the Pydantic boundary (WeekFile.structure), not by
    # a CHECK — matching how other authored enums are stored.
    structure: Mapped[str | None] = mapped_column(Text)
    # The weekly's structured conditionals (#362, `WeekFile.readiness_rules`) and
    # what the daily did with each one on the day it was due (`WeekFile.rule_outcomes`).
    # Nothing writes either or evaluates a stored rule any more; the rows stay as stored.
    # NULL is "nothing authored / nothing recorded" and loads as an empty list;
    # the vocabularies are enforced at the Pydantic boundary like `structure`.
    readiness_rules: Mapped[list | None] = mapped_column(NullableJSONB)
    rule_outcomes: Mapped[list | None] = mapped_column(NullableJSONB)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[str | None] = mapped_column(Text)

    sessions: Mapped[list[PlanSession]] = relationship(back_populates="week", order_by="PlanSession.ordinal")


class PlanSession(Base):
    __tablename__ = "plan_sessions"

    # Composite PK (athlete_id, id), like every other natural-key coaching table:
    # the session id is an authored, *shareable* value — two athletes could cut over
    # from copies of the same pre-Postgres plan store, or reuse a stable id — so it is
    # unique within an athlete, never globally. RLS still scopes every row.
    athlete_id: Mapped[uuid.UUID] = athlete_id_column(primary_key=True)
    id: Mapped[str] = mapped_column(Text, primary_key=True)  # s_… (is_session_id), immutable within the athlete
    iso_week: Mapped[str] = mapped_column(Text, nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    day: Mapped[str | None] = mapped_column(Text)
    sport: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    purpose: Mapped[str | None] = mapped_column(Text)
    export_to_garmin: Mapped[bool | None] = mapped_column(Boolean)
    export_zwo: Mapped[bool | None] = mapped_column(Boolean)
    prescription: Mapped[dict] = mapped_column(JSON, nullable=False)  # full structured-authoring tree, verbatim
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[str | None] = mapped_column(Text)

    week: Mapped[PlanWeek] = relationship(back_populates="sessions")

    __table_args__ = (
        # Composite FK: a session belongs to its athlete's week of that iso_week.
        ForeignKeyConstraint(
            ["athlete_id", "iso_week"],
            ["plan_weeks.athlete_id", "plan_weeks.iso_week"],
        ),
        Index("ix_plan_sessions_iso_week", "athlete_id", "iso_week"),
    )


#: Why a plan changed. The closed vocabulary exists so the question "was this
#: mutation repairing a load curve or answering a performance deficit?" can be
#: ANSWERED rather than argued — that is gap 1's second failure, and a free-text
#: reason cannot settle it.
JUSTIFICATION_KINDS = (
    "capability",           # a measured performance deficit or gain
    "deliverability",       # load shape, ramp, availability — the LOAD ledger
    "health",               # injury, illness, wellness
    "athlete_request",
    "routine_maintenance",  # scheduled authoring with no signal behind it
)


#: A write id's shape, as the database checks it (``ck_plan_rev_write_id``, and the item store's
#: ``ck_plan_item_rev_write_id``): ``w_`` + 16 of ``[a-z0-9]``. Minted by :func:`new_write_id`.
WRITE_ID_PATTERN = "^w_[a-z0-9]{16}$"
#: :data:`WRITE_ID_PATTERN` compiled once, for the code that checks a write id before asking the database.
WRITE_ID = re.compile(WRITE_ID_PATTERN)
_WRITE_ID_ALPHABET = string.ascii_lowercase + string.digits


def new_write_id() -> str:
    """A fresh write id: ``w_`` + 16 of ``[a-z0-9]`` from ``secrets``, opaque, never a counter. Here,
    beside its pattern, so the session write (``traen.coach.write``) and the item write
    (``traen.coach.items.write``) mint the same shape without importing each other."""
    return "w_" + "".join(secrets.choice(_WRITE_ID_ALPHABET) for _ in range(16))


class PlanRevision(AthleteScopedMixin, Base):
    __tablename__ = "plan_revisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_kind: Mapped[str] = mapped_column(Text, nullable=False)  # macro | week | session
    entity_id: Mapped[str] = mapped_column(Text, nullable=False)  # "singleton" | iso_week | session id
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    # Full entity at this revision; tombstones keep the last state.
    content: Mapped[dict | None] = mapped_column(NullableJSON)
    author: Mapped[str] = mapped_column(Text, nullable=False)  # interactive | routine | human
    reason: Mapped[str | None] = mapped_column(Text)
    # Which ledger justified this change. Nullable because history predates it and
    # because not every write is a coaching decision; the audit reads it as
    # "unstated" rather than pretending.
    justification_kind: Mapped[str | None] = mapped_column(Text)
    # The audit flags a write CONSCIOUSLY ACCEPTED — a list of {code, scope, why},
    # the same list on every row one write records (issue #357). NULL means the
    # write stated nothing about acceptances; an empty list is a statement too
    # ("none accepted"). No writer stamps it since the agents' put verbs went
    # (2026-10); the column keeps its history.
    accepted_flags: Mapped[list | None] = mapped_column(NullableJSONB)
    # What the change RESTS ON (issue #328): a JSON list of `{kind, ref, note, citation}`
    # entries, the same list on every row one write recorded. No writer states one now, so
    # it is NULL on every new row, and nothing reads or validates what older rows hold.
    evidence: Mapped[list | None] = mapped_column(NullableJSONB)
    # What the write EXPECTED to see next (issue #328): one JSON object — a session, a
    # segment, a channel, a `session_stats` member, a relation, a value and a horizon — on
    # one row per write. NULL on every new row; nothing reads it since the `traen plan`
    # group left (WP29 step 6c), and the stored objects stay as they are.
    expectation: Mapped[dict | None] = mapped_column(NullableJSONB)
    # The PREDICTION RECORD (session stimulus W2c): what a run, bike or swim session
    # was predicted to be when this revision was cut — W1's prescription analysis, the
    # forecast load and its basis, W2b's expected HR and RPE — with the anchors and their
    # provenance, the zone sets, the table hashes and the issuing build
    # (`traen.analytics.prediction.models.PredictionRecord`, stored form). Written once,
    # with the revision, by `traen.coach.write`; NEVER edited or recomputed. A later
    # write of the session cuts a new revision with a new record, or with the record in
    # force carried forward when its prediction input is unchanged. NULL on every other
    # row: a session revision from before the record existed reads "not predicted"
    # (`traen.analytics.prediction.scoring`), never a retrospective recomputation.
    prediction: Mapped[dict | None] = mapped_column(NullableJSONB)
    ts: Mapped[str] = mapped_column(Text, nullable=False)
    # The routine run that cut this revision, and the logical run it belongs to — the
    # effect key (the agent design's G3). The routine runs that stamped it went with
    # the in-app agents (2026-10-29): nothing writes either column now, and both are
    # NULL off a run and on every row before G3.
    run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    run_key: Mapped[str | None] = mapped_column(Text, nullable=True, index=True)
    # The WRITE that cut this row (migration ``8f75de16fc5b``): ``w_`` + 16 of ``[a-z0-9]``
    # (``WRITE_ID_PATTERN``), minted once per write by ``traen.coach.write`` and the same on
    # every row that write cuts (its sessions, removals and container weeks). Opaque, never a
    # counter. NULL on every row stored before it, and on rows a test seed stores directly.
    write_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # On every row an undo of a whole write cuts, the write it undoes: written by
    # ``traen.coach.write.undo_write``. A row carrying it carries its own ``write_id`` too.
    reverts_write_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The session ids the reason names, checked to exist when the write ran: a list of
    # ``{"kind": "session", "id": "s_…"}`` in order of first appearance, no duplicates; NULL
    # when the reason names none. The reason itself stays word for word (drift groups writes
    # by identical reasons, ``traen.plan.drift``).
    reason_links: Mapped[list | None] = mapped_column(NullableJSONB)

    __table_args__ = (
        # Enforced HERE, not only in the write path: the whole argument of this
        # increment is that a rule which lives in Python is one raw INSERT or one
        # future writer away from being gone. Historical rows stay valid because
        # NULL is allowed — "unstated" is a real answer.
        CheckConstraint(
            "justification_kind IS NULL OR justification_kind IN "
            f"({', '.join(repr(k) for k in JUSTIFICATION_KINDS)})",
            name="ck_plan_rev_justification_kind",
        ),
        CheckConstraint(f"write_id IS NULL OR write_id ~ '{WRITE_ID_PATTERN}'", name="ck_plan_rev_write_id"),
        CheckConstraint(
            f"reverts_write_id IS NULL OR (write_id IS NOT NULL AND reverts_write_id ~ '{WRITE_ID_PATTERN}')",
            name="ck_plan_rev_reverts_write_id",
        ),
        Index("ix_plan_revisions_entity", "athlete_id", "entity_kind", "entity_id"),
        Index("ix_plan_revisions_write", "athlete_id", "write_id"),
        Index("ix_plan_revisions_reverts", "athlete_id", "reverts_write_id"),
        # A revision number is unique within an entity's history (per athlete). A
        # resurrected entity that restarted at 1 used to collide here silently;
        # writers now allocate max(history)+1, and this makes any regression fail
        # loudly at commit rather than corrupt revision ordering.
        Index(
            "ux_plan_revisions_entity_revision",
            "athlete_id",
            "entity_kind",
            "entity_id",
            "revision",
            unique=True,
        ),
    )
