"""ai_estimates: what AI agents estimate of the athlete's curve and zones (WORKLOG D318)

A new table, empty; nothing existing changes. What it holds is in ``traen/db/estimate_models.py``. Athlete-scoped with
the tenant policy of the rest of the store (ENABLE + FORCE) and the page-version trigger (``traen.pages.cache``): Stats
reads it.

The first statement bounds every lock this takes: after five seconds the upgrade fails instead of queueing
readers behind it, and the deploy can be run again.

**Downgrade** refuses while the table holds a row: no sync brings an estimate back, and a week's cost a million tokens.

Revision ID: c4f7a2d9e618
Revises: b8e3f5a1c927
Create Date: 2026-12-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

import traen.db.base

revision = "c4f7a2d9e618"
down_revision = "b8e3f5a1c927"
branch_labels = None
depends_on = None

_TABLE = "ai_estimates"
_TRIGGER = "bump_athlete_data_version"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        _TABLE,
        sa.Column("sport", sa.Text(), nullable=False),
        sa.Column("estimated_on", sa.Date(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("curve", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("zones", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("athlete_id", sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"),
                  nullable=False),
        sa.CheckConstraint("sport IN ('bike', 'run')", name="ck_ai_estimate_sport"),
        sa.CheckConstraint("source ~ '^[a-z0-9-]{1,40}$'", name="ck_ai_estimate_source"),
        sa.CheckConstraint("char_length(evidence) BETWEEN 1 AND 600", name="ck_ai_estimate_evidence"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("athlete_id", "sport", "estimated_on", "source", name="uq_ai_estimates_one_a_day"),
    )
    op.create_index(op.f("ix_ai_estimates_athlete_id"), _TABLE, ["athlete_id"], unique=False)
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {_TABLE}_tenant_isolation ON {_TABLE} "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )
    op.execute(
        f"CREATE CONSTRAINT TRIGGER {_TRIGGER} AFTER INSERT OR UPDATE OR DELETE ON {_TABLE} "
        f"DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION {_TRIGGER}('athlete_id')"
    )


def downgrade() -> None:
    """FORCE hides every row from the owner, the role a downgrade runs as, so it is lifted first, in this same
    transaction: the count is of the whole table, and a refusal rolls the lift back."""
    op.execute(f"ALTER TABLE {_TABLE} NO FORCE ROW LEVEL SECURITY")
    held = op.get_bind().execute(sa.text(f"SELECT count(*) FROM {_TABLE}")).scalar_one()
    if held:
        raise RuntimeError(
            f"{_TABLE} holds {held} row(s) with nowhere to go below this revision; export them first. "
            "Nothing was changed."
        )
    op.drop_table(_TABLE)
