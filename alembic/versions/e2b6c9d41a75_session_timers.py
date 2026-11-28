"""session_timers — the durable session stopwatch

Revision ID: e2b6c9d41a75
Revises: d1f7a4c8e502
Create Date: 2026-07-28

The dashboard's start button writes here rather than into browser state: the
athlete lifts for an hour with the phone locked in a bag, and a reload, a dead
connection, or a closed tab must not cost the start instant. Elapsed time is
derived server-side from ``started_at``, so a skewed device clock cannot invent
a duration either.

Natural key (athlete_id, session_id) — one timer per plan session; a restart
overwrites it. RLS scopes it like the rest of the interactive layer.
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e2b6c9d41a75"
down_revision: Union[str, Sequence[str], None] = "d1f7a4c8e502"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SCOPED_TABLES = ("session_timers",)


def upgrade() -> None:
    op.create_table(
        "session_timers",
        sa.Column(
            "athlete_id",
            sa.Uuid(),
            server_default=sa.text("current_setting('app.athlete_id')::uuid"),
            nullable=False,
        ),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("started_at", sa.Text(), nullable=False),
        sa.Column("ended_at", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("athlete_id", "session_id"),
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
    op.drop_table("session_timers")
