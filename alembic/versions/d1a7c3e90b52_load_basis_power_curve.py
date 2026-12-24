"""load_basis takes power_curve: a ride costed on the FTP its power curve settled for the day (D311)

One new enum value. No row is touched. It ships in a release of its own, before the code that writes it: an image that
does not know the value cannot read a row that holds it, and the web is the last to get the new one.

The first statement bounds the lock this takes: after five seconds the upgrade fails instead of queueing readers behind
it, and the deploy can be run again.

Revision ID: d1a7c3e90b52
Revises: c5f08a1d7e39
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op

revision = "d1a7c3e90b52"
down_revision = "c5f08a1d7e39"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("ALTER TYPE load_basis ADD VALUE IF NOT EXISTS 'POWER_CURVE' AFTER 'POWER'")


def downgrade() -> None:
    """Postgres drops no enum value; an unused one harms nothing."""
