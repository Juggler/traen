"""drop the health screens and the illness episodes

Revision ID: b1d9f5a87ca9
Revises: a0c8e4f76b98
Create Date: 2026-10-31

The illness and health-screen forms are gone (D5, #586) and their stores with #592; the Stats season
map's illness read left with them. Only the weekly screens hold rows.

    health_screens 10 · health_screen_problems 0 · illness_episodes 0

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

revision: str = "b1d9f5a87ca9"
down_revision: str | None = "a0c8e4f76b98"
branch_labels: str | None = None
depends_on: str | None = None

#: Children before the tables they reference.
_TABLES = (
    "health_screen_problems",
    "health_screens",
    "illness_episodes",
)

_RECREATE_SQL = r"""
CREATE TABLE health_screens (
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    iso_week text NOT NULL,
    source text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_health_screen_source CHECK ((source = ANY (ARRAY['dashboard'::text, 'chat'::text, 'mcp'::text]))),
    CONSTRAINT health_screens_pkey PRIMARY KEY (athlete_id, iso_week),
    CONSTRAINT health_screens_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
ALTER TABLE ONLY health_screens FORCE ROW LEVEL SECURITY;
ALTER TABLE health_screens ENABLE ROW LEVEL SECURITY;
CREATE POLICY health_screens_tenant_isolation ON health_screens USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE health_screen_problems (
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    iso_week text NOT NULL,
    ordinal integer NOT NULL,
    problem_type text NOT NULL,
    location text,
    participation integer NOT NULL,
    training_volume integer,
    performance integer,
    symptoms integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_health_problem_ordinal CHECK ((ordinal >= 0)),
    CONSTRAINT ck_health_problem_participation CHECK (((participation >= 0) AND (participation <= 3))),
    CONSTRAINT ck_health_problem_performance CHECK (((performance IS NULL) OR ((performance >= 0) AND (performance <= 3)))),
    CONSTRAINT ck_health_problem_skip_matches_item1 CHECK (((participation = 3) = (training_volume IS NULL))),
    CONSTRAINT ck_health_problem_skip_pair CHECK (((training_volume IS NULL) = (performance IS NULL))),
    CONSTRAINT ck_health_problem_symptoms CHECK (((symptoms >= 0) AND (symptoms <= 3))),
    CONSTRAINT ck_health_problem_type CHECK ((problem_type = ANY (ARRAY['injury'::text, 'illness'::text, 'mental_health'::text]))),
    CONSTRAINT ck_health_problem_volume CHECK (((training_volume IS NULL) OR ((training_volume >= 0) AND (training_volume <= 3)))),
    CONSTRAINT health_screen_problems_pkey PRIMARY KEY (athlete_id, iso_week, ordinal),
    CONSTRAINT health_screen_problems_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE,
    CONSTRAINT health_screen_problems_athlete_id_iso_week_fkey FOREIGN KEY (athlete_id, iso_week) REFERENCES health_screens(athlete_id, iso_week) ON DELETE CASCADE
);
CREATE INDEX ix_health_screen_problems_week ON health_screen_problems USING btree (athlete_id, iso_week);
ALTER TABLE ONLY health_screen_problems FORCE ROW LEVEL SECURITY;
ALTER TABLE health_screen_problems ENABLE ROW LEVEL SECURITY;
CREATE POLICY health_screen_problems_tenant_isolation ON health_screen_problems USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE illness_episodes (
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    id text NOT NULL,
    onset_date date NOT NULL,
    resolved_date date,
    returned_date date,
    symptoms text NOT NULL,
    systemic text NOT NULL,
    fever text NOT NULL,
    respiratory text NOT NULL,
    gastrointestinal text NOT NULL,
    restriction text NOT NULL,
    restriction_note text,
    relapse_of text,
    source text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_by text,
    return_challenge_on date,
    challenge_outcome text,
    challenge_checked_on date,
    relapse_watch_through date,
    CONSTRAINT ck_illness_challenge_outcome CHECK (((challenge_outcome IS NULL) OR (challenge_outcome = ANY (ARRAY['clean'::text, 'abnormal'::text])))),
    CONSTRAINT ck_illness_fever CHECK ((fever = ANY (ARRAY['yes'::text, 'no'::text, 'unknown'::text]))),
    CONSTRAINT ck_illness_gastrointestinal CHECK ((gastrointestinal = ANY (ARRAY['yes'::text, 'no'::text, 'unknown'::text]))),
    CONSTRAINT ck_illness_id_prefix CHECK ((id ~~ 'il\_%'::text)),
    CONSTRAINT ck_illness_outcome_checked_on CHECK (((challenge_outcome IS NULL) = (challenge_checked_on IS NULL))),
    CONSTRAINT ck_illness_outcome_has_challenge CHECK (((challenge_outcome IS NULL) OR (return_challenge_on IS NOT NULL))),
    CONSTRAINT ck_illness_relapse_self CHECK (((relapse_of IS NULL) OR (relapse_of <> id))),
    CONSTRAINT ck_illness_resolved_after_onset CHECK (((resolved_date IS NULL) OR (resolved_date >= onset_date))),
    CONSTRAINT ck_illness_resolved_after_returned CHECK (((resolved_date IS NULL) OR (returned_date IS NULL) OR (resolved_date >= returned_date))),
    CONSTRAINT ck_illness_resolved_has_no_restriction CHECK (((resolved_date IS NULL) OR (restriction = 'none'::text))),
    CONSTRAINT ck_illness_respiratory CHECK ((respiratory = ANY (ARRAY['yes'::text, 'no'::text, 'unknown'::text]))),
    CONSTRAINT ck_illness_restriction CHECK ((restriction = ANY (ARRAY['none'::text, 'reduced'::text, 'stopped'::text]))),
    CONSTRAINT ck_illness_returned_after_onset CHECK (((returned_date IS NULL) OR (returned_date >= onset_date))),
    CONSTRAINT ck_illness_source CHECK ((source = ANY (ARRAY['dashboard'::text, 'chat'::text, 'health_screen'::text, 'routine'::text, 'mcp'::text]))),
    CONSTRAINT ck_illness_symptoms_nonblank CHECK ((length(btrim(symptoms)) > 0)),
    CONSTRAINT ck_illness_systemic CHECK ((systemic = ANY (ARRAY['systemic'::text, 'localized'::text, 'unclear'::text]))),
    CONSTRAINT illness_episodes_pkey PRIMARY KEY (athlete_id, id),
    CONSTRAINT fk_illness_relapse_of FOREIGN KEY (athlete_id, relapse_of) REFERENCES illness_episodes(athlete_id, id) ON DELETE SET NULL,
    CONSTRAINT illness_episodes_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_illness_episodes_onset ON illness_episodes USING btree (athlete_id, onset_date);
CREATE UNIQUE INDEX uq_illness_one_open_per_athlete ON illness_episodes USING btree (athlete_id) WHERE (resolved_date IS NULL);
ALTER TABLE ONLY illness_episodes FORCE ROW LEVEL SECURITY;
ALTER TABLE illness_episodes ENABLE ROW LEVEL SECURITY;
CREATE POLICY illness_episodes_tenant_isolation ON illness_episodes USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));
"""


def upgrade() -> None:
    for table in _TABLES:
        op.drop_table(table)


def downgrade() -> None:
    op.execute(_RECREATE_SQL)
