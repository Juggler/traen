"""page_cache: a page is stored until a write makes it stale (WP21, WORKLOG D47)

Today, Week, Session, Activity and Stats/Profile were rebuilt from scratch on every view, though their
data changes only on a write. They are now stored per athlete (``traen.pages``) and served from the store
while the athlete's data version is the one they were built under. This migration adds the version, the
store and the trigger that keeps the version honest:

- ``athlete_data_versions`` (unscoped, like ``athletes``): one number per athlete. No row reads as 0.
- ``page_cache`` (athlete-scoped, RLS + FORCE): one row per page and parameters, keyed by the
  athlete's today, zone and the build it was made by. Derived: deleting a row never touches athlete
  data.
- ``bump_athlete_data_version()``, a deferred constraint trigger on every table a page reads
  (``traen.pages.cache.page_tables()``) and on ``athletes.timezone`` / ``athletes.sex``: at commit, once
  per transaction and athlete, it adds one to the athlete's version and sends ``pg_notify`` on
  ``athlete_data_version`` (the payload: ``traen.pages.cache``'s docstring). Deferred, so the version
  row is locked only while the writer commits, never before the writer's own locks.

The function is ``SECURITY DEFINER``, owned by the migrating role (``traen_owner`` in production), so a
writer needs no grant on ``athlete_data_versions`` for its own write to commit: a missing grant there
would fail every write to every table above. ``traen_app`` reads the versions and reads and writes the
cache through the owner's default privileges; ``claude_readonly`` reads both once
``scripts/prod_readonly_role.sql`` is run again, by hand.

Revision ID: e3b7c5a9d2f4
Revises: d48cdc41ccc5
Create Date: 2026-11-05
"""

from __future__ import annotations

import sqlalchemy as sa

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "e3b7c5a9d2f4"
down_revision: str | None = "d48cdc41ccc5"
branch_labels: str | None = None
depends_on: str | None = None

#: The tables a page reads, each with ``athlete_id``: the list as it stands at this revision.
#: ``traen.pages.cache.page_tables()`` is the live list; ``tests/traen/pages/test_page_cache_schema.py``
#: holds the database to it. A later migration that adds a table a page reads adds its trigger too.
_PAGE_TABLES = (
    "activity_flags",
    "activity_results",
    "activity_splits",
    "activity_streams",
    "capability_observations",
    "coach_meta",
    "peak_efforts",
    "plan_macro",
    "plan_revisions",
    "plan_sessions",
    "plan_weeks",
    "raw_activities",
    "session_reports",
    "standing_commitments",
    "sync_runs",
    "threshold_anchor_candidates",
    "wellness_observations",
    "withdrawn_activities",
)
_TRIGGER = "bump_athlete_data_version"

_FUNCTION = f"""
CREATE FUNCTION {_TRIGGER}() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    whose uuid[];
    who uuid;
    bumped text;
    new_version bigint;
BEGIN
    -- Whose data changed: the row's athlete (both, should an UPDATE move a row), or for
    -- `athletes` (TG_ARGV[0] = 'id') the athlete itself.
    IF TG_ARGV[0] = 'id' THEN
        whose := ARRAY[NEW.id];
    ELSIF TG_OP = 'INSERT' THEN
        whose := ARRAY[NEW.athlete_id];
    ELSIF TG_OP = 'DELETE' THEN
        whose := ARRAY[OLD.athlete_id];
    ELSIF OLD.athlete_id IS DISTINCT FROM NEW.athlete_id THEN
        whose := ARRAY[OLD.athlete_id, NEW.athlete_id];
    ELSE
        whose := ARRAY[NEW.athlete_id];
    END IF;
    FOREACH who IN ARRAY whose LOOP
        -- Once per transaction and athlete: the transaction-local list of who was bumped.
        bumped := coalesce(current_setting('traen.data_version_bumped', true), '');
        CONTINUE WHEN who IS NULL OR strpos(bumped, who::text) > 0;
        PERFORM set_config('traen.data_version_bumped', bumped || who::text || ',', true);
        -- An athlete deleted in this same transaction (its rows cascading) has nothing to bump.
        INSERT INTO public.athlete_data_versions AS v (athlete_id, version)
        SELECT a.id, 1 FROM public.athletes a WHERE a.id = who
        ON CONFLICT (athlete_id) DO UPDATE SET version = v.version + 1
        RETURNING v.version INTO new_version;
        IF new_version IS NOT NULL THEN
            PERFORM pg_notify(
                'athlete_data_version',
                json_build_object('athlete_id', who, 'version', new_version)::text
            );
        END IF;
    END LOOP;
    RETURN NULL;
END
$$
"""


def upgrade() -> None:
    op.create_table(
        "athlete_data_versions",
        sa.Column("athlete_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("athlete_id"),
    )
    op.create_table(
        "page_cache",
        sa.Column(
            "athlete_id", sa.Uuid(),
            server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False,
        ),
        sa.Column("page", sa.Text(), nullable=False),
        sa.Column("params", sa.Text(), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("zone", sa.Text(), nullable=False),
        sa.Column("build", sa.Text(), nullable=False),
        sa.Column("data_version", sa.BigInteger(), nullable=False),
        sa.Column("payload", sa.LargeBinary(), nullable=False),
        sa.Column("built_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("athlete_id", "page", "params"),
    )
    # RLS: the tenant policy of the rest of the athlete-scoped store. The migrating role owns
    # the table, so FORCE is required; db/session.py stamps app.athlete_id.
    op.execute("ALTER TABLE page_cache ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE page_cache FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY page_cache_tenant_isolation ON page_cache "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )

    op.execute(_FUNCTION)
    for table in _PAGE_TABLES:
        op.execute(
            f"CREATE CONSTRAINT TRIGGER {_TRIGGER} AFTER INSERT OR UPDATE OR DELETE ON {table} "
            f"DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION {_TRIGGER}('athlete_id')"
        )
    # The two columns of the registry a page reads: the zone (every day key) and the sex (the
    # Profile's row, and the HR load's weighting).
    op.execute(
        f"CREATE CONSTRAINT TRIGGER {_TRIGGER} AFTER UPDATE OF timezone, sex ON athletes "
        "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
        "WHEN (OLD.timezone IS DISTINCT FROM NEW.timezone OR OLD.sex IS DISTINCT FROM NEW.sex) "
        f"EXECUTE FUNCTION {_TRIGGER}('id')"
    )


def downgrade() -> None:
    """Drops the cache, the versions and the triggers: all derived, none of it athlete data."""
    op.execute(f"DROP TRIGGER IF EXISTS {_TRIGGER} ON athletes")
    for table in _PAGE_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS {_TRIGGER} ON {table}")
    op.execute(f"DROP FUNCTION IF EXISTS {_TRIGGER}()")
    op.drop_table("page_cache")
    op.drop_table("athlete_data_versions")
