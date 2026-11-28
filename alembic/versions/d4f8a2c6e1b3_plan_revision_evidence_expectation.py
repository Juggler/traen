"""plan_revisions.evidence + plan_revisions.expectation — what a change rests on,
and what it expected to see next (#328)

Revision ID: d4f8a2c6e1b3
Revises: d7f3a9c2e5b1
Create Date: 2026-09-19

A daily adjustment recorded a prose ``reason``. Nothing recorded what it rested
on in a form the store could check, and nothing recorded what the coach
expected to see next if the reasoning was right — so nothing could notice when
it was wrong. Two nullable JSONB columns now ride on the revision the write
records: ``evidence``, a list of typed citations (the capability assessment's
context-evidence shape plus ``assessment`` and ``read``), the same list on every
row one write cuts; and ``expectation``, one prediction about one planned
session's own ``session_stats`` — on one row per write — which the session
assessment store scores when the analyst next assesses that session. NULL is
"the write stated nothing" (every historical row).

Stacked on the current head (never an edit of an existing migration: every
migration on ``main`` has already run against production).
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base  # for the UTCDateTime custom type used in column definitions
from alembic import op

revision: str = "d4f8a2c6e1b3"
down_revision: str | None = "d7f3a9c2e5b1"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "plan_revisions",
        sa.Column("evidence", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "plan_revisions",
        sa.Column("expectation", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("plan_revisions", "expectation")
    op.drop_column("plan_revisions", "evidence")
