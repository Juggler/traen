"""the item store behind the fence: plan_items, plan_item_revisions and their counts views (package 2, PR 2)

One migration, additive only: two new tables, two views, and EXECUTE on the page-cache trigger function
taken from PUBLIC. No existing row changes; nothing is dropped. Nothing writes either table yet (the
item formats and the write path are package 2's later PRs; the import is package 4).

- ``plan_items`` (``traen.db.plan_item_models.PlanItem``): one row per item the planning AI keeps above a
  session, keyed ``(athlete_id, id)``. ``id`` is ``i_`` + 12 of ``[a-z0-9]`` (``ck_plan_item_id``), so it
  can be neither a session id ``s_…`` nor a write id ``w_…``, which reason parsing claims. ``kind`` and
  ``status`` are checked for shape only (``^[a-z_]{2,24}$``): the kind list is enforced in code, since the
  kinds may still change and a deployed check cannot (WORKLOG D131). ``week_key`` is an ISO week
  (``^[0-9]{4}-W[0-9]{2}$``), unique per athlete where set (``uq_plan_item_week``).
- ``plan_item_revisions`` (``PlanItemRevision``): every revision of an item, append-only for the app role
  (``traen.db.readonly_grants.APPEND_ONLY_TABLES``). It names its item by ``(athlete_id, item_id)``
  (``fk_plan_item_rev_item``; a foreign-key check bypasses row-level security, so the athlete is in the
  key) with ``ON DELETE NO ACTION``: an item with history cannot be deleted, and a cascade would erase the
  revisions past the revoked DELETE, since a cascade runs as the owner (measured, p2-security-read OA1).
  ``NO ACTION`` rather than ``RESTRICT`` so that deleting an athlete, which cascades to both tables in one
  statement, still works (the test reset does it). ``author`` is checked for shape as ``kind`` is;
  ``write_id`` and ``reverts_write_id`` carry package 1's checks (``8f75de16fc5b``).

Both tables: the tenant policy of the rest of the store, forced; the page-cache trigger
(``bump_athlete_data_version``) from the start, so package 3's screens need no migration; fenced from the
read-only role by the grant step that runs after every migration (``FENCED_TABLES``). This migration
names no role: role privileges are applied after the migrations and by the restore runbook.

**The counts views**, ``plan_item_counts`` and ``plan_item_revision_counts``: the operator's only read of
the store. Default (owner) semantics with ``security_barrier``, owned by the migrating role, so they read
under the tables' FORCE'd policy for the athlete the session sets, and the read-only role, refused the
tables, reads them. The grant step pins each view's columns and its definition, and requires the barrier
(``traen.db.readonly_grants.COUNT_VIEWS``, ``COUNT_VIEW_DEFINITIONS``): a view replaced under the same
names, or its barrier reset, fails the next deploy. Aggregate-only: no athlete column, no id, no single
item's date, no text, and no status (statuses have no allow-list yet: a status names what an item is
about as well as a kind does). ``kind_group`` is an allow-list written into the view: the kind itself for
rule, gate, hypothesis, week, goal, phase and note, and ``other`` for every other kind, known (episode,
fact, review, ask) or not yet invented. Episode, fact and review are health information in themselves;
for ``other``, ``is_open`` and ``overdue_weeks`` are NULL, counts and bytes only, and the grouping is by
the folded values, so ``other`` is one row whatever kinds it hides.

``overdue_weeks`` is a bucket, read the plain way: ``not_due`` for an item that is closed, has no due date
or is due today or later; ``0_to_2`` for an open item 1 to 14 days past its due date; ``over_2`` for one
more than 14 days past. The day is UTC's (``(now() AT TIME ZONE 'UTC')::date``), never the session's
``current_date``: a reader could otherwise move ``current_date`` a day either way with ``SET TIME ZONE``
and read an item's exact due date off the bucket edge. It is not the athlete's own day: the pile-up watch
reads weeks, where a day's offset does not matter. ``content_bytes`` is the summed ``octet_length`` of the
content as text. A view is one stacked migration to replace while the tables are empty.

Also: ``REVOKE EXECUTE ON FUNCTION bump_athlete_data_version() FROM PUBLIC``. Until now any role, the
read-only one included, could attach that ``SECURITY DEFINER`` trigger function to a temp table of its
own and so make the owner bump another athlete's data version (a write to ``athlete_data_versions``) and
send its notification. The revoke closes that bump; the grant step checks it stays revoked. It does not
close the channel: any role may still ``pg_notify`` on ``athlete_data_version`` itself, which costs a
queued rebuild of pages that are still current and reveals nothing (issue 829). The tables' triggers keep
firing after the revoke (a trigger's function is checked at ``CREATE TRIGGER`` only).

The first statement bounds every lock this takes: the trigger function's ACL and the new foreign keys to
``athletes`` take locks that a long reader could hold; after five seconds the upgrade fails instead, and
the deploy can be run again.

Revision ID: 9d27b4e0a6c1
Revises: 8f75de16fc5b
Create Date: 2026-11-21
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "9d27b4e0a6c1"
down_revision: str | None = "8f75de16fc5b"
branch_labels: str | None = None
depends_on: str | None = None

_TABLES = ("plan_items", "plan_item_revisions")
_VIEWS = ("plan_item_counts", "plan_item_revision_counts")
_TRIGGER = "bump_athlete_data_version"
_ITEM_ID = "^i_[a-z0-9]{12}$"
_SHAPE = "^[a-z_]{2,24}$"
_WEEK_KEY = "^[0-9]{4}-W[0-9]{2}$"
_WRITE_ID = "^w_[a-z0-9]{16}$"
#: The kinds the views show by name; every other kind reads ``other`` (the module docstring).
_NAMED_KINDS = "('rule', 'gate', 'hypothesis', 'week', 'goal', 'phase', 'note')"

#: Today as the view counts it: UTC's day, whatever the reading session's TimeZone.
_TODAY = "(now() AT TIME ZONE 'UTC')::date"

_ITEM_COUNTS = f"""
CREATE VIEW plan_item_counts WITH (security_barrier) AS
SELECT kind_group, is_open, overdue_weeks, count(*) AS items,
       sum(content_bytes)::bigint AS content_bytes
FROM (
    SELECT
        CASE WHEN kind IN {_NAMED_KINDS} THEN kind ELSE 'other' END AS kind_group,
        CASE WHEN kind IN {_NAMED_KINDS} THEN is_open END AS is_open,
        CASE
            WHEN kind NOT IN {_NAMED_KINDS} THEN NULL
            WHEN NOT is_open OR due_on IS NULL OR due_on >= {_TODAY} THEN 'not_due'
            WHEN {_TODAY} - due_on <= 14 THEN '0_to_2'
            ELSE 'over_2'
        END AS overdue_weeks,
        octet_length(content::text) AS content_bytes
    FROM plan_items
) folded
GROUP BY kind_group, is_open, overdue_weeks
"""

_REVISION_COUNTS = f"""
CREATE VIEW plan_item_revision_counts WITH (security_barrier) AS
SELECT kind_group, count(*) AS revisions, sum(content_bytes)::bigint AS content_bytes
FROM (
    SELECT
        CASE WHEN i.kind IN {_NAMED_KINDS} THEN i.kind ELSE 'other' END AS kind_group,
        octet_length(r.content::text) AS content_bytes
    FROM plan_item_revisions r
    JOIN plan_items i ON i.athlete_id = r.athlete_id AND i.id = r.item_id
) folded
GROUP BY kind_group
"""


def _athlete_id() -> sa.Column:
    return sa.Column(
        "athlete_id", sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False
    )


def _tenant(table: str) -> None:
    # RLS: the tenant policy of the rest of the athlete-scoped store. The migrating role owns the table, so
    # FORCE is required; db/session.py stamps app.athlete_id. The counts views rely on FORCE too: they read
    # with the owner's rights, so without it they would count every athlete at once.
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {table}_tenant_isolation ON {table} "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")

    op.create_table(
        "plan_items",
        _athlete_id(),
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("is_open", sa.Boolean(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.Column("week_key", sa.Text(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("content", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(f"id ~ '{_ITEM_ID}'", name="ck_plan_item_id"),
        sa.CheckConstraint(f"kind ~ '{_SHAPE}'", name="ck_plan_item_kind"),
        sa.CheckConstraint(f"status ~ '{_SHAPE}'", name="ck_plan_item_status"),
        sa.CheckConstraint(f"week_key IS NULL OR week_key ~ '{_WEEK_KEY}'", name="ck_plan_item_week_key"),
        sa.CheckConstraint("revision >= 1", name="ck_plan_item_revision"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("athlete_id", "id"),
    )
    op.create_index(
        "uq_plan_item_week", "plan_items", ["athlete_id", "week_key"], unique=True,
        postgresql_where=sa.text("week_key IS NOT NULL"),
    )

    op.create_table(
        "plan_item_revisions",
        sa.Column("item_id", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("content", postgresql.JSONB(), nullable=False),
        sa.Column("author", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("write_id", sa.Text(), nullable=False),
        sa.Column("reverts_write_id", sa.Text(), nullable=True),
        sa.Column("reason_links", postgresql.JSONB(none_as_null=True), nullable=True),
        sa.Column("measures", postgresql.JSONB(none_as_null=True), nullable=True),
        sa.Column("ts", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _athlete_id(),
        sa.CheckConstraint("revision >= 1", name="ck_plan_item_rev_revision"),
        sa.CheckConstraint(f"author ~ '{_SHAPE}'", name="ck_plan_item_rev_author"),
        sa.CheckConstraint(f"write_id ~ '{_WRITE_ID}'", name="ck_plan_item_rev_write_id"),
        sa.CheckConstraint(
            f"reverts_write_id IS NULL OR reverts_write_id ~ '{_WRITE_ID}'", name="ck_plan_item_rev_reverts_write_id",
        ),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["athlete_id", "item_id"], ["plan_items.athlete_id", "plan_items.id"],
            name="fk_plan_item_rev_item", ondelete="NO ACTION",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("athlete_id", "item_id", "revision", name="uq_plan_item_rev_revision"),
    )
    op.create_index(op.f("ix_plan_item_revisions_athlete_id"), "plan_item_revisions", ["athlete_id"], unique=False)
    # As package 1 gave plan_revisions: an undo finds a write's rows, and the rows that undid it, by id.
    op.create_index("ix_plan_item_revisions_write", "plan_item_revisions", ["athlete_id", "write_id"], unique=False)
    op.create_index(
        "ix_plan_item_revisions_reverts", "plan_item_revisions", ["athlete_id", "reverts_write_id"], unique=False,
    )

    for table in _TABLES:
        _tenant(table)
        op.execute(
            f"CREATE CONSTRAINT TRIGGER {_TRIGGER} AFTER INSERT OR UPDATE OR DELETE ON {table} "
            f"DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION {_TRIGGER}('athlete_id')"
        )

    op.execute(_ITEM_COUNTS)
    op.execute(_REVISION_COUNTS)

    op.execute(f"REVOKE EXECUTE ON FUNCTION {_TRIGGER}() FROM PUBLIC")


def downgrade() -> None:
    """Refuses while either table holds a row: an item and its history are the athlete's, with nowhere to
    go below this revision. With both empty, the views, triggers and tables go.

    FORCE hides every row from the owner, the role a downgrade runs as, and with no athlete in scope its
    policy raises on the unset setting. So it is lifted for the counts, in this same transaction (a refusal
    rolls the lift back with everything else).

    EXECUTE on the trigger function stays revoked from PUBLIC: no role but the owner needs it at any
    revision (a trigger's function is checked when the trigger is created, by its owner), and granting it
    back would re-open the write the revoke closed.
    """
    bind = op.get_bind()
    for table in _TABLES:
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    items = bind.execute(sa.text("SELECT count(*) FROM plan_items")).scalar_one()
    revisions = bind.execute(sa.text("SELECT count(*) FROM plan_item_revisions")).scalar_one()
    if items or revisions:
        raise RuntimeError(
            f"plan_items holds {items} row(s) and plan_item_revisions {revisions} row(s), with nowhere to go "
            "below this revision; export them first. Nothing was changed."
        )
    for view in reversed(_VIEWS):
        op.execute(f"DROP VIEW IF EXISTS {view}")
    for table in reversed(_TABLES):
        op.execute(f"DROP TRIGGER IF EXISTS {_TRIGGER} ON {table}")
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
    op.drop_index("ix_plan_item_revisions_reverts", table_name="plan_item_revisions")
    op.drop_index("ix_plan_item_revisions_write", table_name="plan_item_revisions")
    op.drop_index(op.f("ix_plan_item_revisions_athlete_id"), table_name="plan_item_revisions")
    op.drop_table("plan_item_revisions")
    op.drop_index("uq_plan_item_week", table_name="plan_items", postgresql_where=sa.text("week_key IS NOT NULL"))
    op.drop_table("plan_items")
