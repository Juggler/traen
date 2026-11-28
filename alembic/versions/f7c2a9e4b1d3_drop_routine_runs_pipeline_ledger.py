"""drop routine_runs.parent_run_id + routine_runs.slot — the pipeline weekly was rejected (#310)

Revision ID: f7c2a9e4b1d3
Revises: 7e9861b0fdbb
Create Date: 2026-09-26

``e1f5a9c3d7b2`` added the pipeline weekly's ledger (#309): ``parent_run_id``
named the REVIEW run every later stage belonged to, and ``slot`` said what the
stage was about. The pipeline ran only behind ``ROUTINE_WEEKLY_PIPELINE=1``,
which was never set for an athlete, and its pre-registered A/B
(``wiki/history/evals/2026-09-26-weekly-pipeline-ab.md``) printed REJECT —
executed by deleting the pipeline, so nothing reads or writes either column.
Production held no value in either (0 of 286 runs, read-only, 2026-09-26).

The downgrade restores the columns and the index under its original name, not
their values (the ``c3f9a1d7e2b4`` precedent): the migration tests downgrade below
``e1f5a9c3d7b2``, whose own downgrade drops that index by name.

Stacked on the current head (never an edit of an existing migration: every
migration on ``main`` has already run against production).
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "f7c2a9e4b1d3"
down_revision: str | None = "7e9861b0fdbb"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.drop_index(op.f("ix_routine_runs_parent_run_id"), table_name="routine_runs")
    op.drop_column("routine_runs", "slot")
    op.drop_column("routine_runs", "parent_run_id")


def downgrade() -> None:
    op.add_column("routine_runs", sa.Column("parent_run_id", sa.Text(), nullable=True))
    op.add_column("routine_runs", sa.Column("slot", sa.Text(), nullable=True))
    op.create_index(op.f("ix_routine_runs_parent_run_id"), "routine_runs", ["parent_run_id"], unique=False)
