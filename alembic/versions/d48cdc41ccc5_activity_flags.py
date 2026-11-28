"""activity_flags: the athlete's word that a recording is a glitch (WP11, WORKLOG D31)

A run recorded without GPS set records from its wrist-estimated speed, and the curve's plausibility filter
let it through. Deleting the activity would break the never-delete rule, and a resync could bring a Garmin
row back, so the athlete's flag is kept in a table of its own (``traen.db.models.ActivityFlag``), and every
transform of a flagged activity marks it ``athlete_flagged``, one of ``BLOCKING_ANOMALIES``.

- ``activity_flags`` (athlete-scoped, RLS + FORCE). Keyed to the provider's activity, with no foreign key
  to the raw, which a resync can drop and bring back. Never deleted: unflagging stamps ``unflagged_at``.
- ``uq_activity_flag_live``: at most one live flag per activity.
- ``ck_activity_flag_reason``: a flag says why.

A new table, so no row changes. ``traen_app`` gets its DML through the owner's default privileges;
``claude_readonly`` reads it once ``scripts/prod_readonly_role.sql`` is run again, by hand.

Revision ID: d48cdc41ccc5
Revises: a8c3e1f7d2b4
Create Date: 2026-11-02
"""

from __future__ import annotations

import sqlalchemy as sa

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "d48cdc41ccc5"
down_revision: str | None = "a8c3e1f7d2b4"
branch_labels: str | None = None
depends_on: str | None = None

_TABLE = "activity_flags"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("provider", sa.String(length=50), nullable=False),
        sa.Column("provider_activity_id", sa.String(length=255), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("flagged_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("unflagged_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "athlete_id", sa.Uuid(),
            server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False,
        ),
        sa.CheckConstraint("reason ~ '[^[:space:]]'", name="ck_activity_flag_reason"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_activity_flags_athlete_id"), _TABLE, ["athlete_id"], unique=False)
    op.create_index(
        "uq_activity_flag_live", _TABLE, ["athlete_id", "provider", "provider_activity_id"],
        unique=True, postgresql_where=sa.text("unflagged_at IS NULL"),
    )

    # RLS: the tenant policy of the rest of the athlete-scoped store. The migrating role owns
    # the table, so FORCE is required; db/session.py stamps app.athlete_id.
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {_TABLE}_tenant_isolation ON {_TABLE} "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )


def downgrade() -> None:
    """Refuses while a row exists: the rows are athlete data, and this table is the only place they are.

    FORCE hides every row from the owner, the role a downgrade runs as, and with no athlete in scope its
    policy raises on the unset setting. So it is lifted first, in this same transaction: the count is of
    the whole table, and a refusal rolls the lift back with everything else.
    """
    op.execute(f"ALTER TABLE {_TABLE} NO FORCE ROW LEVEL SECURITY")
    held = op.get_bind().execute(sa.text(f"SELECT count(*) FROM {_TABLE}")).scalar_one()
    if held:
        raise RuntimeError(
            f"{_TABLE} holds {held} row(s) of athlete data with nowhere to go below this revision; "
            "export them first. Nothing was changed."
        )
    op.execute(f"DROP POLICY IF EXISTS {_TABLE}_tenant_isolation ON {_TABLE}")
    op.execute(f"ALTER TABLE {_TABLE} DISABLE ROW LEVEL SECURITY")
    op.drop_index("uq_activity_flag_live", table_name=_TABLE, postgresql_where=sa.text("unflagged_at IS NULL"))
    op.drop_index(op.f("ix_activity_flags_athlete_id"), table_name=_TABLE)
    op.drop_table(_TABLE)
