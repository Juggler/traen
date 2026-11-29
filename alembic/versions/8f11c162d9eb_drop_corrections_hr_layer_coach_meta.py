"""drop corrections, activity_results.hr_layer and coach_meta, a release after the code stopped naming them

Three structures nothing reads or writes since the release before this one, and a key only one of them
used, each dropped with its ORM definition (the two-release rule, ``wiki/operations.md``; D105):

- ``corrections`` and ``activity_results.hr_layer``: the heart-rate correction layer and what a transform
  under a correction stored. The owner removed the layer on 2026-11-29 (the review follow-up's decision 5,
  ``wiki/decisions.md`` D197); the code stopped naming both in the release before this one. The findings the
  detector writes stay (``findings``).
- ``findings.uq_finding_athlete_id``, ``UNIQUE (athlete_id, id)``: it existed only as the target of
  ``corrections.fk_correction_finding`` (a foreign-key check bypasses row-level security, so the correction
  carried its athlete through it). Its only dependant in the catalog is that key, ``id`` alone is the primary
  key, and the reads of ``findings`` go by ``uq_finding_stretch`` and ``ix_findings_athlete_id``.
- ``coach_meta``: one row per athlete holding ``change_seq``, a counter the app once numbered its plan
  writes with (earlier images raised it; ``4a68bf36f5f5`` recorded 21 on the placeholder row), and an
  ``updated_at`` stamp. The app's own bookkeeping, not anything an athlete gave, and unread since the plan
  writes stopped numbering themselves there; the release before this one stopped ``seed_athlete`` writing
  its row, so nothing names it.

Production's counts were NOT read before this was written: the session that wrote it has no production
access. The owner's decision assumed that no correction was ever applied on production; the guards below
stand in for that read.

**The guards** (counts only, never a value). Before anything is dropped, ``upgrade`` counts, over every
tenant, the ``corrections`` rows and the ``activity_results`` rows whose ``hr_layer`` is NOT NULL, and
refuses, naming only the two counts, if either is above zero: either would mean a correction stood on
production, and a person must look before it is dropped. A refusal raises inside the migration's
transaction, so nothing changes, the migrate Job fails, and the deploy stops there with nothing rolled
(``scripts/infra/deploy_scaleway.py``). ``coach_meta`` has no guard (its counter is the app's own and read by
nothing); its row count, and how many of its rows held a counter above 0, are written to the migrate Job's
log in the same line as the two zeros, so the log records what went (counts only, never a value).

What the guards see. Production's migrating role, ``traen_owner``, is neither a superuser nor BYPASSRLS
and owns the three tables, whose row-level security is FORCED. The tenant policy reads
``current_setting('app.athlete_id')``, which no migration sets, so an unscoped count would fail, and the
guard does not switch row security off. It counts per tenant, as ``4a68bf36f5f5`` does: for each row of
``athletes`` (a registry without row security) it stamps ``set_config('app.athlete_id', id, true)`` and
collects the ids of that tenant's rows. Every row of the three tables references an ``athletes`` row
(``ON DELETE CASCADE``), so the tenants together are the whole of each table. The ids are collected as a
set, so under a role that bypasses row security, where each pass sees the whole table, the count is still
exact. When it is done the guard puts ``app.athlete_id`` back as it found it (a setting never defined in
the session comes back as the empty string, which the policy's ``::uuid`` cast refuses just as it refused
the unset one).

**What depends on each** (read from the catalog of a database built by every migration, at
``a7d3f9c2e614``). On ``corrections`` and ``coach_meta``: only their own objects, which go with the table:
the primary key, the foreign key to ``athletes``, the CHECKs, the indexes (``ix_corrections_athlete_id``,
``ix_corrections_activity``), the tenant policy, the page-version trigger ``bump_athlete_data_version``
(``e3b7c5a9d2f4``; the function stays, for every other table), the foreign keys' internal triggers, the
column defaults and the row type. ``corrections.fk_correction_finding`` is the correction's own key into
``findings``; it goes with ``corrections``, and with it the internal triggers it put on ``findings``. On
``activity_results.hr_layer``: nothing (no index, constraint, default, view or statistics object). No
view, rule or function body names any of the three, and no explicit grant was made on either table (the
app role's DML came from the owner's default privileges, the read-only role's SELECT from the grant step
that runs after every migration). So the drops carry no ``CASCADE`` and no ``IF EXISTS``: an unexpected
dependant on production, or a database without one of them, fails here loudly.

The drops take an ACCESS EXCLUSIVE lock on the two tables, on ``activity_results`` and ``findings``, and on
``athletes`` (dropping a table's foreign keys removes their triggers on the tables they reference; measured on
PostgreSQL 16). ``athletes`` and ``activity_results`` are read on every request and page, so each lock wait gives
up after 5 s rather than queue every reader behind a long one (the drops take their locks one after another,
so a reader can wait about 5 s per lock still to come, about 10 s at worst); the migration then fails as a refusal
does, and the deploy can be run again.

**Downgrade** restores the structures as they stood at ``a7d3f9c2e614``, EMPTY: ``uq_finding_athlete_id``;
``corrections`` with its columns, CHECKs (``ck_correction_method`` and ``ck_correction_params`` as
``d5a1c7e3f962`` left them), keys and indexes, row-level security enabled and forced, the tenant policy and
the page-version trigger; ``activity_results.hr_layer``, ``json``, nullable, NULL on every row (re-added in
the last position, where it stood); ``coach_meta`` (``athlete_id``, ``change_seq`` NOT NULL without a
default, ``updated_at``) with its key, row-level security, policy and trigger. No grant is restored, since
none was explicit: the owner's default privileges and the grant step reach a re-created table. **No data
comes back**: ``coach_meta`` comes back with no row, because nothing at ``a7d3f9c2e614`` reads it, and the
code before the release that stopped naming it reads it only in ``seed_athlete``, which writes a missing
row itself.

Revision ID: 8f11c162d9eb
Revises: a7d3f9c2e614
Create Date: 2026-11-29
"""

from __future__ import annotations

import logging
import sys

import sqlalchemy as sa

from alembic import op

revision: str = "8f11c162d9eb"
down_revision: str | None = "a7d3f9c2e614"
branch_labels: str | None = None
depends_on: str | None = None

_log = logging.getLogger("alembic.runtime.migration")
_STAMP = sa.text("SELECT set_config('app.athlete_id', :value, true)")

#: What the guard counts, each as the query of one tenant's row ids (its scope stamped).
_COUNTED = {
    "corrections": "SELECT id FROM corrections",
    "activity_results.hr_layer": "SELECT id FROM activity_results WHERE hr_layer IS NOT NULL",
    "coach_meta": "SELECT athlete_id FROM coach_meta",
    "coach_meta.change_seq": "SELECT athlete_id FROM coach_meta WHERE change_seq <> 0",
}

_RECREATE_SQL = r"""
ALTER TABLE findings ADD CONSTRAINT uq_finding_athlete_id UNIQUE (athlete_id, id);

CREATE TABLE corrections (
    provider character varying(50) NOT NULL,
    provider_activity_id character varying(255) NOT NULL,
    channel character varying(20) NOT NULL,
    start_s integer NOT NULL,
    end_s integer NOT NULL,
    method character varying(30) NOT NULL,
    params json,
    made_by character varying(20) NOT NULL,
    finding_id uuid,
    made_at timestamp with time zone DEFAULT now() NOT NULL,
    withdrawn_at timestamp with time zone,
    withdraw_reason text,
    id uuid NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT corrections_pkey PRIMARY KEY (id),
    CONSTRAINT ck_correction_channel CHECK (channel IN ('heart_rate')),
    CONSTRAINT ck_correction_method CHECK (method IN ('estimate_same_output', 'estimate_drift_aware', 'no_reading')),
    CONSTRAINT ck_correction_made_by CHECK (made_by IN ('job', 'athlete', 'operator')),
    CONSTRAINT ck_correction_stretch CHECK (start_s >= 0 AND end_s > start_s),
    CONSTRAINT ck_correction_params CHECK ((method IN ('estimate_same_output', 'estimate_drift_aware')) = (params IS NOT NULL)),
    CONSTRAINT ck_correction_withdrawn CHECK ((withdrawn_at IS NULL) = (withdraw_reason IS NULL) AND (withdraw_reason IS NULL OR withdraw_reason ~ '[^[:space:]]')),
    CONSTRAINT corrections_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE,
    CONSTRAINT fk_correction_finding FOREIGN KEY (athlete_id, finding_id) REFERENCES findings(athlete_id, id)
);
CREATE INDEX ix_corrections_athlete_id ON corrections USING btree (athlete_id);
CREATE INDEX ix_corrections_activity ON corrections USING btree (athlete_id, provider, provider_activity_id);
ALTER TABLE corrections ENABLE ROW LEVEL SECURITY;
ALTER TABLE corrections FORCE ROW LEVEL SECURITY;
CREATE POLICY corrections_tenant_isolation ON corrections USING (athlete_id = current_setting('app.athlete_id')::uuid) WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid);
CREATE CONSTRAINT TRIGGER bump_athlete_data_version AFTER INSERT OR UPDATE OR DELETE ON corrections DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION bump_athlete_data_version('athlete_id');

ALTER TABLE activity_results ADD COLUMN hr_layer json;

CREATE TABLE coach_meta (
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    change_seq integer NOT NULL,
    updated_at text,
    CONSTRAINT coach_meta_pkey PRIMARY KEY (athlete_id),
    CONSTRAINT coach_meta_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
ALTER TABLE coach_meta ENABLE ROW LEVEL SECURITY;
ALTER TABLE coach_meta FORCE ROW LEVEL SECURITY;
CREATE POLICY coach_meta_tenant_isolation ON coach_meta USING (athlete_id = current_setting('app.athlete_id')::uuid) WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid);
CREATE CONSTRAINT TRIGGER bump_athlete_data_version AFTER INSERT OR UPDATE OR DELETE ON coach_meta DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION bump_athlete_data_version('athlete_id');
"""


def _say(message: str) -> None:
    _log.info(message)
    sys.stderr.write(f"[{revision}] {message}\n")


def _counts(bind: sa.Connection) -> dict[str, int]:
    """How many rows each of :data:`_COUNTED` holds over every tenant, one tenant at a time under its own
    scope, by distinct id; ``app.athlete_id`` is left as it was found."""
    found = bind.execute(sa.text("SELECT current_setting('app.athlete_id', true)")).scalar_one()
    held: dict[str, set] = {name: set() for name in _COUNTED}
    for athlete_id in bind.execute(sa.text("SELECT id FROM athletes ORDER BY id")).scalars().all():
        bind.execute(_STAMP, {"value": str(athlete_id)})
        for name, query in _COUNTED.items():
            held[name].update(bind.execute(sa.text(query)).scalars())
    bind.execute(_STAMP, {"value": found if found is not None else ""})
    return {name: len(ids) for name, ids in held.items()}


def upgrade() -> None:
    # The drops lock athletes and activity_results, read on every request: fail rather than queue behind a reader.
    op.execute("SET LOCAL lock_timeout = '5s'")
    counts = _counts(op.get_bind())
    if counts["corrections"] or counts["activity_results.hr_layer"]:
        raise RuntimeError(
            f"[{revision}] corrections holds {counts['corrections']} row(s) and activity_results.hr_layer is set "
            f"on {counts['activity_results.hr_layer']} row(s); the owner's decision of 2026-11-29 assumed none. Look "
            "at those rows before dropping them. Nothing was changed."
        )
    op.execute("DROP TABLE corrections")
    op.execute("ALTER TABLE findings DROP CONSTRAINT uq_finding_athlete_id")
    op.execute("ALTER TABLE activity_results DROP COLUMN hr_layer")
    op.execute("DROP TABLE coach_meta")
    _say(
        f"dropped corrections (0 rows), activity_results.hr_layer (set on 0 rows) and coach_meta "
        f"({counts['coach_meta']} row(s), {counts['coach_meta.change_seq']} with a change_seq above 0)"
    )


def downgrade() -> None:
    op.execute(_RECREATE_SQL)
