"""athlete_inputs: one row per input the athlete makes in the app, the brief token's input mark (review item 2)

Additive only: one new table, no row of another changes, no backfill.

``athlete_inputs`` (``traen.db.interactions_models.AthleteInput``) holds, per input the athlete makes in the app
(a check-in answer, a session comment, a session report, an activity ticked, logged or taken back), its
``kind`` (``ck_athlete_input_kind``), the ``ref`` of what it was about (an id, never text) and ``at``. The
athlete's words and numbers stay in their own tables. Its count is the athlete-input mark the brief token
signs (``traen.app.mcp.brief_token``), so a plan write is refused after input its author's brief missed.
Nothing is backfilled: the mark starts at 0 for every athlete, and a token is signed with the count as it
stands when its brief is built.

The table carries the tenant policy of the rest of the store, forced, and NO data-version trigger: no page reads
it (``traen.pages.cache.UNREAD_TABLES``). ``traen_app`` gets its DML through the owner's default privileges, and
the grant step that runs after every upgrade takes its UPDATE, DELETE and TRUNCATE away
(``traen.db.readonly_grants.APPEND_ONLY_TABLES``), so the count only grows; the read-only role reads it.

The first statement bounds every lock this takes (only ``athletes``, by the foreign key): after five seconds
the upgrade fails instead of queueing every reader behind it, and the deploy can be run again.

**Downgrade** drops the table and its rows: they are the app's own record of when input landed, which the
inputs' own tables keep (``answers``, ``session_comments``, ``session_reports``, the manual activities),
not anything the athlete gave.

Revision ID: c4e8a1f6b2d9
Revises: 8f11c162d9eb
Create Date: 2026-11-29
"""

from __future__ import annotations

import sqlalchemy as sa

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "c4e8a1f6b2d9"
down_revision: str | None = "8f11c162d9eb"
branch_labels: str | None = None
depends_on: str | None = None

_TABLE = "athlete_inputs"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        _TABLE,
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("ref", sa.Text(), nullable=False),
        sa.Column("at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "athlete_id", sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"),
            nullable=False,
        ),
        sa.CheckConstraint("kind IN ('answer', 'comment', 'report', 'activity')", name="ck_athlete_input_kind"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_athlete_inputs_athlete_id"), _TABLE, ["athlete_id"], unique=False)
    op.create_index("ix_athlete_inputs_at", _TABLE, ["athlete_id", "at"], unique=False)
    # RLS: the tenant policy of the rest of the athlete-scoped store. The migrating role owns the table, so
    # FORCE is required; db/session.py stamps app.athlete_id. No data-version trigger: no page reads it.
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {_TABLE}_tenant_isolation ON {_TABLE} "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {_TABLE}_tenant_isolation ON {_TABLE}")
    op.drop_index("ix_athlete_inputs_at", table_name=_TABLE)
    op.drop_index(op.f("ix_athlete_inputs_athlete_id"), table_name=_TABLE)
    op.drop_table(_TABLE)
