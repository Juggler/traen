"""routine_runs.parent_run_id + routine_runs.slot — the pipeline weekly's ledger (#309)

Revision ID: e1f5a9c3d7b2
Revises: c9d3e7f2a1b4
Create Date: 2026-09-19

The pipeline weekly (``ROUTINE_WEEKLY_PIPELINE=1``) runs one Sunday review as
several runs: the head coach's REVIEW, its PLAN (the week's skeleton), one
SPECIALIST per W+1 session slot, and its CONFIRM. Each is its own
``routine_runs`` row under ``routine='weekly'`` — the pipeline IS the weekly,
and every reader that asks "did a weekly run cover this" keeps its answer —
and the two columns here are what make the rows a ledger rather than a pile:

- ``parent_run_id`` names the REVIEW run every later stage belongs to, so one
  pipeline is one ``WHERE parent_run_id = …``. NULL on the review row itself,
  on every monolith weekly, on every other rung, and on every row written
  before this revision.
- ``slot`` says what the stage was about: ``review``, ``plan``, ``confirm``, or
  the durable session id (``s_…``) of the ONE W+1 slot a specialist run was
  allowed to write. Which slots are expanded, by which run, in what state is
  read off this column and the row's ``ok`` — the recovery boundary the
  confirm stage works from. NULL means the row is not a pipeline stage.

Nullable, indexed on the parent (the ledger is read per pipeline). Stacked on
the current head (never an edit of an existing migration: every migration on
``main`` has already run against production).
"""

from __future__ import annotations

import sqlalchemy as sa

import traen.db.base  # for the UTCDateTime custom type used in column definitions
from alembic import op

revision: str = "e1f5a9c3d7b2"
down_revision: str | None = "c9d3e7f2a1b4"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("routine_runs", sa.Column("parent_run_id", sa.Text(), nullable=True))
    op.add_column("routine_runs", sa.Column("slot", sa.Text(), nullable=True))
    op.create_index(op.f("ix_routine_runs_parent_run_id"), "routine_runs", ["parent_run_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_routine_runs_parent_run_id"), table_name="routine_runs")
    op.drop_column("routine_runs", "slot")
    op.drop_column("routine_runs", "parent_run_id")
