"""add the routine run trace columns

Revision ID: d1f7a4c8e502
Revises: c9e4f1a7b230
Create Date: 2026-07-27

`routine_runs` recorded what a run cost but nothing about where the cost went. A
weekly that spends $4 over 34 turns and 21 minutes was a single number with no way
to tell deep work from a retry loop — and when a run blew its wall clock, the
record said only that it had, never which tool it was sitting in.

Adds the trace: the per-tool round-trip timeline, the call count, local and
SDK-reported durations, the stop reason, and the SDK session id.

`session_id` is the join key to `llm_cost_events`, which already holds this run's
input/output/cache token split — the counts are deliberately NOT duplicated here.

All nullable (or defaulted), so historical rows stay valid and read as "no trace
captured" rather than as zeroes that would look like a run doing no work.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d1f7a4c8e502"
down_revision: Union[str, Sequence[str], None] = "c9e4f1a7b230"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("routine_runs", sa.Column("session_id", sa.Text(), nullable=True))
    # server_default so the existing rows get 0 rather than NULL on a NOT NULL
    # column; the ORM sets it explicitly on every new row.
    op.add_column(
        "routine_runs",
        sa.Column("num_tool_calls", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("routine_runs", sa.Column("duration_ms", sa.Integer(), nullable=True))
    op.add_column("routine_runs", sa.Column("sdk_duration_ms", sa.Integer(), nullable=True))
    op.add_column("routine_runs", sa.Column("api_duration_ms", sa.Integer(), nullable=True))
    op.add_column("routine_runs", sa.Column("stop_reason", sa.Text(), nullable=True))
    op.add_column(
        "routine_runs",
        sa.Column("tool_timeline", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    # routine_runs already carries its RLS policy from the table's own migration;
    # added columns inherit it, so there is nothing to re-grant here.


def downgrade() -> None:
    for col in (
        "tool_timeline",
        "stop_reason",
        "api_duration_ms",
        "sdk_duration_ms",
        "duration_ms",
        "num_tool_calls",
        "session_id",
    ):
        op.drop_column("routine_runs", col)
