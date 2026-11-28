"""plan_decisions.progression — the agent design's G17 (the daily can progress)

- ``plan_decisions.progression``: a key session's progression policy (card 10) — the
  week's readiness rules that step it up and down, or "no upward step" with the reason
  for a test, a taper or rehab (``traen.schemas.premises.ProgressionPolicy`` in JSON
  mode). Nullable: every other level carries none, and a key-session decision recorded
  before G17 stays as it was decided (nothing is back-filled; the next restatement
  carries one).

The table already has RLS and FORCE (G6's migration); a column needs no policy.
Stacked on the current head (never an edit of an existing migration: every migration on
``main`` has already run against production). No row changes.

Revision ID: a1c3e5f7b9d2
Revises: e7a9c1d3f5b8
Create Date: 2026-09-28
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a1c3e5f7b9d2"
down_revision: str | None = "e7a9c1d3f5b8"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("plan_decisions", sa.Column("progression", postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column("plan_decisions", "progression")
