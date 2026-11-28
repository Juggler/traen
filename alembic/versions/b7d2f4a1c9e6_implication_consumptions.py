"""session_assessment_implication_consumptions — which implications an owner consumed (#324)

Revision ID: b7d2f4a1c9e6
Revises: a5c1e9d3b7f2
Create Date: 2026-09-14

The session rung (#323) writes typed implications addressed to an OWNER routine
(daily / weekly / block / groom / strategy / injury / illness). The consumers
task (#324) delivers each rung's unconsumed implications in its kickoff, code-
injected like decisions and signals, and consumes them on success like signals.
Consumption needs a durable marker that survives a restart and never double-
delivers, and the record itself is append-only and never updated — so the
marker is a separate athlete-scoped table: one row per (revision, implication
index), the owner and kind copied for the restatement dedupe, and the run that
consumed it. The FK cascades with the revision (a deleted self-report takes its
assessments and their markers).

RLS in the ``session_assessments`` shape: the traen role owns the table, so
FORCE is required; db/session.py stamps app.athlete_id per transaction.

Stacked on the current head (never an edit of an existing migration: every
migration on ``main`` has already run against production).
"""

from __future__ import annotations

import sqlalchemy as sa

import traen.db.base  # for the UTCDateTime custom type used in column definitions
from alembic import op

revision: str = "b7d2f4a1c9e6"
down_revision: str | None = "a5c1e9d3b7f2"
branch_labels: str | None = None
depends_on: str | None = None

_SCOPED_TABLES = ("session_assessment_implication_consumptions",)


def upgrade() -> None:
    op.create_table(
        "session_assessment_implication_consumptions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_assessment_id", sa.Uuid(), nullable=False),
        sa.Column("implication_index", sa.Integer(), nullable=False),
        sa.Column("owner", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("run_id", sa.Text(), nullable=False),
        sa.Column(
            "consumed_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "athlete_id", sa.Uuid(),
            server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False,
        ),
        sa.CheckConstraint("implication_index >= 0", name="ck_implication_consumption_index"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["session_assessment_id"], ["session_assessments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "athlete_id", "session_assessment_id", "implication_index", name="uq_implication_consumption_once"
        ),
    )
    op.create_index(
        op.f("ix_session_assessment_implication_consumptions_athlete_id"),
        "session_assessment_implication_consumptions", ["athlete_id"], unique=False,
    )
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
    op.drop_index(
        op.f("ix_session_assessment_implication_consumptions_athlete_id"),
        table_name="session_assessment_implication_consumptions",
    )
    op.drop_table("session_assessment_implication_consumptions")
