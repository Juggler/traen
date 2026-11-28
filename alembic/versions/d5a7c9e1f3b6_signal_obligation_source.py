"""a signal carries another hand-off's obligation — the agent design's G1 follow-up

- ``routine_signals.obligation_source``: the source key of the obligation a signal
  carries when it is not the signal's own. The summons the runner mints from the
  session analyst's health implication resolves to that implication's obligation
  (``implication:<raw_activity_id>:<owner>:<kind>``), so one concern is one
  obligation for its owner rather than two. NULL on every earlier row and on every
  other signal: the signal's own obligation (``signal:<id>``), as before.

Stacked on the current head (never an edit of an existing migration: every
migration on ``main`` has already run against production). No row changes; the
table's RLS policies are the table's, so a new column needs none.

Revision ID: d5a7c9e1f3b6
Revises: c3e5a7f9b2d4
Create Date: 2026-09-27
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "d5a7c9e1f3b6"
down_revision: str | None = "c3e5a7f9b2d4"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("routine_signals", sa.Column("obligation_source", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("routine_signals", "obligation_source")
