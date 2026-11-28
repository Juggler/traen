"""load_watch_flags — the agent design's G13 (the load and energy watch)

- ``load_watch_flags`` (athlete-scoped, RLS + FORCE): a multi-week load or energy trend
  the load watch found, with its dated evidence, awaiting or holding the weekly review's
  verdict (``traen.db.routine_models.LoadWatchFlag``). No row of any other table changes.

Stacked on the current head (never an edit of an existing migration: every migration on
``main`` has already run against production).

Revision ID: b3d5f7a9c1e4
Revises: a9c1e3f5b7d2
Create Date: 2026-09-27
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "b3d5f7a9c1e4"
down_revision: str | None = "a9c1e3f5b7d2"
branch_labels: str | None = None
depends_on: str | None = None

_SCOPED_TABLES = ("load_watch_flags",)


def upgrade() -> None:
    op.create_table(
        "load_watch_flags",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("trend_key", sa.Text(), nullable=False),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("opened_on", sa.Date(), nullable=False),
        sa.Column("last_seen_on", sa.Date(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.Text(), server_default="open", nullable=False),
        sa.Column("verdict", sa.Text(), nullable=True),
        sa.Column("verdict_note", sa.Text(), nullable=True),
        sa.Column("verdict_by", sa.Text(), nullable=True),
        sa.Column("verdict_run_key", sa.Text(), nullable=True),
        sa.Column("answered_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("obligation_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column(
            "athlete_id", sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"),
            nullable=False,
        ),
        sa.CheckConstraint("direction IN ('overload', 'understimulus', 'energy')", name="ck_load_watch_direction"),
        sa.CheckConstraint("status IN ('open', 'answered')", name="ck_load_watch_status"),
        sa.CheckConstraint(
            "verdict IS NULL OR verdict IN ('stands', 'deload', 'add_load', 'talk', 'refer', 'block', 'season')",
            name="ck_load_watch_verdict",
        ),
        sa.CheckConstraint(
            "(status = 'answered') = (verdict IS NOT NULL AND verdict_note IS NOT NULL AND answered_at IS NOT NULL)",
            name="ck_load_watch_answered",
        ),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_load_watch_flags_trend_key"), "load_watch_flags", ["trend_key"], unique=False)
    op.create_index(op.f("ix_load_watch_flags_status"), "load_watch_flags", ["status"], unique=False)
    op.create_index(op.f("ix_load_watch_flags_athlete_id"), "load_watch_flags", ["athlete_id"], unique=False)

    # RLS: the tenant policy of the rest of the athlete-scoped store. The traen role
    # owns the tables, so FORCE is required; db/session.py stamps app.athlete_id.
    for table in _SCOPED_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
            "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
        )


def downgrade() -> None:
    for table in _SCOPED_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.drop_index(op.f("ix_load_watch_flags_athlete_id"), table_name="load_watch_flags")
    op.drop_index(op.f("ix_load_watch_flags_status"), table_name="load_watch_flags")
    op.drop_index(op.f("ix_load_watch_flags_trend_key"), table_name="load_watch_flags")
    op.drop_table("load_watch_flags")
