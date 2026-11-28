"""activity_results.hr_load_score — a run's HR-based load beside its pace-first load

Session stimulus W3b (decision D3): executed run load becomes pace-first, HR second.
The HR-based figure is kept beside the pace load as the session's internal load, and
``traen.analytics.load_basis.run_load_gap`` reads the two against each other. Nullable:
NULL for every sport but run, for a run without HR and an LTHR, and for every row
transformed before this landed. ``traen db retransform`` fills it from the stored raw
payloads and FIT bytes; nothing is backfilled here.

The table already has RLS and FORCE; a column needs no policy. Stacked on the current
head (never an edit of an existing migration: every migration on ``main`` has already
run against production). No row changes.

Revision ID: b7d3f9a2c4e6
Revises: c2e4a6b8d0f1
Create Date: 2026-09-29
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "b7d3f9a2c4e6"
down_revision: str | None = "c2e4a6b8d0f1"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("activity_results", sa.Column("hr_load_score", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("activity_results", "hr_load_score")
