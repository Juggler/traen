"""every routine effect carries its run's key — the agent design's G3 (safe retries)

- ``routine_runs.run_key`` / ``anchor`` / ``obligation_ids``: the logical run an attempt
  belongs to (``<routine>:<anchor>``, ``session:<activity_key>``, ``#<n>`` for a later
  logical run of the same day, or the unfinished run it resumes), the athlete-local day
  it was for, and the obligations its kickoff handed it.
- ``plan_revisions.run_id`` / ``run_key``, ``email_log.run_id`` / ``run_key`` and
  ``decisions.run_key``: each effect names the attempt that wrote it and the logical run
  it belongs to, so a retry finds what an earlier attempt saved and does only the rest.
- ``uq_email_log_run_key``: one message per logical run, held in Postgres.

Stacked on the current head (never an edit of an existing migration: every migration on
``main`` has already run against production). No row changes: every earlier row keeps
NULL, which means "not written by a keyed run". The tables' RLS policies are the
tables', so new columns need none.

Revision ID: e2f4a6c8b0d1
Revises: d5a7c9e1f3b6
Create Date: 2026-09-27
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e2f4a6c8b0d1"
down_revision: str | None = "d5a7c9e1f3b6"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("routine_runs", sa.Column("run_key", sa.Text(), nullable=True))
    op.add_column("routine_runs", sa.Column("anchor", sa.Date(), nullable=True))
    op.add_column("routine_runs", sa.Column("obligation_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.create_index(op.f("ix_routine_runs_run_key"), "routine_runs", ["run_key"])

    op.add_column("plan_revisions", sa.Column("run_id", sa.Text(), nullable=True))
    op.add_column("plan_revisions", sa.Column("run_key", sa.Text(), nullable=True))
    op.create_index(op.f("ix_plan_revisions_run_key"), "plan_revisions", ["run_key"])

    op.add_column("email_log", sa.Column("run_id", sa.Text(), nullable=True))
    op.add_column("email_log", sa.Column("run_key", sa.Text(), nullable=True))
    op.create_index(
        "uq_email_log_run_key", "email_log", ["athlete_id", "run_key"], unique=True,
        postgresql_where=sa.text("run_key IS NOT NULL"),
    )

    op.add_column("decisions", sa.Column("run_key", sa.Text(), nullable=True))
    op.create_index(op.f("ix_decisions_run_key"), "decisions", ["run_key"])


def downgrade() -> None:
    op.drop_index(op.f("ix_decisions_run_key"), table_name="decisions")
    op.drop_column("decisions", "run_key")
    op.drop_index("uq_email_log_run_key", table_name="email_log")
    op.drop_column("email_log", "run_key")
    op.drop_column("email_log", "run_id")
    op.drop_index(op.f("ix_plan_revisions_run_key"), table_name="plan_revisions")
    op.drop_column("plan_revisions", "run_key")
    op.drop_column("plan_revisions", "run_id")
    op.drop_index(op.f("ix_routine_runs_run_key"), table_name="routine_runs")
    op.drop_column("routine_runs", "obligation_ids")
    op.drop_column("routine_runs", "anchor")
    op.drop_column("routine_runs", "run_key")
