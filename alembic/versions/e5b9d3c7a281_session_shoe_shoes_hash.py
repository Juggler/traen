"""session_shoes.shoes_hash: the athlete's shoes a job pick was made from (WP45, PR 3)

When the athlete's set of active shoes changes (a shoe added, retired or brought back, its type or first-choice
mark changed), the shoe-pick sweep re-runs ``pick_shoe`` on the row the model already named, with no model call
(``traen.shoes.pick_job``). This column holds the fingerprint of the active shoes a job pick was made from, so
the sweep can see the change. One nullable column; NULL on the athlete's own picks. It holds no athlete-provided
data, so the downgrade drops it.

Revision ID: e5b9d3c7a281
Revises: d7f3b1a8c264
Create Date: 2026-11-17
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "e5b9d3c7a281"
down_revision: str | None = "d7f3b1a8c264"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("session_shoes", sa.Column("shoes_hash", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("session_shoes", "shoes_hash")
