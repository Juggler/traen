"""routine_runs.subject_key — which activity a session run assessed (#323)

Revision ID: a5c1e9d3b7f2
Revises: 7e2f9c4b1a63
Create Date: 2026-09-14

The session rung (epic #318, #323) is the first routine whose subject is ONE
activity rather than the athlete: one ``routine_runs`` row per activity assessed,
several per athlete per pass. Every other rung's subject is implied by the athlete
scope, so the table never needed to say what a run was about; a session run that
cannot name its activity is a run the gate cannot count attempts for (the
per-activity backoff), the harness cannot join to the assessment it wrote, and an
operator cannot tell from another.

Nullable: every other rung leaves it NULL, and every row written before this
revision is NULL — "the athlete" was the subject, and that is still true. Indexed
because the gate reads it per activity per pass. The value is the activity's
durable ``activity_key`` (``raw_activities.provider_activity_id``), never the
result row's id, for the reason every per-activity record keys on the raw row.

Stacked on the current head (never an edit of an existing migration: every
migration on ``main`` has already run against production).
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "a5c1e9d3b7f2"
down_revision: str | None = "7e2f9c4b1a63"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("routine_runs", sa.Column("subject_key", sa.Text(), nullable=True))
    op.create_index(op.f("ix_routine_runs_subject_key"), "routine_runs", ["subject_key"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_routine_runs_subject_key"), table_name="routine_runs")
    op.drop_column("routine_runs", "subject_key")
