"""coach_wake_ups: when the coach asked to be woken, for what, and how it ended

A new table, empty; nothing stored changes, and the release before this one runs on the new schema as it is. What a
row holds: ``traen/db/coach_chat_models.py``. Athlete-scoped with the tenant policy of the rest of the store (ENABLE +
FORCE). No data-version trigger: no stored page reads it (``traen.pages.cache.UNREAD_TABLES``). The read-only role
reads it by column, every one but ``note``, and the app role may not delete from it (``traen.db.readonly_grants``,
applied after every migration).

The first statement bounds every lock this takes: after five seconds the upgrade fails instead of queueing
readers behind it, and the deploy can be run again.

**Downgrade** refuses while the table holds a row: a note can hold what the athlete told the coach, and this is the only
place it is.

Revision ID: c7e2a9d4f158
Revises: b4d8f2a6c913
Create Date: 2026-12-30
"""

from __future__ import annotations

import sqlalchemy as sa

import traen.db.base
from alembic import op

revision = "c7e2a9d4f158"
down_revision = "b4d8f2a6c913"
branch_labels = None
depends_on = None

_TABLE = "coach_wake_ups"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("awaited", sa.Boolean(), nullable=False),
        sa.Column("latest", sa.Date(), nullable=False),
        sa.Column("sooner", sa.String(length=10), nullable=True),
        sa.Column("sooner_ref", sa.Text(), nullable=True),
        sa.Column("sooner_level", sa.Text(), nullable=True),
        sa.Column("ended", sa.String(length=10), nullable=True),
        sa.Column("ended_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("turn_id", sa.Uuid(), nullable=True),
        sa.Column("athlete_id", sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"),
                  nullable=False),
        sa.CheckConstraint("sooner IS NULL OR sooner IN ('session', 'next', 'answer')", name="ck_coach_wake_up_sooner"),
        sa.CheckConstraint("(sooner IS NULL) = (sooner_ref IS NULL)", name="ck_coach_wake_up_ref"),
        sa.CheckConstraint("sooner_level IS NULL OR sooner IS NOT DISTINCT FROM 'answer'",
                           name="ck_coach_wake_up_level"),
        sa.CheckConstraint("ended IS NULL OR ended IN ('sooner', 'latest', 'closed', 'reviewed')",
                           name="ck_coach_wake_up_ended"),
        sa.CheckConstraint("(ended IS NULL) = (ended_at IS NULL)", name="ck_coach_wake_up_ended_at"),
        sa.CheckConstraint("(turn_id IS NOT NULL) = (ended IS NOT NULL AND ended IN ('sooner', 'latest'))",
                           name="ck_coach_wake_up_turn"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["turn_id"], ["coach_turns.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_coach_wake_ups_athlete_id"), _TABLE, ["athlete_id"], unique=False)
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {_TABLE}_tenant_isolation ON {_TABLE} "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )


def downgrade() -> None:
    # FORCE hides every row from the owner, the role a downgrade runs as: it is lifted for the count in this same
    # transaction, and a refusal rolls the lift back.
    op.execute(f"ALTER TABLE {_TABLE} NO FORCE ROW LEVEL SECURITY")
    if held := op.get_bind().execute(sa.text(f"SELECT count(*) FROM {_TABLE}")).scalar_one():
        raise RuntimeError(f"{_TABLE} holds {held} row(s) of athlete data with nowhere to go below this revision; "
                           "export them first. Nothing was changed.")
    op.drop_table(_TABLE)
