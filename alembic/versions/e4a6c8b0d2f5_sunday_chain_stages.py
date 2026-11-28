"""sunday_chain_stages — the agent design's G10 (the Sunday chain and its stage outcomes)

- ``sunday_chain_stages`` (athlete-scoped, RLS + FORCE): one row per athlete, Sunday
  (``anchor``) and stage of the Sunday chain — the weekly review, groom, the block,
  strategy and the weekly author — with the outcome it ended in (``pending`` until it
  does): completed, not due, awaiting the athlete, failed with fallback, or blocking
  (``traen.db.routine_models.SundayChainStage``, ``traen.routine.chain``).

Stacked on the current head (never an edit of an existing migration: every migration on
``main`` has already run against production). A new table: no rows change.

Revision ID: e4a6c8b0d2f5
Revises: d2f4b6a8c0e3
Create Date: 2026-09-27
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "e4a6c8b0d2f5"
down_revision: str | None = "d2f4b6a8c0e3"
branch_labels: str | None = None
depends_on: str | None = None

_SCOPED_TABLES = ("sunday_chain_stages",)
_OUTCOMES = ("pending", "completed", "not_due", "awaiting_athlete", "failed_with_fallback", "blocking")


def upgrade() -> None:
    op.create_table(
        "sunday_chain_stages",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("anchor", sa.Date(), nullable=False),
        sa.Column("stage", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.Text(), server_default="pending", nullable=False),
        sa.Column("run_key", sa.Text(), nullable=True),
        sa.Column("run_ids", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("decision_ids", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("flags", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("ended_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column(
            "athlete_id", sa.Uuid(),
            server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False,
        ),
        sa.CheckConstraint(
            "outcome IN (" + ", ".join(f"'{o}'" for o in _OUTCOMES) + ")", name="ck_sunday_chain_stage_outcome",
        ),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("athlete_id", "anchor", "stage", name="uq_sunday_chain_stage"),
    )
    op.create_index(op.f("ix_sunday_chain_stages_anchor"), "sunday_chain_stages", ["anchor"], unique=False)
    op.create_index(op.f("ix_sunday_chain_stages_athlete_id"), "sunday_chain_stages", ["athlete_id"], unique=False)

    # RLS: the tenant policy of the rest of the athlete-scoped store. The traen role
    # owns the table, so FORCE is required; db/session.py stamps app.athlete_id.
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
    op.drop_index(op.f("ix_sunday_chain_stages_athlete_id"), table_name="sunday_chain_stages")
    op.drop_index(op.f("ix_sunday_chain_stages_anchor"), table_name="sunday_chain_stages")
    op.drop_table("sunday_chain_stages")
