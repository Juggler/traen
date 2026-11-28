"""routine_signals.availability_change — the declared span, not a scraped date

Adds one nullable JSONB column to the (LIVE) ``routine_signals`` table:
``availability_change``, holding the span a producer DECLARES the athlete's
availability changes over (``AvailabilityChange``, JSON mode). Issue #269: the
evidence plan read every ISO date out of a signal's prose ``reason`` and treated
each as a span with no ``availability_windows`` entry, so race dates and
threshold-test dates became availability gaps for the strategy rung to explain.

Nullable with no server default, and NOT backfilled from ``reason``: a text
backfill would be the same defect the column exists to remove. NULL means "this
signal declares no availability change", which is true of every existing row —
reading their prose as a declaration was the defect, not the record. Existing
rows are unconsumed at most until the next successful target run, and the signal
itself still reaches that run's kickoff verbatim.

No RLS change — ``routine_signals`` already carries its tenant-isolation policy
and it covers every column.

Stacked on the current head (never edit a migration already on ``main``; the
routine_signals table has long since run against production). Re-pointed once,
before this branch merged, from ``c1f70b3d8a52`` onto ``e2b6d4f80c17`` — a
parallel branch landed on the same parent while this one was in review. That is
the one case repointing is right: this file has never been on ``main`` and has
never run against production, so a merge node would fork the graph for nothing.

Revision ID: d4b1e8f70c39
Revises: e2b6d4f80c17
Create Date: 2026-09-06 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d4b1e8f70c39"
down_revision: Union[str, Sequence[str], None] = "e2b6d4f80c17"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "routine_signals",
        sa.Column("availability_change", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("routine_signals", "availability_change")
