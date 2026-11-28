"""shoes: the athlete's running shoes, a planned session's shoe and the shoe on an activity (WP45, D108)

The owner rotates running shoes and wants traen to know how far each has run and which shoe each run was in.
Three new athlete-scoped tables (``traen.db.shoe_models``); nothing existing is dropped or altered.

- ``shoes``: name, type (``ck_shoe_type``), starting distance, the athlete's own warn-at distance (no default),
  first choice (``uq_shoe_first_choice``: one active per type and athlete), ``counts_from`` and ``retired_at``.
  Never deleted.
- ``session_shoes``: keyed by the planned session's id as text, with no foreign key to ``plan_sessions`` (a
  removed session's row is deleted and a revert brings it back on the same id).
- ``activity_shoes``: keyed by the provider's activity like ``activity_flags``, with no foreign key, so a
  retransform keeps it.

Both picks name their shoe through ``(athlete_id, shoe_id)``, so a row cannot name another athlete's shoe:
foreign-key checks bypass row-level security. Each table gets the tenant policy of the rest of the store and
the ``bump_athlete_data_version`` trigger (migration ``e3b7c5a9d2f4``), because the pages will read them.
``traen_app`` gets its DML through the owner's default privileges.

Revision ID: c4e8a2f6b913
Revises: 4a68bf36f5f5
Create Date: 2026-11-16
"""

from __future__ import annotations

import sqlalchemy as sa

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "c4e8a2f6b913"
down_revision: str | None = "4a68bf36f5f5"
branch_labels: str | None = None
depends_on: str | None = None

_TABLES = ("shoes", "session_shoes", "activity_shoes")
_TRIGGER = "bump_athlete_data_version"
_ATHLETE_DEFAULT = sa.text("current_setting('app.athlete_id')::uuid")


def _athlete_id() -> sa.Column:
    return sa.Column("athlete_id", sa.Uuid(), server_default=_ATHLETE_DEFAULT, nullable=False)


def upgrade() -> None:
    op.create_table(
        "shoes",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("shoe_type", sa.String(length=20), nullable=False),
        sa.Column("starting_km", sa.Float(), server_default=sa.text("0"), nullable=False),
        sa.Column("warn_at_km", sa.Integer(), nullable=True),
        sa.Column("first_choice", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("counts_from", sa.Date(), nullable=False),
        sa.Column("retired_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        _athlete_id(),
        sa.CheckConstraint("char_length(name) BETWEEN 1 AND 60 AND name ~ '[^[:space:]]'", name="ck_shoe_name"),
        sa.CheckConstraint(
            "shoe_type IN ('race', 'track_spikes', 'tempo', 'daily', 'max_cushion', 'trail', 'other')",
            name="ck_shoe_type",
        ),
        sa.CheckConstraint("starting_km >= 0", name="ck_shoe_starting_km"),
        sa.CheckConstraint("warn_at_km IS NULL OR warn_at_km > 0", name="ck_shoe_warn_at_km"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("athlete_id", "id", name="uq_shoe_athlete_id"),
    )
    op.create_index(op.f("ix_shoes_athlete_id"), "shoes", ["athlete_id"], unique=False)
    op.create_index(
        "uq_shoe_first_choice", "shoes", ["athlete_id", "shoe_type"], unique=True,
        postgresql_where=sa.text("first_choice AND retired_at IS NULL"),
    )

    op.create_table(
        "session_shoes",
        _athlete_id(),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("shoe_id", sa.Uuid(), nullable=True),
        sa.Column("rule_row", sa.String(length=20), nullable=True),
        sa.Column("chosen_by", sa.String(length=10), nullable=False),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column("chosen_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("chosen_by IN ('job', 'athlete')", name="ck_session_shoe_chosen_by"),
        sa.CheckConstraint(
            "chosen_by <> 'job' OR (shoe_id IS NOT NULL AND rule_row IS NOT NULL)", name="ck_session_shoe_job",
        ),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["athlete_id", "shoe_id"], ["shoes.athlete_id", "shoes.id"], name="fk_session_shoe_shoe",
        ),
        sa.PrimaryKeyConstraint("athlete_id", "session_id"),
    )

    op.create_table(
        "activity_shoes",
        sa.Column("provider", sa.String(length=50), nullable=False),
        sa.Column("provider_activity_id", sa.String(length=255), nullable=False),
        sa.Column("shoe_id", sa.Uuid(), nullable=True),
        sa.Column("chosen_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _athlete_id(),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["athlete_id", "shoe_id"], ["shoes.athlete_id", "shoes.id"], name="fk_activity_shoe_shoe",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_activity_shoes_athlete_id"), "activity_shoes", ["athlete_id"], unique=False)
    op.create_index(
        "uq_activity_shoe_key", "activity_shoes", ["athlete_id", "provider", "provider_activity_id"], unique=True,
    )

    for table in _TABLES:
        # RLS: the tenant policy of the rest of the athlete-scoped store. The migrating role owns
        # the table, so FORCE is required; db/session.py stamps app.athlete_id.
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
            "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
        )
        # A page reads it: every committed write moves the athlete's data version (traen.pages.cache).
        op.execute(
            f"CREATE CONSTRAINT TRIGGER {_TRIGGER} AFTER INSERT OR UPDATE OR DELETE ON {table} "
            f"DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION {_TRIGGER}('athlete_id')"
        )


def downgrade() -> None:
    """Refuses while any table holds a row: the rows are athlete data, and these tables are the only place
    they are.

    FORCE hides every row from the owner, the role a downgrade runs as, and with no athlete in scope its
    policy raises on the unset setting. So it is lifted first, in this same transaction: the count is of
    the whole table, and a refusal rolls the lift back with everything else.
    """
    for table in _TABLES:
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        held = op.get_bind().execute(sa.text(f"SELECT count(*) FROM {table}")).scalar_one()
        if held:
            raise RuntimeError(
                f"{table} holds {held} row(s) of athlete data with nowhere to go below this revision; "
                "export them first. Nothing was changed."
            )
    for table in reversed(_TABLES):
        op.execute(f"DROP TRIGGER IF EXISTS {_TRIGGER} ON {table}")
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.drop_index("uq_activity_shoe_key", table_name="activity_shoes")
    op.drop_index(op.f("ix_activity_shoes_athlete_id"), table_name="activity_shoes")
    op.drop_table("activity_shoes")
    op.drop_table("session_shoes")
    op.drop_index(
        "uq_shoe_first_choice", table_name="shoes", postgresql_where=sa.text("first_choice AND retired_at IS NULL"),
    )
    op.drop_index(op.f("ix_shoes_athlete_id"), table_name="shoes")
    op.drop_table("shoes")
