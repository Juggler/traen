"""drop the capability assessments and the session assessments

Revision ID: e8a6c2d54f76
Revises: d7f5b1c43e65
Create Date: 2026-10-31

Agent judgments with no producer left (#590, #592). The capability ledger keeps
``capability_observations``, which is measured evidence and untouched here: the two foreign keys
into it leave with these tables, and the capability refresh stopped reading them in this PR. So
does the snapshot trigger and its function, the only trigger on these tables.
``session_assessments.raw_activity_id`` points at the kept ``raw_activities``: dropping the child
changes nothing there. ``plan_revisions``' foreign key into the assessments went first
(``e3a1c7d09f21``), so that migration goes with this one if this group is declined.

    capability_target_assessments 5 · capability_assessment_evidence 0 · session_assessments 126 ·
    session_assessment_implication_consumptions 83

Dropped from the verified export, on the owner's sign-off (worklog D4, D11): every row is in
``C:/Users/lukad/traen-exports/2026-10-28/tables/`` (``MANIFEST.md``: per-file row counts and
sha256, and the freeze baseline of each table's write counters). No foreign key crosses from these
tables into another group of the drop list, so this group can be declined alone.

The downgrade recreates the tables EMPTY, as they stood at ``fbecbbc02c79`` (structure, not values:
the ``c3f9a1d7e2b4`` / ``f7c2a9e4b1d3`` precedent) with their indexes, constraints and row-level
security. The migration tests downgrade below this revision, and older downgrades drop these
tables' indexes by name. The rows come back only from the export.

Stacked on the current head (never an edit of an existing migration: every migration on ``main``
has already run against production).
"""

from __future__ import annotations

from alembic import op

revision: str = "e8a6c2d54f76"
down_revision: str | None = "d7f5b1c43e65"
branch_labels: str | None = None
depends_on: str | None = None

#: Children before the tables they reference.
_TABLES = (
    "capability_assessment_evidence",
    "capability_target_assessments",
    "session_assessment_implication_consumptions",
    "session_assessments",
)

_RECREATE_SQL = r"""
CREATE FUNCTION capability_assessment_snapshot_coherent() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE obs capability_observations%ROWTYPE;
BEGIN
    IF NEW.current_observation_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT * INTO obs FROM capability_observations
        WHERE id = NEW.current_observation_id AND athlete_id = NEW.athlete_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'assessment %: cited observation % does not belong to this athlete',
            NEW.id, NEW.current_observation_id;
    END IF;
    IF NEW.current_source_type IS DISTINCT FROM lower(obs.source_type::text) THEN
        RAISE EXCEPTION 'assessment %: current_source_type=% contradicts cited observation (%)',
            NEW.id, NEW.current_source_type, lower(obs.source_type::text);
    END IF;
    IF NEW.current_value IS DISTINCT FROM obs.value THEN
        RAISE EXCEPTION 'assessment %: current_value=% contradicts cited observation (%)',
            NEW.id, NEW.current_value, obs.value;
    END IF;
    IF NEW.current_observed_on IS DISTINCT FROM obs.observed_on THEN
        RAISE EXCEPTION 'assessment %: current_observed_on=% contradicts cited observation (%)',
            NEW.id, NEW.current_observed_on, obs.observed_on;
    END IF;
    IF NEW.measure_id IS DISTINCT FROM obs.measure_id THEN
        RAISE EXCEPTION 'assessment %: measure_id contradicts cited observation', NEW.id;
    END IF;
    IF NEW.comparison_key IS DISTINCT FROM obs.comparison_key THEN
        RAISE EXCEPTION 'assessment %: comparison_key=% contradicts cited observation (%)',
            NEW.id, NEW.comparison_key, obs.comparison_key;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TABLE capability_target_assessments (
    id text NOT NULL,
    race_id text NOT NULL,
    target_id text NOT NULL,
    race_name text NOT NULL,
    race_date date NOT NULL,
    measure_id capability_measure_id NOT NULL,
    sport anchor_sport NOT NULL,
    comparison_key character varying(64) NOT NULL,
    required_value double precision NOT NULL,
    required_basis text NOT NULL,
    current_value double precision,
    current_observed_on date,
    current_source_type text,
    current_observation_id uuid,
    trend_evidence text NOT NULL,
    trend_direction text NOT NULL,
    trend_magnitude text NOT NULL,
    trend_horizon text NOT NULL,
    trend_slope_per_30d double precision,
    range_centre double precision,
    range_low double precision,
    range_high double precision,
    verdict text NOT NULL,
    limiter text,
    evidence_refs json NOT NULL,
    evidence_md text,
    next_evidence text,
    assessed_by text NOT NULL,
    assessed_on date NOT NULL,
    created_at text NOT NULL,
    outcome_value double precision,
    outcome_observed_on date,
    outcome_source text,
    outcome_scored_at text,
    within_range boolean,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT ck_cta_basis CHECK ((required_basis = ANY (ARRAY['athlete_stated'::text, 'result_derived'::text, 'course_derived'::text, 'coach_derived'::text]))),
    CONSTRAINT ck_cta_limiter_required CHECK ((NOT ((verdict = ANY (ARRAY['unsupported'::text, 'contradicted'::text])) AND (limiter IS NULL)))),
    CONSTRAINT ck_cta_met_needs_current CHECK ((NOT ((verdict = 'met'::text) AND ((current_observation_id IS NULL) OR (current_value IS NULL))))),
    CONSTRAINT ck_cta_met_source CHECK ((NOT ((verdict = 'met'::text) AND ((current_source_type IS NULL) OR (current_source_type <> ALL (ARRAY['race'::text, 'field_test'::text, 'key_session'::text])))))),
    CONSTRAINT ck_cta_needs_observation CHECK ((NOT ((verdict <> 'insufficient_evidence'::text) AND (current_observation_id IS NULL)))),
    CONSTRAINT ck_cta_outcome_pair CHECK ((NOT ((within_range IS NOT NULL) AND (outcome_value IS NULL)))),
    CONSTRAINT ck_cta_verdict CHECK ((verdict = ANY (ARRAY['met'::text, 'plausible'::text, 'unsupported'::text, 'contradicted'::text, 'insufficient_evidence'::text]))),
    CONSTRAINT capability_target_assessments_pkey PRIMARY KEY (id),
    CONSTRAINT ux_cta_athlete_id UNIQUE (athlete_id, id),
    CONSTRAINT capability_target_assessments_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE,
    CONSTRAINT fk_cta_current_observation FOREIGN KEY (athlete_id, current_observation_id) REFERENCES capability_observations(athlete_id, id)
);
CREATE INDEX ix_capability_target_assessments_athlete_id ON capability_target_assessments USING btree (athlete_id);
CREATE INDEX ix_capability_target_assessments_created_at ON capability_target_assessments USING btree (created_at);
CREATE INDEX ix_cta_race ON capability_target_assessments USING btree (athlete_id, race_id);
CREATE INDEX ix_cta_target ON capability_target_assessments USING btree (athlete_id, target_id, assessed_on);
CREATE INDEX ix_cta_unscored ON capability_target_assessments USING btree (athlete_id, outcome_scored_at);
CREATE TRIGGER capability_assessment_snapshot_coherent BEFORE INSERT OR UPDATE ON capability_target_assessments FOR EACH ROW EXECUTE FUNCTION capability_assessment_snapshot_coherent();
ALTER TABLE ONLY capability_target_assessments FORCE ROW LEVEL SECURITY;
ALTER TABLE capability_target_assessments ENABLE ROW LEVEL SECURITY;
CREATE POLICY capability_target_assessments_tenant_isolation ON capability_target_assessments USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE capability_assessment_evidence (
    assessment_id text NOT NULL,
    observation_id uuid NOT NULL,
    note text,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT capability_assessment_evidence_pkey PRIMARY KEY (assessment_id, observation_id),
    CONSTRAINT capability_assessment_evidence_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE,
    CONSTRAINT fk_cae_assessment FOREIGN KEY (athlete_id, assessment_id) REFERENCES capability_target_assessments(athlete_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_cae_observation FOREIGN KEY (athlete_id, observation_id) REFERENCES capability_observations(athlete_id, id)
);
CREATE INDEX ix_cae_observation ON capability_assessment_evidence USING btree (athlete_id, observation_id);
CREATE INDEX ix_capability_assessment_evidence_athlete_id ON capability_assessment_evidence USING btree (athlete_id);
ALTER TABLE ONLY capability_assessment_evidence FORCE ROW LEVEL SECURITY;
ALTER TABLE capability_assessment_evidence ENABLE ROW LEVEL SECURITY;
CREATE POLICY capability_assessment_evidence_tenant_isolation ON capability_assessment_evidence USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE session_assessments (
    id uuid NOT NULL,
    raw_activity_id uuid NOT NULL,
    revision integer NOT NULL,
    trigger text NOT NULL,
    trigger_ref text,
    run_id text,
    author text NOT NULL,
    reason text,
    snapshot jsonb NOT NULL,
    record jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT ck_session_assessment_revision_positive CHECK ((revision >= 1)),
    CONSTRAINT ck_session_assessment_trigger CHECK ((trigger = ANY (ARRAY['sync'::text, 'session_report'::text, 'comment'::text, 'answer'::text, 'wellness_next_morning'::text, 'superseded'::text, 'operator'::text]))),
    CONSTRAINT session_assessments_pkey PRIMARY KEY (id),
    CONSTRAINT uq_session_assessment_revision UNIQUE (athlete_id, raw_activity_id, revision),
    CONSTRAINT session_assessments_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE,
    CONSTRAINT session_assessments_raw_activity_id_fkey FOREIGN KEY (raw_activity_id) REFERENCES raw_activities(id) ON DELETE CASCADE
);
CREATE INDEX ix_session_assessments_athlete_id ON session_assessments USING btree (athlete_id);
ALTER TABLE ONLY session_assessments FORCE ROW LEVEL SECURITY;
ALTER TABLE session_assessments ENABLE ROW LEVEL SECURITY;
CREATE POLICY session_assessments_tenant_isolation ON session_assessments USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE session_assessment_implication_consumptions (
    id uuid NOT NULL,
    session_assessment_id uuid NOT NULL,
    implication_index integer NOT NULL,
    owner text NOT NULL,
    kind text NOT NULL,
    run_id text NOT NULL,
    consumed_at timestamp with time zone DEFAULT now() NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT ck_implication_consumption_index CHECK ((implication_index >= 0)),
    CONSTRAINT session_assessment_implication_consumptions_pkey PRIMARY KEY (id),
    CONSTRAINT uq_implication_consumption_once UNIQUE (athlete_id, session_assessment_id, implication_index),
    CONSTRAINT session_assessment_implication_consu_session_assessment_id_fkey FOREIGN KEY (session_assessment_id) REFERENCES session_assessments(id) ON DELETE CASCADE,
    CONSTRAINT session_assessment_implication_consumptions_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_session_assessment_implication_consumptions_athlete_id ON session_assessment_implication_consumptions USING btree (athlete_id);
ALTER TABLE ONLY session_assessment_implication_consumptions FORCE ROW LEVEL SECURITY;
ALTER TABLE session_assessment_implication_consumptions ENABLE ROW LEVEL SECURITY;
CREATE POLICY session_assessment_implication_consumptions_tenant_isolation ON session_assessment_implication_consumptions USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));
"""


def upgrade() -> None:
    for table in _TABLES:
        op.drop_table(table)
    op.execute("DROP FUNCTION capability_assessment_snapshot_coherent()")


def downgrade() -> None:
    op.execute(_RECREATE_SQL)
