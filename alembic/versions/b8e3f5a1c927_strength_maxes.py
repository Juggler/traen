"""strength_maxes: the maxes the athlete types in on the Strength screen (WORKLOG D317)

A new table, empty; nothing existing changes. What it holds is in ``traen/db/strength_models.py``. Athlete-scoped with
the tenant policy of the rest of the store (ENABLE + FORCE) and the page-version trigger (``traen.pages.cache``): the
Strength screen and Stats read it.

The first statement bounds every lock this takes: after five seconds the upgrade fails instead of queueing
readers behind it, and the deploy can be run again.

**Downgrade** refuses while the table holds a row: a typed max is athlete data, and this table is the only place it is.

Revision ID: b8e3f5a1c927
Revises: d1a7c3e90b52
Create Date: 2026-12-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import traen.db.base

revision = "b8e3f5a1c927"
down_revision = "d1a7c3e90b52"
branch_labels = None
depends_on = None

_TABLE = "strength_maxes"
_TRIGGER = "bump_athlete_data_version"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        _TABLE,
        sa.Column("exercise_key", sa.Text(), nullable=False),
        sa.Column("reps", sa.SmallInteger(), nullable=False),
        sa.Column("load", sa.Float(), nullable=False),
        sa.Column("load_unit", sa.Text(), nullable=False),
        sa.Column("lifted_on", sa.Date(), nullable=False),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("withdrawn_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("athlete_id", sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"),
                  nullable=False),
        sa.CheckConstraint("reps BETWEEN 1 AND 5", name="ck_strength_max_reps"),
        sa.CheckConstraint("load BETWEEN 0.5 AND 1000", name="ck_strength_max_load"),
        sa.CheckConstraint("load_unit IN ('kg', 'lb')", name="ck_strength_max_unit"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_strength_maxes_athlete_id"), _TABLE, ["athlete_id"], unique=False)
    op.create_index("ix_strength_maxes_live", _TABLE, ["athlete_id", "lifted_on"], unique=False,
                    postgresql_where=sa.text("withdrawn_at IS NULL"))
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
            f"{_TABLE} holds {held} row(s) of athlete data with nowhere to go below this revision; "
            "export them first. Nothing was changed."
        )
    op.drop_table(_TABLE)
