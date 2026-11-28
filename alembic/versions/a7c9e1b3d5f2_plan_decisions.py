"""plan_decisions + athlete_claims.premises — the agent design's G6 (premise tracking)

- ``plan_decisions`` (athlete-scoped, RLS + FORCE): one row per coaching decision about
  the plan — a week, a key session, a block or a macro change — with its purpose, the
  premises it rests on (each with the basis it had), its expected effect and its check
  date (``traen.db.coach_models.PlanDecision``). Superseded or retired, never deleted.
- ``athlete_claims.premises``: what a belief rests on beyond its evidence, ``[]`` for
  every existing row.

Stacked on the current head (never an edit of an existing migration: every migration on
``main`` has already run against production). A new table and a defaulted column: no
rows change.

Revision ID: a7c9e1b3d5f2
Revises: f3a5c7e9d1b2
Create Date: 2026-09-27
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "a7c9e1b3d5f2"
down_revision: str | None = "f3a5c7e9d1b2"
branch_labels: str | None = None
depends_on: str | None = None

_SCOPED_TABLES = ("plan_decisions",)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def upgrade() -> None:
    op.create_table(
        "plan_decisions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("level", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("owner", sa.Text(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("premises", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("expected_effect", sa.Text(), nullable=False),
        sa.Column("check_date", sa.Date(), nullable=False),
        sa.Column("status", sa.Text(), server_default="active", nullable=False),
        sa.Column("superseded_by", sa.Text(), nullable=True),
        sa.Column("retired_reason", sa.Text(), nullable=True),
        sa.Column("author", sa.Text(), nullable=False),
        sa.Column("run_id", sa.Text(), nullable=True),
        sa.Column("run_key", sa.Text(), nullable=True),
        sa.Column("recorded_on", sa.Date(), nullable=False),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column(
            "athlete_id", sa.Uuid(),
            server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False,
        ),
        sa.CheckConstraint(_in("level", ("week", "key_session", "block", "macro")), name="ck_plan_decision_level"),
        sa.CheckConstraint(_in("status", ("active", "superseded", "retired")), name="ck_plan_decision_status"),
        sa.CheckConstraint(
            "(status = 'superseded') = (superseded_by IS NOT NULL)", name="ck_plan_decision_superseded_has_successor",
        ),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_plan_decisions_athlete_id"), "plan_decisions", ["athlete_id"], unique=False)
    op.create_index("ix_plan_decisions_subject", "plan_decisions", ["athlete_id", "level", "subject"], unique=False)
    op.create_index("ix_plan_decisions_status", "plan_decisions", ["athlete_id", "status"], unique=False)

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

    op.add_column(
        "athlete_claims",
        sa.Column("premises", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("athlete_claims", "premises")
    for table in _SCOPED_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_plan_decisions_status", table_name="plan_decisions")
    op.drop_index("ix_plan_decisions_subject", table_name="plan_decisions")
    op.drop_index(op.f("ix_plan_decisions_athlete_id"), table_name="plan_decisions")
    op.drop_table("plan_decisions")
