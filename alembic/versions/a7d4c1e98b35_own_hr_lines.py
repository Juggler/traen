"""own_hr_lines: each athlete's own heart-rate line, one row (WORKLOG D307)

A new table, empty; nothing existing changes. What it holds is in ``traen/db/own_hr_models.py``. Athlete-scoped with
the tenant policy of the rest of the store (ENABLE + FORCE) and the page-version trigger (``traen.pages.cache``).

The first statement bounds every lock this takes: after five seconds the upgrade fails instead of queueing
readers behind it, and the deploy can be run again.

**Downgrade** drops the table with its rows: they are derived, and the next hourly sync above this revision fits them
again.

Revision ID: a7d4c1e98b35
Revises: d5e2b8c41a07
Create Date: 2026-12-23
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

import traen.db.base

revision = "a7d4c1e98b35"
down_revision = "d5e2b8c41a07"
branch_labels = None
depends_on = None

_TABLE = "own_hr_lines"
_TRIGGER = "bump_athlete_data_version"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        _TABLE,
        sa.Column("athlete_id", sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"),
                  nullable=False),
        sa.Column("fitted", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("fitted_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("athlete_id"),
    )
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {_TABLE}_tenant_isolation ON {_TABLE} "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )
    op.execute(
        f"CREATE CONSTRAINT TRIGGER {_TRIGGER} AFTER INSERT OR UPDATE OR DELETE ON {_TABLE} "
        f"DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION {_TRIGGER}('athlete_id')"
    )


def downgrade() -> None:
    op.drop_table(_TABLE)
