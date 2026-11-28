"""plan_revisions.accepted_flags — the audit flags a write consciously accepted (#357)

Revision ID: c9d3e7f2a1b4
Revises: b7d2f4a1c9e6
Create Date: 2026-09-18

The weekly reads every ``plan_audit`` flag and must revise it or consciously
accept it, and nothing recorded the acceptance: the same ramp warning accepted
eight weeks running was visible only to someone reading eight journals. The
acceptance now rides on the revision the write records — a nullable JSONB list
of ``{code, scope, why}``, the same list on every row one write cuts. NULL is
"this write stated nothing" (every historical row, every daily tweak) and is
distinct from ``[]`` ("none accepted"); the audit reads the latest stated list
per week and counts consecutive weeks of the same acceptance.

Stacked on the current head (never an edit of an existing migration: every
migration on ``main`` has already run against production).
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base  # for the UTCDateTime custom type used in column definitions
from alembic import op

revision: str = "c9d3e7f2a1b4"
down_revision: str | None = "b7d2f4a1c9e6"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "plan_revisions",
        sa.Column(
            "accepted_flags",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("plan_revisions", "accepted_flags")
