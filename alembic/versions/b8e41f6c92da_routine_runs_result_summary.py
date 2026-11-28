"""routine_runs.result_summary — persist the operator-facing run summary

Revision ID: b8e41f6c92da
Revises: c3f9a1d7e2b4
Create Date: 2026-09-04

Every routine procedure ends with a ``SUMMARY (end of run, operator-facing)``
section, and the runner has always captured it: ``RunResult.result`` holds the
agent's final message. ``_record`` then dropped it, because this table had
nowhere to put it — so the summary was printed to whatever terminal or workflow
log invoked the run, and lost.

That gap has a cost, and the 2026-09-04 model move is what made it bite. Judging
whether a routine did GOOD work needs the one artifact that says what it decided:
what it found, what it changed, and — the part no other column can reconstruct —
**what it deliberately deferred**. `tool_timeline` shows a run made three writes;
only the summary distinguishes "there were three things to fix" from "there were
eleven and I deferred eight". The first Muse Spark groom run made 3 writes where
the previous gpt-5.6-terra run made 11, and the question of which of those two
sentences applied could not be answered from stored data at all.

Nullable and un-backfilled: no historical run's text survives anywhere to recover
it from, and a guessed summary would be worse than an honest NULL. Rows written
before this revision keep NULL forever, and every reader treats that as "not
recorded", never as "the run said nothing".
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "b8e41f6c92da"
down_revision: str | None = "c3f9a1d7e2b4"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("routine_runs", sa.Column("result_summary", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("routine_runs", "result_summary")
