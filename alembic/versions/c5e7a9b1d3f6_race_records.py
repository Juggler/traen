"""race_records — the agent design's G16 (the race rung)

- ``race_records`` (athlete-scoped, RLS + FORCE): the race rung's race-week check, race
  plan and debrief for one goal race, each a revision (``traen.db.routine_models.RaceRecord``).
  No row of any other table changes.

Stacked on the current head (never an edit of an existing migration: every migration on
``main`` has already run against production).

Revision ID: c5e7a9b1d3f6
Revises: b3d5f7a9c1e4
Create Date: 2026-09-28
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "c5e7a9b1d3f6"
down_revision: str | None = "b3d5f7a9c1e4"
branch_labels: str | None = None
depends_on: str | None = None

_SCOPED_TABLES = ("race_records",)


def upgrade() -> None:
    op.create_table(
        "race_records",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("race_id", sa.Text(), nullable=False),
        sa.Column("race_name", sa.Text(), nullable=False),
        sa.Column("race_date", sa.Date(), nullable=False),
        sa.Column("priority", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("body", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("author", sa.Text(), nullable=False),
        sa.Column("run_id", sa.Text(), nullable=True),
        sa.Column("run_key", sa.Text(), nullable=True),
        sa.Column("superseded_by", sa.Text(), nullable=True),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column(
            "athlete_id", sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"),
            nullable=False,
        ),
        sa.CheckConstraint("kind IN ('week_check', 'plan', 'debrief')", name="ck_race_record_kind"),
        sa.CheckConstraint("priority IN ('A', 'B', 'C')", name="ck_race_record_priority"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_race_records_race_id"), "race_records", ["race_id"], unique=False)
    op.create_index(op.f("ix_race_records_athlete_id"), "race_records", ["athlete_id"], unique=False)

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
    op.drop_index(op.f("ix_race_records_athlete_id"), table_name="race_records")
    op.drop_index(op.f("ix_race_records_race_id"), table_name="race_records")
    op.drop_table("race_records")
