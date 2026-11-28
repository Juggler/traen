"""coaching_beliefs and belief_reviews — the agent design's G11 (the learning loop)

- ``coaching_beliefs`` (athlete-scoped, RLS + FORCE): groom's beliefs about how well
  the coaching works for this athlete, each on one digest topic with a stance, resting
  on at least two digest entries (``traen.db.learning_models.CoachingBelief``).
- ``belief_reviews`` (athlete-scoped, RLS + FORCE): the beliefs one groom run owes a
  disposition for, and the dispositions it recorded, keyed by the run's logical key
  (``traen.db.learning_models.BeliefReview``).

Stacked on the current head (never an edit of an existing migration: every migration on
``main`` has already run against production). Two new tables: no rows change.

Revision ID: f8b1d3e5a7c9
Revises: e4a6c8b0d2f5
Create Date: 2026-09-27
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "f8b1d3e5a7c9"
down_revision: str | None = "e4a6c8b0d2f5"
branch_labels: str | None = None
depends_on: str | None = None

_SCOPED_TABLES = ("coaching_beliefs", "belief_reviews")
_STATUSES = ("active", "superseded", "retired")
_STANCES = ("holds", "overshoots", "undershoots", "misses", "overridden")
_DISPOSITIONS = (
    "new", "confirmed", "revised_athlete_changed", "revised_earlier_wrong", "retired", "kept_low_evidence",
    "unchanged",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def _athlete_id() -> sa.Column:
    return sa.Column(
        "athlete_id", sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "coaching_beliefs",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("topic", sa.Text(), nullable=False),
        sa.Column("stance", sa.Text(), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("confounders", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("first_seen", sa.Date(), nullable=False),
        sa.Column("last_confirmed", sa.Date(), nullable=False),
        sa.Column("review_after", sa.Date(), nullable=False),
        sa.Column("revises", sa.Text(), nullable=True),
        sa.Column("revision_label", sa.Text(), nullable=True),
        sa.Column("superseded_by", sa.Text(), nullable=True),
        sa.Column("retired_reason", sa.Text(), nullable=True),
        sa.Column("author", sa.Text(), nullable=False),
        sa.Column("run_key", sa.Text(), nullable=True),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        _athlete_id(),
        sa.CheckConstraint(_in("status", _STATUSES), name="ck_coaching_belief_status"),
        sa.CheckConstraint(_in("stance", _STANCES), name="ck_coaching_belief_stance"),
        sa.CheckConstraint("char_length(statement) <= 280", name="ck_coaching_belief_statement_len"),
        sa.CheckConstraint(
            "revision_label IS NULL OR revision_label IN ('athlete_changed', 'earlier_wrong')",
            name="ck_coaching_belief_revision_label",
        ),
        sa.CheckConstraint("(revises IS NULL) = (revision_label IS NULL)", name="ck_coaching_belief_revision_labelled"),
        sa.CheckConstraint(
            "status <> 'retired' OR retired_reason IS NOT NULL", name="ck_coaching_belief_retired_reason",
        ),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_coaching_beliefs_topic", "coaching_beliefs", ["athlete_id", "topic"], unique=False)
    op.create_index(op.f("ix_coaching_beliefs_athlete_id"), "coaching_beliefs", ["athlete_id"], unique=False)

    op.create_table(
        "belief_reviews",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("run_key", sa.Text(), nullable=False),
        sa.Column("belief", sa.Text(), nullable=False),
        sa.Column("listed_because", sa.Text(), nullable=True),
        sa.Column("disposition", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("author", sa.Text(), nullable=True),
        sa.Column("recorded_on", sa.Date(), nullable=True),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("disposed_at", traen.db.base.UTCDateTime(), nullable=True),
        _athlete_id(),
        sa.CheckConstraint(
            "disposition IS NULL OR " + _in("disposition", _DISPOSITIONS), name="ck_belief_review_disposition",
        ),
        sa.CheckConstraint("disposition IS NULL OR note IS NOT NULL", name="ck_belief_review_note"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("athlete_id", "run_key", "belief", name="uq_belief_review_run_belief"),
    )
    op.create_index(op.f("ix_belief_reviews_run_key"), "belief_reviews", ["run_key"], unique=False)
    op.create_index(op.f("ix_belief_reviews_athlete_id"), "belief_reviews", ["athlete_id"], unique=False)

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
    op.drop_index(op.f("ix_belief_reviews_athlete_id"), table_name="belief_reviews")
    op.drop_index(op.f("ix_belief_reviews_run_key"), table_name="belief_reviews")
    op.drop_table("belief_reviews")
    op.drop_index(op.f("ix_coaching_beliefs_athlete_id"), table_name="coaching_beliefs")
    op.drop_index("ix_coaching_beliefs_topic", table_name="coaching_beliefs")
    op.drop_table("coaching_beliefs")
