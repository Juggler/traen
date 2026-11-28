"""decisions.staged — the agent design's G18 (the chat within limits)

- ``decisions.staged``: the change the coach chat staged on a card for the athlete to
  confirm (card 11) — a ``set_macro``, ``add_routine_directive`` or
  ``remove_routine_directive`` call as it was made (``traen.schemas.cards.StagedChange``
  in JSON mode). It is applied only when the athlete taps Confirm. Nullable: every
  ordinary decision carries none.
- ``ck_decisions_staged_shape``: a staged card is a goal-layer ``ask`` — it never
  carries a default or an expiry, so it never lands by a clock.

The table already has RLS and FORCE; a column needs no policy. Stacked on the current
head (never an edit of an existing migration: every migration on ``main`` has already
run against production). No row changes.

Revision ID: c2e4a6b8d0f1
Revises: a1c3e5f7b9d2
Create Date: 2026-09-28
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c2e4a6b8d0f1"
down_revision: str | None = "a1c3e5f7b9d2"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("decisions", sa.Column("staged", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.create_check_constraint(
        "ck_decisions_staged_shape", "decisions", "staged IS NULL OR (layer = 'goal' AND mode = 'ask')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_decisions_staged_shape", "decisions", type_="check")
    op.drop_column("decisions", "staged")
