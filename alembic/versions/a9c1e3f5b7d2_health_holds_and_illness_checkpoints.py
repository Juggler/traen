"""health_holds and the illness rung's checkpoints — the agent design's G12

- ``health_holds`` (athlete-scoped, RLS + FORCE): the interim state of an athlete's
  health report no health rung has decided yet — every session from the report's day
  held until the rung disposes its report (``traen.db.routine_models.HealthHold``).
- ``illness_episodes`` gains the illness rung's checkpoints: ``return_challenge_on``,
  ``challenge_outcome`` (clean | abnormal) with ``challenge_checked_on``, and
  ``relapse_watch_through``. All nullable; no row changes. (The injury rung's
  checkpoints are fields of the macro's injury record, a JSON document: no DDL.)

Stacked on the current head (never an edit of an existing migration: every migration on
``main`` has already run against production).

Revision ID: a9c1e3f5b7d2
Revises: f8b1d3e5a7c9
Create Date: 2026-09-27
"""

from __future__ import annotations

import sqlalchemy as sa

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "a9c1e3f5b7d2"
down_revision: str | None = "f8b1d3e5a7c9"
branch_labels: str | None = None
depends_on: str | None = None

_SCOPED_TABLES = ("health_holds",)


def upgrade() -> None:
    op.create_table(
        "health_holds",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("report_key", sa.Text(), nullable=False),
        sa.Column("rung", sa.Text(), nullable=False),
        sa.Column("held_from", sa.Date(), nullable=False),
        sa.Column("opened_by", sa.Text(), nullable=False),
        sa.Column("what", sa.Text(), nullable=False),
        sa.Column("obligation_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="open", nullable=False),
        sa.Column("opened_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("released_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("released_by", sa.Text(), nullable=True),
        sa.Column("release_note", sa.Text(), nullable=True),
        sa.Column(
            "athlete_id", sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"),
            nullable=False,
        ),
        sa.CheckConstraint("rung IN ('injury', 'illness')", name="ck_health_hold_rung"),
        sa.CheckConstraint("status IN ('open', 'released')", name="ck_health_hold_status"),
        sa.CheckConstraint("(status = 'released') = (released_at IS NOT NULL)", name="ck_health_hold_released_at"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("athlete_id", "report_key", "rung", name="uq_health_hold_report_rung"),
    )
    op.create_index(op.f("ix_health_holds_status"), "health_holds", ["status"], unique=False)
    op.create_index(op.f("ix_health_holds_athlete_id"), "health_holds", ["athlete_id"], unique=False)

    op.add_column("illness_episodes", sa.Column("return_challenge_on", sa.Date(), nullable=True))
    op.add_column("illness_episodes", sa.Column("challenge_outcome", sa.Text(), nullable=True))
    op.add_column("illness_episodes", sa.Column("challenge_checked_on", sa.Date(), nullable=True))
    op.add_column("illness_episodes", sa.Column("relapse_watch_through", sa.Date(), nullable=True))
    op.create_check_constraint(
        "ck_illness_challenge_outcome", "illness_episodes",
        "challenge_outcome IS NULL OR challenge_outcome IN ('clean', 'abnormal')",
    )
    op.create_check_constraint(
        "ck_illness_outcome_has_challenge", "illness_episodes",
        "challenge_outcome IS NULL OR return_challenge_on IS NOT NULL",
    )
    op.create_check_constraint(
        "ck_illness_outcome_checked_on", "illness_episodes",
        "(challenge_outcome IS NULL) = (challenge_checked_on IS NULL)",
    )

    # RLS: the tenant policy of the rest of the athlete-scoped store. The traen role
    # owns the tables, so FORCE is required; db/session.py stamps app.athlete_id.
    for table in _SCOPED_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
            "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
        )


def downgrade() -> None:
    for table in _SCOPED_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.drop_constraint("ck_illness_outcome_checked_on", "illness_episodes", type_="check")
    op.drop_constraint("ck_illness_outcome_has_challenge", "illness_episodes", type_="check")
    op.drop_constraint("ck_illness_challenge_outcome", "illness_episodes", type_="check")
    op.drop_column("illness_episodes", "relapse_watch_through")
    op.drop_column("illness_episodes", "challenge_checked_on")
    op.drop_column("illness_episodes", "challenge_outcome")
    op.drop_column("illness_episodes", "return_challenge_on")
    op.drop_index(op.f("ix_health_holds_athlete_id"), table_name="health_holds")
    op.drop_index(op.f("ix_health_holds_status"), table_name="health_holds")
    op.drop_table("health_holds")
