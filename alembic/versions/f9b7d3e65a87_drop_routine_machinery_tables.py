"""drop the routine machinery tables

Revision ID: f9b7d3e65a87
Revises: e8a6c2d54f76
Create Date: 2026-10-31

The routines' runs, their signals, obligations and directives, the Sunday chain, the GitHub
reports, the knowledge counts, the health holds, the load-watch flags and the race records. The
routines stopped on 2026-10-29 (#575, the Scaleway Jobs destroyed) and their code went with #590 and
#592. These tables hold no foreign key but the one to ``athletes``.

    obligations 45 · routine_runs 371 · routine_signals 34 · routine_directives 8 ·
    sunday_chain_stages 5 · github_reports 12 · knowledge_counts 10 · health_holds 0 ·
    load_watch_flags 0 · race_records 0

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

revision: str = "f9b7d3e65a87"
down_revision: str | None = "e8a6c2d54f76"
branch_labels: str | None = None
depends_on: str | None = None

#: Children before the tables they reference.
_TABLES = (
    "obligations",
    "routine_runs",
    "routine_signals",
    "routine_directives",
    "sunday_chain_stages",
    "github_reports",
    "knowledge_counts",
    "health_holds",
    "load_watch_flags",
    "race_records",
)

_RECREATE_SQL = r"""
CREATE TABLE obligations (
    id text NOT NULL,
    kind text NOT NULL,
    owner text NOT NULL,
    source_key text NOT NULL,
    reason text NOT NULL,
    created_by text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    due_at timestamp with time zone NOT NULL,
    not_before timestamp with time zone,
    delivered_at timestamp with time zone,
    delivered_run_id text,
    status text DEFAULT 'open'::text NOT NULL,
    disposition text,
    disposition_note text,
    disposed_at timestamp with time zone,
    disposed_by text,
    disposed_run_id text,
    next_trigger date,
    successor_id text,
    detail jsonb,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT ck_obligation_disposed_has_disposition CHECK (((status = 'open'::text) = (disposition IS NULL))),
    CONSTRAINT ck_obligation_disposition CHECK (((disposition IS NULL) OR (disposition = ANY (ARRAY['keep'::text, 'revise'::text, 'supersede'::text, 'retire'::text, 'request_evidence'::text, 'defer'::text, 'pass_on'::text])))),
    CONSTRAINT ck_obligation_status CHECK ((status = ANY (ARRAY['open'::text, 'disposed'::text]))),
    CONSTRAINT obligations_pkey PRIMARY KEY (id),
    CONSTRAINT uq_obligation_source UNIQUE (athlete_id, source_key),
    CONSTRAINT obligations_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_obligations_athlete_id ON obligations USING btree (athlete_id);
CREATE INDEX ix_obligations_owner ON obligations USING btree (owner);
CREATE INDEX ix_obligations_status ON obligations USING btree (status);
ALTER TABLE ONLY obligations FORCE ROW LEVEL SECURITY;
ALTER TABLE obligations ENABLE ROW LEVEL SECURITY;
CREATE POLICY obligations_tenant_isolation ON obligations USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE routine_runs (
    id text NOT NULL,
    routine text NOT NULL,
    ok boolean NOT NULL,
    num_turns integer,
    cost_usd double precision,
    error text,
    ran_at text NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    session_id text,
    num_tool_calls integer DEFAULT 0 NOT NULL,
    duration_ms integer,
    sdk_duration_ms integer,
    api_duration_ms integer,
    stop_reason text,
    tool_timeline jsonb,
    result_summary text,
    subject_key text,
    seq bigint NOT NULL,
    missing_results jsonb,
    run_key text,
    anchor date,
    obligation_ids jsonb,
    context_chars jsonb,
    CONSTRAINT routine_runs_pkey PRIMARY KEY (id),
    CONSTRAINT routine_runs_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
ALTER TABLE routine_runs ALTER COLUMN seq ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME routine_runs_seq_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);
CREATE INDEX ix_routine_runs_athlete_id ON routine_runs USING btree (athlete_id);
CREATE INDEX ix_routine_runs_ran_at ON routine_runs USING btree (ran_at);
CREATE INDEX ix_routine_runs_routine ON routine_runs USING btree (routine);
CREATE INDEX ix_routine_runs_run_key ON routine_runs USING btree (run_key);
CREATE INDEX ix_routine_runs_subject_key ON routine_runs USING btree (subject_key);
ALTER TABLE ONLY routine_runs FORCE ROW LEVEL SECURITY;
ALTER TABLE routine_runs ENABLE ROW LEVEL SECURITY;
CREATE POLICY routine_runs_tenant_isolation ON routine_runs USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE routine_signals (
    id text NOT NULL,
    target_routine text NOT NULL,
    reason text NOT NULL,
    created_by text NOT NULL,
    created_at text NOT NULL,
    consumed_at text,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    availability_change jsonb,
    obligation_source text,
    CONSTRAINT routine_signals_pkey PRIMARY KEY (id),
    CONSTRAINT routine_signals_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_routine_signals_athlete_id ON routine_signals USING btree (athlete_id);
CREATE INDEX ix_routine_signals_created_at ON routine_signals USING btree (created_at);
CREATE INDEX ix_routine_signals_target_routine ON routine_signals USING btree (target_routine);
ALTER TABLE ONLY routine_signals FORCE ROW LEVEL SECURITY;
ALTER TABLE routine_signals ENABLE ROW LEVEL SECURITY;
CREATE POLICY routine_signals_tenant_isolation ON routine_signals USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE routine_directives (
    id text NOT NULL,
    routine text NOT NULL,
    text text NOT NULL,
    active boolean DEFAULT true NOT NULL,
    created_at text NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT routine_directives_pkey PRIMARY KEY (id),
    CONSTRAINT routine_directives_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_routine_directives_athlete_id ON routine_directives USING btree (athlete_id);
CREATE INDEX ix_routine_directives_routine ON routine_directives USING btree (routine);
ALTER TABLE ONLY routine_directives FORCE ROW LEVEL SECURITY;
ALTER TABLE routine_directives ENABLE ROW LEVEL SECURITY;
CREATE POLICY routine_directives_tenant_isolation ON routine_directives USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE sunday_chain_stages (
    id text NOT NULL,
    anchor date NOT NULL,
    stage text NOT NULL,
    "position" integer NOT NULL,
    outcome text DEFAULT 'pending'::text NOT NULL,
    run_key text,
    run_ids jsonb DEFAULT '[]'::jsonb NOT NULL,
    decision_ids jsonb DEFAULT '[]'::jsonb NOT NULL,
    flags jsonb DEFAULT '[]'::jsonb NOT NULL,
    detail text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    ended_at timestamp with time zone,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT ck_sunday_chain_stage_outcome CHECK ((outcome = ANY (ARRAY['pending'::text, 'completed'::text, 'not_due'::text, 'awaiting_athlete'::text, 'failed_with_fallback'::text, 'blocking'::text]))),
    CONSTRAINT sunday_chain_stages_pkey PRIMARY KEY (id),
    CONSTRAINT uq_sunday_chain_stage UNIQUE (athlete_id, anchor, stage),
    CONSTRAINT sunday_chain_stages_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_sunday_chain_stages_anchor ON sunday_chain_stages USING btree (anchor);
CREATE INDEX ix_sunday_chain_stages_athlete_id ON sunday_chain_stages USING btree (athlete_id);
ALTER TABLE ONLY sunday_chain_stages FORCE ROW LEVEL SECURITY;
ALTER TABLE sunday_chain_stages ENABLE ROW LEVEL SECURITY;
CREATE POLICY sunday_chain_stages_tenant_isolation ON sunday_chain_stages USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE github_reports (
    id text NOT NULL,
    key text NOT NULL,
    kind text NOT NULL,
    owner text NOT NULL,
    state text DEFAULT 'open'::text NOT NULL,
    close_reason text,
    close_note text,
    closed_at timestamp with time zone,
    closed_by text,
    issue_number integer,
    issue_url text,
    issue_state text DEFAULT 'none'::text NOT NULL,
    occurrences jsonb DEFAULT '[]'::jsonb NOT NULL,
    posted jsonb DEFAULT '[]'::jsonb NOT NULL,
    first_seen_at timestamp with time zone DEFAULT now() NOT NULL,
    last_seen_at timestamp with time zone DEFAULT now() NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT ck_github_report_close_reason CHECK (((close_reason IS NULL) OR (close_reason = ANY (ARRAY['completed'::text, 'retired'::text])))),
    CONSTRAINT ck_github_report_closed_has_reason CHECK (((state = 'closed'::text) = (close_reason IS NOT NULL))),
    CONSTRAINT ck_github_report_issue_state CHECK ((issue_state = ANY (ARRAY['none'::text, 'open'::text, 'closed'::text, 'unknown'::text]))),
    CONSTRAINT ck_github_report_kind CHECK ((kind = ANY (ARRAY['run'::text, 'obligation'::text, 'counts'::text]))),
    CONSTRAINT ck_github_report_state CHECK ((state = ANY (ARRAY['open'::text, 'closed'::text]))),
    CONSTRAINT github_reports_pkey PRIMARY KEY (id),
    CONSTRAINT uq_github_report_key UNIQUE (athlete_id, key),
    CONSTRAINT github_reports_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_github_reports_athlete_id ON github_reports USING btree (athlete_id);
CREATE INDEX ix_github_reports_state ON github_reports USING btree (state);
ALTER TABLE ONLY github_reports FORCE ROW LEVEL SECURITY;
ALTER TABLE github_reports ENABLE ROW LEVEL SECURITY;
CREATE POLICY github_reports_tenant_isolation ON github_reports USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE knowledge_counts (
    id text NOT NULL,
    week date NOT NULL,
    counts jsonb NOT NULL,
    taken_at timestamp with time zone DEFAULT now() NOT NULL,
    posted_at timestamp with time zone,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT knowledge_counts_pkey PRIMARY KEY (id),
    CONSTRAINT uq_knowledge_counts_week UNIQUE (athlete_id, week),
    CONSTRAINT knowledge_counts_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_knowledge_counts_athlete_id ON knowledge_counts USING btree (athlete_id);
ALTER TABLE ONLY knowledge_counts FORCE ROW LEVEL SECURITY;
ALTER TABLE knowledge_counts ENABLE ROW LEVEL SECURITY;
CREATE POLICY knowledge_counts_tenant_isolation ON knowledge_counts USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE health_holds (
    id text NOT NULL,
    report_key text NOT NULL,
    rung text NOT NULL,
    held_from date NOT NULL,
    opened_by text NOT NULL,
    what text NOT NULL,
    obligation_id text NOT NULL,
    status text DEFAULT 'open'::text NOT NULL,
    opened_at timestamp with time zone DEFAULT now() NOT NULL,
    released_at timestamp with time zone,
    released_by text,
    release_note text,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT ck_health_hold_released_at CHECK (((status = 'released'::text) = (released_at IS NOT NULL))),
    CONSTRAINT ck_health_hold_rung CHECK ((rung = ANY (ARRAY['injury'::text, 'illness'::text]))),
    CONSTRAINT ck_health_hold_status CHECK ((status = ANY (ARRAY['open'::text, 'released'::text]))),
    CONSTRAINT health_holds_pkey PRIMARY KEY (id),
    CONSTRAINT uq_health_hold_report_rung UNIQUE (athlete_id, report_key, rung),
    CONSTRAINT health_holds_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_health_holds_athlete_id ON health_holds USING btree (athlete_id);
CREATE INDEX ix_health_holds_status ON health_holds USING btree (status);
ALTER TABLE ONLY health_holds FORCE ROW LEVEL SECURITY;
ALTER TABLE health_holds ENABLE ROW LEVEL SECURITY;
CREATE POLICY health_holds_tenant_isolation ON health_holds USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE load_watch_flags (
    id text NOT NULL,
    trend_key text NOT NULL,
    direction text NOT NULL,
    kind text NOT NULL,
    opened_on date NOT NULL,
    last_seen_on date NOT NULL,
    summary text NOT NULL,
    evidence jsonb NOT NULL,
    status text DEFAULT 'open'::text NOT NULL,
    verdict text,
    verdict_note text,
    verdict_by text,
    verdict_run_key text,
    answered_at timestamp with time zone,
    obligation_ids jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT ck_load_watch_answered CHECK (((status = 'answered'::text) = ((verdict IS NOT NULL) AND (verdict_note IS NOT NULL) AND (answered_at IS NOT NULL)))),
    CONSTRAINT ck_load_watch_direction CHECK ((direction = ANY (ARRAY['overload'::text, 'understimulus'::text, 'energy'::text]))),
    CONSTRAINT ck_load_watch_status CHECK ((status = ANY (ARRAY['open'::text, 'answered'::text]))),
    CONSTRAINT ck_load_watch_verdict CHECK (((verdict IS NULL) OR (verdict = ANY (ARRAY['stands'::text, 'deload'::text, 'add_load'::text, 'talk'::text, 'refer'::text, 'block'::text, 'season'::text])))),
    CONSTRAINT load_watch_flags_pkey PRIMARY KEY (id),
    CONSTRAINT load_watch_flags_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_load_watch_flags_athlete_id ON load_watch_flags USING btree (athlete_id);
CREATE INDEX ix_load_watch_flags_status ON load_watch_flags USING btree (status);
CREATE INDEX ix_load_watch_flags_trend_key ON load_watch_flags USING btree (trend_key);
CREATE UNIQUE INDEX uq_load_watch_open_trend ON load_watch_flags USING btree (athlete_id, trend_key) WHERE (status = 'open'::text);
ALTER TABLE ONLY load_watch_flags FORCE ROW LEVEL SECURITY;
ALTER TABLE load_watch_flags ENABLE ROW LEVEL SECURITY;
CREATE POLICY load_watch_flags_tenant_isolation ON load_watch_flags USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE race_records (
    id text NOT NULL,
    race_id text NOT NULL,
    race_name text NOT NULL,
    race_date date NOT NULL,
    priority text NOT NULL,
    kind text NOT NULL,
    body jsonb NOT NULL,
    author text NOT NULL,
    run_id text,
    run_key text,
    superseded_by text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT ck_race_record_kind CHECK ((kind = ANY (ARRAY['week_check'::text, 'plan'::text, 'debrief'::text]))),
    CONSTRAINT ck_race_record_priority CHECK ((priority = ANY (ARRAY['A'::text, 'B'::text, 'C'::text]))),
    CONSTRAINT race_records_pkey PRIMARY KEY (id),
    CONSTRAINT race_records_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_race_records_athlete_id ON race_records USING btree (athlete_id);
CREATE INDEX ix_race_records_race_id ON race_records USING btree (race_id);
ALTER TABLE ONLY race_records FORCE ROW LEVEL SECURITY;
ALTER TABLE race_records ENABLE ROW LEVEL SECURITY;
CREATE POLICY race_records_tenant_isolation ON race_records USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));
"""


def upgrade() -> None:
    for table in _TABLES:
        op.drop_table(table)


def downgrade() -> None:
    op.execute(_RECREATE_SQL)
