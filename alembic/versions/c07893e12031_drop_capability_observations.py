"""drop capability_observations and its four enum types (WP32 step 3, WORKLOG D57, D97)

``capability_observations`` held derived data: peak efforts read off the athlete's recordings, one
row per comparable effort, written by the capability refresh after each sync. #662 (WP30, merged
2026-11-10) removed the code that derived the rows and the only code that read them, so since then
nothing writes or reads the table, and every fresh database still got it. The owner chose to drop it
("Yes, drop it", 2026-11-14, to "Drop capability_observations (9,256 derived rows that nothing reads
or writes)?").

What production held on 2026-11-14 (read-only role, counts only): 6,929 and 2,327 rows, 9,256 in
all; every ``evidence_key`` starts ``peak:`` (derived from a recording); source types
``TRAINING_DERIVED`` 9,254 and ``FIELD_TEST`` 2 (a planned test matched to a recording); no row
written after 2026-11-10 16:21 UTC. Irreversible in production: the rows were derived by code that
left in #662 and come back only by running that code from git history
(``git show eeb8e17da^:traen/analytics/capability/``) against the activity mirror.

``upgrade`` drops the table, which takes its policy, its ``bump_athlete_data_version`` trigger,
its indexes and its constraints with it, then the four enum types only its columns use:
``capability_measure_id``, ``capability_source_type``, ``effort_basis`` and
``prior_work_bucket``. The function ``bump_athlete_data_version`` stays (the other page tables
carry it), and so do ``anchor_sport``, ``outlier_status`` and ``protocol_quality``, which
``threshold_anchor_candidates`` shares. No ``CASCADE`` and no ``IF EXISTS``: nothing depends on the
table any more (the two foreign keys into it left with ``e8a6c2d54f76``), so an unexpected
dependant, or a database without the table, fails here loudly.

``downgrade`` recreates the four types and the EMPTY table exactly as they stood at
``f4a2c8e6b1d3``, not as ``3bea9ba1614f`` first made them: the types with their labels in order
(``MANUAL_ENTRY`` included, retired in code but never removable from the type), every column in
order, the checks, the uniques, the indexes, the foreign key to ``athletes``, row-level security
enabled and forced with its tenant policy, and the ``bump_athlete_data_version`` constraint trigger
``e3b7c5a9d2f4`` gave it. No migration granted anything on the table; a role's access came from the
owner's default privileges in ``public``, which a ``CREATE TABLE`` here receives as the original
did. The DDL is plain SQL so this module imports only ``alembic`` and ``sqlalchemy``, as every
migration must.
"""

from __future__ import annotations

from alembic import op

revision: str = "c07893e12031"
down_revision: str | None = "f4a2c8e6b1d3"
branch_labels: str | None = None
depends_on: str | None = None

#: The enum types only this table used, with their labels in order.
_TYPES = (
    ("capability_measure_id", ("SUSTAINED_POWER", "SUSTAINED_SPEED", "SUSTAINED_SWIM_SPEED")),
    ("capability_source_type", ("RACE", "FIELD_TEST", "KEY_SESSION", "TRAINING_DERIVED", "MANUAL_ENTRY")),
    ("effort_basis", ("FIXED_DURATION", "FIXED_DISTANCE")),
    ("prior_work_bucket", ("UNKNOWN", "FRESH", "AFTER_MODERATE", "AFTER_DEEP")),
)

_RECREATE_SQL = """
CREATE TABLE capability_observations (
    measure_id capability_measure_id NOT NULL,
    sport anchor_sport NOT NULL,
    value double precision NOT NULL,
    unit character varying(10) NOT NULL,
    observed_on date NOT NULL,
    effort_basis effort_basis NOT NULL,
    duration_s integer,
    distance_m double precision,
    protocol_id character varying(80),
    prior_work prior_work_bucket NOT NULL,
    prior_work_minutes integer,
    prior_work_kj double precision,
    comparison_key character varying(64) NOT NULL,
    source_type capability_source_type NOT NULL,
    evidence_ref json,
    evidence_key character varying(64) NOT NULL,
    evidence_summary character varying(500),
    conditions json,
    quality protocol_quality NOT NULL,
    outlier_status outlier_status NOT NULL,
    n_supporting integer,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_cap_obs_effort_basis CHECK ((effort_basis = 'FIXED_DURATION' AND duration_s IS NOT NULL AND distance_m IS NULL) OR (effort_basis = 'FIXED_DISTANCE' AND distance_m IS NOT NULL AND duration_s IS NULL)),
    CONSTRAINT ck_cap_obs_measure_sport CHECK ((measure_id = 'SUSTAINED_POWER' AND sport = 'CYCLING' AND effort_basis = 'FIXED_DURATION') OR (measure_id = 'SUSTAINED_SPEED' AND sport = 'RUNNING' AND effort_basis = 'FIXED_DISTANCE') OR (measure_id = 'SUSTAINED_SWIM_SPEED' AND sport = 'SWIMMING' AND effort_basis = 'FIXED_DISTANCE')),
    CONSTRAINT ck_cap_obs_measure_unit CHECK ((measure_id = 'SUSTAINED_POWER' AND unit = 'W') OR (measure_id IN ('SUSTAINED_SPEED', 'SUSTAINED_SWIM_SPEED') AND unit = 'm/s')),
    CONSTRAINT ck_cap_obs_prior_work_minutes CHECK ((prior_work = 'UNKNOWN') = (prior_work_minutes IS NULL)),
    CONSTRAINT ck_cap_obs_prior_work_kj CHECK (NOT (prior_work = 'UNKNOWN' AND prior_work_kj IS NOT NULL)),
    CONSTRAINT ck_cap_obs_value_positive CHECK (value > 0),
    CONSTRAINT capability_observations_pkey PRIMARY KEY (id),
    CONSTRAINT ux_cap_obs_evidence_key UNIQUE (athlete_id, evidence_key),
    CONSTRAINT ux_cap_obs_athlete_id UNIQUE (athlete_id, id),
    CONSTRAINT capability_observations_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_cap_obs_comparison ON capability_observations USING btree (athlete_id, measure_id, comparison_key, observed_on);
CREATE INDEX ix_cap_obs_observed_on ON capability_observations USING btree (observed_on);
CREATE INDEX ix_capability_observations_athlete_id ON capability_observations USING btree (athlete_id);
ALTER TABLE capability_observations ENABLE ROW LEVEL SECURITY;
ALTER TABLE capability_observations FORCE ROW LEVEL SECURITY;
CREATE POLICY capability_observations_tenant_isolation ON capability_observations USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));
CREATE CONSTRAINT TRIGGER bump_athlete_data_version AFTER INSERT OR UPDATE OR DELETE ON capability_observations DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION bump_athlete_data_version('athlete_id');
"""


def upgrade() -> None:
    op.execute("DROP TABLE capability_observations")
    for name, _labels in _TYPES:
        op.execute(f"DROP TYPE {name}")


def downgrade() -> None:
    for name, labels in _TYPES:
        values = ", ".join(f"'{label}'" for label in labels)
        op.execute(f"CREATE TYPE {name} AS ENUM ({values})")
    op.execute(_RECREATE_SQL)
