"""users: last_seen_at + routines_paused_at — the per-athlete routine pause

Revision ID: e1f8c4b26a95
Revises: a9c2e4f7b1d3
Create Date: 2026-08-30

Two engagement/pause columns on the unscoped ``users`` registry (no RLS there —
it is operator-scoped, like ``athletes``), read by the routine runner's pause
gate (``traen/routine/gate.py::pause_reason``) before any tokens are spent:

- ``last_seen_at`` — when this person last actually used the app. NOT NULL with
  ``server_default now()``: the ALTER backfills every existing row to migration
  time, so nobody is idle-paused on deploy day — every provisioned user gets the
  full ``routine_autopause_days`` window from here, and a genuinely dormant
  account pauses only once that window truly passes without a visit.
- ``routines_paused_at`` — the explicit pause (dashboard toggle /
  ``traen users pause``); NULL means not manually paused. The idle auto-pause is
  derived from ``last_seen_at`` at run time, deliberately never stored.

No privilege work: the runtime role owns these tables (see 7c2248b3a2ab — FORCE
RLS exists precisely because of that), so it can already UPDATE ``users``.
"""

from __future__ import annotations

import sqlalchemy as sa

import traen.db.base
from alembic import op

revision = "e1f8c4b26a95"
down_revision = "a9c2e4f7b1d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "last_seen_at",
            traen.db.base.UTCDateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.add_column(
        "users",
        sa.Column("routines_paused_at", traen.db.base.UTCDateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "routines_paused_at")
    op.drop_column("users", "last_seen_at")
