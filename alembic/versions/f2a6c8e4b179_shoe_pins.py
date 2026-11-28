"""shoe_pins: the athlete's pins, kind of run -> shoe (WP46 PR 2)

The athlete can say "this shoe for every run of that kind" on Profile's Shoes card; a pin wins over traen's order
of shoe types while its shoe is active (``traen.shoes.rules.shoe_for_kind``). One new athlete-scoped table
(``traen.db.shoe_models.ShoePin``); nothing existing is dropped or altered.

- ``rule_row``: the kind, as text with no closed list (kinds are add-only), never ``test`` nor ``only_shoe``
  (``ck_shoe_pin_kind``); at most one OPEN pin per kind and athlete (``uq_shoe_pin_open``).
- ``shoe_id``: through ``(athlete_id, shoe_id)``, so a pin cannot name another athlete's shoe (foreign-key
  checks bypass row-level security).
- ``set_at``, ``ended_at`` and ``end_reason`` (``retired``, ``replaced``, ``removed``; ``ck_shoe_pin_end``): a pin
  is ended in place, never deleted.

The tenant policy of the rest of the store, forced, and the ``bump_athlete_data_version`` trigger (migration
``e3b7c5a9d2f4``), because Profile reads it. ``traen_app`` gets its DML through the owner's default privileges.

Revision ID: f2a6c8e4b179
Revises: e5b9d3c7a281
Create Date: 2026-11-17
"""

from __future__ import annotations

import sqlalchemy as sa

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "f2a6c8e4b179"
down_revision: str | None = "e5b9d3c7a281"
branch_labels: str | None = None
depends_on: str | None = None

_TABLE = "shoe_pins"
_TRIGGER = "bump_athlete_data_version"
_OPEN = sa.text("ended_at IS NULL")


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("rule_row", sa.String(length=20), nullable=False),
        sa.Column("shoe_id", sa.Uuid(), nullable=False),
        sa.Column("set_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("ended_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("end_reason", sa.String(length=10), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("athlete_id", sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"),
                  nullable=False),
        sa.CheckConstraint("rule_row NOT IN ('test', 'only_shoe')", name="ck_shoe_pin_kind"),
        sa.CheckConstraint(
            "(ended_at IS NULL) = (end_reason IS NULL) "
            "AND (end_reason IS NULL OR end_reason IN ('retired', 'replaced', 'removed'))",
            name="ck_shoe_pin_end",
        ),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["athlete_id", "shoe_id"], ["shoes.athlete_id", "shoes.id"], name="fk_shoe_pin_shoe"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_shoe_pins_athlete_id"), _TABLE, ["athlete_id"], unique=False)
    op.create_index("uq_shoe_pin_open", _TABLE, ["athlete_id", "rule_row"], unique=True, postgresql_where=_OPEN)
    # RLS: the tenant policy of the rest of the athlete-scoped store. The migrating role owns the table, so
    # FORCE is required; db/session.py stamps app.athlete_id.
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {_TABLE}_tenant_isolation ON {_TABLE} "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )
    # Profile reads it: every committed write moves the athlete's data version (traen.pages.cache).
    op.execute(
        f"CREATE CONSTRAINT TRIGGER {_TRIGGER} AFTER INSERT OR UPDATE OR DELETE ON {_TABLE} "
        f"DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION {_TRIGGER}('athlete_id')"
    )


def downgrade() -> None:
    """Refuses while the table holds a row: a pin is athlete data, and this table is the only place it is.

    FORCE hides every row from the owner, the role a downgrade runs as, and with no athlete in scope its policy
    raises on the unset setting. So it is lifted first, in this same transaction: the count is of the whole
    table, and a refusal rolls the lift back with everything else.
    """
    op.execute(f"ALTER TABLE {_TABLE} NO FORCE ROW LEVEL SECURITY")
    held = op.get_bind().execute(sa.text(f"SELECT count(*) FROM {_TABLE}")).scalar_one()
    if held:
        raise RuntimeError(
            f"{_TABLE} holds {held} row(s) of athlete data with nowhere to go below this revision; "
            "export them first. Nothing was changed."
        )
    op.execute(f"DROP TRIGGER IF EXISTS {_TRIGGER} ON {_TABLE}")
    op.execute(f"DROP POLICY IF EXISTS {_TABLE}_tenant_isolation ON {_TABLE}")
    op.execute(f"ALTER TABLE {_TABLE} DISABLE ROW LEVEL SECURITY")
    op.drop_index("uq_shoe_pin_open", table_name=_TABLE, postgresql_where=_OPEN)
    op.drop_index(op.f("ix_shoe_pins_athlete_id"), table_name=_TABLE)
    op.drop_table(_TABLE)
