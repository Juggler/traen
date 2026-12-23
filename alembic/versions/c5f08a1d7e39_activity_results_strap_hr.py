"""activity_results takes strap_hr: what a run's chest strap measured of its heart rate (D309)

One nullable JSON column. No row is touched: every stored run stands as "the recording was not asked", until a
retransform reads its file again. What it holds: ``traen/schemas/strap_hr.py``.

The first statement bounds the lock this takes: after five seconds the upgrade fails instead of queueing readers behind
it, and the deploy can be run again.

Revision ID: c5f08a1d7e39
Revises: e41b7c9d2a60
Create Date: 2026-12-23
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "c5f08a1d7e39"
down_revision = "e41b7c9d2a60"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("activity_results", sa.Column("strap_hr", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Derived from the recording, so nothing the athlete gave goes with it."""
    op.drop_column("activity_results", "strap_hr")
