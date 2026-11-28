"""obligations, routine_runs.missing_results, decisions.run_id — the agent design's G1

- ``obligations`` (athlete-scoped, RLS): one hand-off's lifecycle — the owner who
  must answer it, the deadline, and the ONE disposition recorded against it
  (``traen.db.routine_models.Obligation``). The hand-off's content stays where it
  was born; ``source_key`` names it and is unique per athlete, so minting is
  idempotent. No rows are copied in: an escalation signal, an implication or an
  answered decision still pending when this runs gets its obligation the first time
  a kickoff delivers it (``traen.interactions.obligations.ensure``).
- ``routine_runs.missing_results``: what a run's registry entry requires and the
  store did not hold when the run ended (card 12). NULL on every earlier row — not
  checked, never "complete".
- ``decisions.run_id``: the routine run that opened a decision, so a run's
  ``max_decisions_per_run`` is a count the store can take. NULL on every earlier row.

Stacked on the current head (never an edit of an existing migration: every
migration on ``main`` has already run against production).

Revision ID: b8d2e4f6a1c3
Revises: f7c2a9e4b1d3
Create Date: 2026-09-27
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "b8d2e4f6a1c3"
down_revision: str | None = "f7c2a9e4b1d3"
branch_labels: str | None = None
depends_on: str | None = None

_SCOPED_TABLES = ("obligations",)

# Mirrors traen.db.routine_models.OBLIGATION_DISPOSITIONS verbatim.
_DISPOSITIONS = ("keep", "revise", "supersede", "retire", "request_evidence", "defer", "pass_on")


def upgrade() -> None:
    op.create_table(
        "obligations",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("owner", sa.Text(), nullable=False),
        sa.Column("source_key", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("due_at", traen.db.base.UTCDateTime(), nullable=False),
        sa.Column("not_before", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("delivered_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("delivered_run_id", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default="open", nullable=False),
        sa.Column("disposition", sa.Text(), nullable=True),
        sa.Column("disposition_note", sa.Text(), nullable=True),
        sa.Column("disposed_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("disposed_by", sa.Text(), nullable=True),
        sa.Column("disposed_run_id", sa.Text(), nullable=True),
        sa.Column("next_trigger", sa.Date(), nullable=True),
        sa.Column("successor_id", sa.Text(), nullable=True),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "athlete_id", sa.Uuid(),
            server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False,
        ),
        sa.CheckConstraint("status IN ('open', 'disposed')", name="ck_obligation_status"),
        sa.CheckConstraint(
            "disposition IS NULL OR disposition IN (" + ", ".join(f"'{d}'" for d in _DISPOSITIONS) + ")",
            name="ck_obligation_disposition",
        ),
        sa.CheckConstraint("(status = 'open') = (disposition IS NULL)", name="ck_obligation_disposed_has_disposition"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("athlete_id", "source_key", name="uq_obligation_source"),
    )
    op.create_index(op.f("ix_obligations_athlete_id"), "obligations", ["athlete_id"], unique=False)
    op.create_index(op.f("ix_obligations_owner"), "obligations", ["owner"], unique=False)
    op.create_index(op.f("ix_obligations_status"), "obligations", ["status"], unique=False)

    # RLS: the tenant policy of the rest of the athlete-scoped store. The traen role
    # owns the table, so FORCE is required; db/session.py stamps app.athlete_id.
    for table in _SCOPED_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
            "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
        )

    op.add_column("routine_runs", sa.Column("missing_results", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("decisions", sa.Column("run_id", sa.Text(), nullable=True))
    op.create_index(op.f("ix_decisions_run_id"), "decisions", ["run_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_decisions_run_id"), table_name="decisions")
    op.drop_column("decisions", "run_id")
    op.drop_column("routine_runs", "missing_results")
    for table in _SCOPED_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.drop_index(op.f("ix_obligations_status"), table_name="obligations")
    op.drop_index(op.f("ix_obligations_owner"), table_name="obligations")
    op.drop_index(op.f("ix_obligations_athlete_id"), table_name="obligations")
    op.drop_table("obligations")
