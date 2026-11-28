"""withdrawn_activities: un-ticking keeps the payload the athlete's sets live in (WP9, WORKLOG D23)

Un-ticking a session deletes its manual activity (the owner's "untoggle = delete", 2026-07-09), and the
strength set log lives in that raw's payload, so it went with it. Each such payload now stays, verbatim,
in a row of this table (``traen.db.models.WithdrawnActivity``), which no read reaches.

- ``withdrawn_activities`` (athlete-scoped, RLS + FORCE). No foreign key to the raw, which is gone.
  ``raw_data`` is ``json``, the type ``raw_activities.raw_data`` has, so the payload's text is kept.

A new table, so no row changes. ``traen_app`` gets its DML through the owner's default privileges;
``claude_readonly`` reads it once ``scripts/prod_readonly_role.sql`` is run again, by hand.

Revision ID: a8c3e1f7d2b4
Revises: d4a7e2c91f30
Create Date: 2026-11-01
"""

from __future__ import annotations

import sqlalchemy as sa

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "a8c3e1f7d2b4"
down_revision: str | None = "d4a7e2c91f30"
branch_labels: str | None = None
depends_on: str | None = None

_TABLE = "withdrawn_activities"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("activity_key", sa.Text(), nullable=False),
        sa.Column("session_id", sa.Text(), nullable=True),
        sa.Column("set_count", sa.Integer(), nullable=False),
        sa.Column("raw_data", sa.JSON(), nullable=False),
        sa.Column("withdrawn_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("restored_to", sa.Text(), nullable=True),
        sa.Column("restored_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "athlete_id", sa.Uuid(),
            server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False,
        ),
        sa.CheckConstraint("(restored_to IS NULL) = (restored_at IS NULL)", name="ck_withdrawn_activity_restored"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_withdrawn_activities_athlete_id"), _TABLE, ["athlete_id"], unique=False)
    op.create_index(op.f("ix_withdrawn_activities_session_id"), _TABLE, ["session_id"], unique=False)
    op.create_index(op.f("ix_withdrawn_activities_restored_to"), _TABLE, ["restored_to"], unique=False)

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
    op.drop_index(op.f("ix_withdrawn_activities_restored_to"), table_name=_TABLE)
    op.drop_index(op.f("ix_withdrawn_activities_session_id"), table_name=_TABLE)
    op.drop_index(op.f("ix_withdrawn_activities_athlete_id"), table_name=_TABLE)
    op.drop_table(_TABLE)
