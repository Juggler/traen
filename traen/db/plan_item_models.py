"""The item store: what the planning AI keeps above a session, and every revision of it (migration ``9d27b4e0a6c1``).

Both tables are athlete-scoped (row-level security forced, the tenant policy), carry the page-cache trigger
(a page will read them; ``traen.pages.cache.page_tables``) and are **fenced** from the read-only role:
``__fenced__ = True`` here, and the literal ``traen.db.readonly_grants.FENCED_TABLES`` names both
(``test_readonly_grants.py`` holds the two equal). The operator reads counts and week roles only, through the
views ``plan_item_counts`` and ``plan_item_revision_counts`` (migration ``9d27b4e0a6c1``) and
``plan_week_roles`` (each set week's ISO week and role, migration ``c5a19e7f3b20``); their docstrings
say what each column holds. They are not ORM models, so ``alembic check`` never sees them.

The database checks the envelope's shape only: an item's kind list, its statuses, its content's format
and every write rule are enforced in code (package 2's later PRs), since the kinds may still change and a
deployed check cannot (WORKLOG D131). The one write path is ``traen/coach/items/``.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base, NullableJSONB, UTCDateTime, UUIDPrimaryKeyMixin
from traen.db.coach_models import WRITE_ID_PATTERN
from traen.db.identity import AthleteScopedMixin, athlete_id_column

#: An item id as the database checks it (``ck_plan_item_id``): ``i_`` + 12 of ``[a-z0-9]``, so it looks
#: like neither a session id ``s_…`` nor a write id ``w_…`` (reason parsing claims both).
ITEM_ID_PATTERN = "^i_[a-z0-9]{12}$"
#: The shape of a kind, a status and an author (``ck_plan_item_kind``, ``…_status``, ``ck_plan_item_rev_author``).
SHAPE_PATTERN = "^[a-z_]{2,24}$"
#: A week item's ISO week (``ck_plan_item_week_key``), unique per athlete where set (``uq_plan_item_week``).
WEEK_KEY_PATTERN = "^[0-9]{4}-W[0-9]{2}$"


class PlanItem(Base):
    """One item, at its current revision: a rule, a goal, a week, a note and the other kinds (a
    retired kind's rows stay as history, ``plan_items.RETIRED_KINDS``).

    ``is_open`` is derived by the write path from the kind and the status, and read by the brief and the
    counts view; ``due_on`` is the one date the due list sorts by; ``week_key`` is set on a week item only.
    ``content`` is the whole item, validated by its kind's format before it is written; ``revision``
    is the current one, the compare-and-write token's number (``traen.plan.revision``, kind letter ``i``).
    """

    __tablename__ = "plan_items"
    __fenced__ = True

    athlete_id: Mapped[uuid.UUID] = athlete_id_column(primary_key=True)
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    is_open: Mapped[bool] = mapped_column(Boolean, nullable=False)
    due_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    week_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(f"id ~ '{ITEM_ID_PATTERN}'", name="ck_plan_item_id"),
        CheckConstraint(f"kind ~ '{SHAPE_PATTERN}'", name="ck_plan_item_kind"),
        CheckConstraint(f"status ~ '{SHAPE_PATTERN}'", name="ck_plan_item_status"),
        CheckConstraint(f"week_key IS NULL OR week_key ~ '{WEEK_KEY_PATTERN}'", name="ck_plan_item_week_key"),
        CheckConstraint("revision >= 1", name="ck_plan_item_revision"),
        Index(
            "uq_plan_item_week", "athlete_id", "week_key", unique=True, postgresql_where=text("week_key IS NOT NULL"),
        ),
    )


class PlanItemRevision(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """One revision of an item, as it was written: append-only (the app role holds no UPDATE or DELETE
    on it, ``readonly_grants.APPEND_ONLY_TABLES``).

    It names its item by ``(athlete_id, item_id)`` with ``ON DELETE NO ACTION``: an item with history
    cannot be deleted (a cascade would erase revisions past the revoked DELETE). ``write_id`` is the
    write that cut it and ``reverts_write_id`` the write an undo undoes, both of package 1's shape
    (``coach_models.WRITE_ID_PATTERN``). ``reason_links`` holds ids only, validated in code; ``measures``
    is the stamp of the measures at this write, never recomputed.
    """

    __tablename__ = "plan_item_revisions"
    __fenced__ = True

    item_id: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    author: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    write_id: Mapped[str] = mapped_column(Text, nullable=False)
    reverts_write_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason_links: Mapped[list[Any] | None] = mapped_column(NullableJSONB, nullable=True)
    measures: Mapped[dict[str, Any] | None] = mapped_column(NullableJSONB, nullable=True)
    ts: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint("revision >= 1", name="ck_plan_item_rev_revision"),
        CheckConstraint(f"author ~ '{SHAPE_PATTERN}'", name="ck_plan_item_rev_author"),
        CheckConstraint(f"write_id ~ '{WRITE_ID_PATTERN}'", name="ck_plan_item_rev_write_id"),
        CheckConstraint(
            f"reverts_write_id IS NULL OR reverts_write_id ~ '{WRITE_ID_PATTERN}'",
            name="ck_plan_item_rev_reverts_write_id",
        ),
        ForeignKeyConstraint(
            ["athlete_id", "item_id"], ["plan_items.athlete_id", "plan_items.id"],
            name="fk_plan_item_rev_item", ondelete="NO ACTION",
        ),
        UniqueConstraint("athlete_id", "item_id", "revision", name="uq_plan_item_rev_revision"),
        Index("ix_plan_item_revisions_write", "athlete_id", "write_id"),
        Index("ix_plan_item_revisions_reverts", "athlete_id", "reverts_write_id"),
    )
