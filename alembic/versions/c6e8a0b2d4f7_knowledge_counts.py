"""knowledge_counts — the agent design's G8 (one record of beliefs, with weekly counts)

- ``knowledge_counts`` (athlete-scoped, RLS + FORCE): one row per athlete-local ISO week
  of counts — active items per kind, the share past their check date, duplicates, the
  prose that does not yet hold to "beliefs live only in claims", and each agent's
  standing context (``traen.db.routine_models.KnowledgeCount``). Numbers and ids only.
- ``routine_runs.context_chars``: the size of what a run started from (system prompt,
  kickoff, tool schemas), the standing context the counts read.
- ``github_reports.kind`` admits ``counts``: the athlete's one standing counts issue,
  a week per comment, rides the G4 ledger.

Stacked on the current head (never an edit of an existing migration: every migration on
``main`` has already run against production). A new table, a new nullable column and a
widened CHECK: no rows change.

Revision ID: c6e8a0b2d4f7
Revises: b4d6f8a0c2e5
Create Date: 2026-09-27
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "c6e8a0b2d4f7"
down_revision: str | None = "b4d6f8a0c2e5"
branch_labels: str | None = None
depends_on: str | None = None

_SCOPED_TABLES = ("knowledge_counts",)


def upgrade() -> None:
    op.create_table(
        "knowledge_counts",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("week", sa.Date(), nullable=False),
        sa.Column("counts", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("taken_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("posted_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column(
            "athlete_id", sa.Uuid(),
            server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False,
        ),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("athlete_id", "week", name="uq_knowledge_counts_week"),
    )
    op.create_index(op.f("ix_knowledge_counts_athlete_id"), "knowledge_counts", ["athlete_id"], unique=False)
    op.add_column("routine_runs", sa.Column("context_chars", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.drop_constraint("ck_github_report_kind", "github_reports", type_="check")
    op.create_check_constraint("ck_github_report_kind", "github_reports", "kind IN ('run', 'obligation', 'counts')")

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
    op.drop_constraint("ck_github_report_kind", "github_reports", type_="check")
    op.create_check_constraint("ck_github_report_kind", "github_reports", "kind IN ('run', 'obligation')")
    op.drop_column("routine_runs", "context_chars")
    op.drop_index(op.f("ix_knowledge_counts_athlete_id"), table_name="knowledge_counts")
    op.drop_table("knowledge_counts")
