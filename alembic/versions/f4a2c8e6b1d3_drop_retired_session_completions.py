"""drop retired.session_completions and the retired schema (WP32 step 2, WORKLOG D57)

Migration ``a3d47e9c51b0`` (the 2026-07-10 outage repair) moved ``session_completions``, the
overlay of sessions the athlete marked done before 2026-07-10, out of ``public`` into a
``retired`` schema instead of dropping it, in case its rows were ever backfilled into manual
activities. Nothing has mapped, read or written it since, and the owner chose to drop it
("Yes, drop it", 2026-11-13). This migration drops the table, then the schema.

Where the rows are kept: the final dump of 2026-10-31, ``traen-neon-final-2026-10-31.dump``
(outside the repository; its ``MANIFEST.md`` records the table), sha256
``ca084e911e2e083dda51a3bb77d2b7d287d2120d9ecece04043857bac5fc7416``, holding the table's 3 rows
with content hash ``5a5e0360f9d21438dfa65fc065425cc4``. Production's copy is gone after this
upgrade: irreversible except from that dump.

No ``IF EXISTS``: every database built by the migrations as they stand has both objects,
because ``f359ee53810e`` creates ``public.session_completions`` and ``a3d47e9c51b0`` creates the
schema and moves the table into it (no later migration touches either), so a fresh database
from ``traen coach upgrade`` needs no guard. Only a database built while PR #11's in-place edit
was on ``main`` (July 2026, ``f359ee53810e`` then created no such table) has the schema without
the table; such a database fails here loudly, as does one with any other object in the schema
or depending on the table (neither drop cascades).

``downgrade`` recreates the schema and the EMPTY table exactly as ``a3d47e9c51b0`` left it, by
replaying its path: the table is created in ``public`` with ``f359ee53810e``'s columns,
constraints and tenant policy (RLS enabled and forced), so it gets the privileges the owner's
default privileges in ``public`` give a new table, as the original did, then moved into
``retired``. The rows come back only from the dump.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "f4a2c8e6b1d3"
down_revision: str | None = "b9d4e1f7a3c2"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute("DROP TABLE retired.session_completions")
    op.execute("DROP SCHEMA retired")


def downgrade() -> None:
    op.create_table(
        "session_completions",
        sa.Column(
            "athlete_id", sa.Uuid(),
            server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False,
        ),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("completed", sa.Boolean(), nullable=False),
        sa.Column("source", sa.Text(), server_default="athlete", nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("athlete_id", "session_id"),
    )
    op.execute("ALTER TABLE session_completions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE session_completions FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY session_completions_tenant_isolation ON session_completions "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )
    op.execute("CREATE SCHEMA retired")
    op.execute("ALTER TABLE public.session_completions SET SCHEMA retired")
