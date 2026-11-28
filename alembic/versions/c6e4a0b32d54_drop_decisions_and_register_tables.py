"""drop the decisions ledger, the plan decisions and the question register

Revision ID: c6e4a0b32d54
Revises: b5d3f9a21c43
Create Date: 2026-10-31

The decisions ledger, the plan decision records and the question register were the in-app agents'
bookkeeping; the machinery went with #590 and #592. ``question_register.question_id`` points at the
kept ``questions`` table (SET NULL): dropping the child leaves every question and answer as it is.

    decisions 8 · plan_decisions 13 · question_register 31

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

revision: str = "c6e4a0b32d54"
down_revision: str | None = "b5d3f9a21c43"
branch_labels: str | None = None
depends_on: str | None = None

#: Children before the tables they reference.
_TABLES = (
    "decisions",
    "plan_decisions",
    "question_register",
)

_RECREATE_SQL = r"""
CREATE TABLE decisions (
    id text NOT NULL,
    layer text NOT NULL,
    mode text NOT NULL,
    status text NOT NULL,
    title text NOT NULL,
    context_md text NOT NULL,
    options json NOT NULL,
    default_option text,
    expires_on text,
    origin text NOT NULL,
    resume_routine text NOT NULL,
    answer json,
    answered_at text,
    applied_at text,
    applied_note text,
    superseded_by text,
    created_at text NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    run_id text,
    run_key text,
    staged jsonb,
    CONSTRAINT ck_decisions_ask_default CHECK ((NOT ((mode = 'ask'::text) AND (layer = 'training'::text) AND ((default_option IS NULL) OR (expires_on IS NULL))))),
    CONSTRAINT ck_decisions_converse_shape CHECK ((NOT ((mode = 'converse'::text) AND ((default_option IS NOT NULL) OR (expires_on IS NOT NULL))))),
    CONSTRAINT ck_decisions_goal_no_default CHECK ((NOT ((layer = 'goal'::text) AND ((default_option IS NOT NULL) OR (expires_on IS NOT NULL))))),
    CONSTRAINT ck_decisions_layer CHECK ((layer = ANY (ARRAY['training'::text, 'goal'::text]))),
    CONSTRAINT ck_decisions_mode CHECK ((mode = ANY (ARRAY['veto'::text, 'ask'::text, 'converse'::text]))),
    CONSTRAINT ck_decisions_staged_shape CHECK (((staged IS NULL) OR ((layer = 'goal'::text) AND (mode = 'ask'::text)))),
    CONSTRAINT ck_decisions_status CHECK ((status = ANY (ARRAY['open'::text, 'answered'::text, 'applied'::text, 'expired'::text, 'superseded'::text, 'withdrawn'::text]))),
    CONSTRAINT ck_decisions_veto_shape CHECK ((NOT ((mode = 'veto'::text) AND ((layer <> 'training'::text) OR (default_option IS NULL) OR (expires_on IS NULL))))),
    CONSTRAINT decisions_pkey PRIMARY KEY (id),
    CONSTRAINT decisions_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_decisions_athlete_id ON decisions USING btree (athlete_id);
CREATE INDEX ix_decisions_created_at ON decisions USING btree (created_at);
CREATE INDEX ix_decisions_run_id ON decisions USING btree (run_id);
CREATE INDEX ix_decisions_run_key ON decisions USING btree (run_key);
CREATE INDEX ix_decisions_status ON decisions USING btree (status);
ALTER TABLE ONLY decisions FORCE ROW LEVEL SECURITY;
ALTER TABLE decisions ENABLE ROW LEVEL SECURITY;
CREATE POLICY decisions_tenant_isolation ON decisions USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE plan_decisions (
    id text NOT NULL,
    level text NOT NULL,
    subject text NOT NULL,
    owner text NOT NULL,
    purpose text NOT NULL,
    premises jsonb NOT NULL,
    expected_effect text NOT NULL,
    check_date date NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    superseded_by text,
    retired_reason text,
    author text NOT NULL,
    run_id text,
    run_key text,
    recorded_on date NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    retired_by text,
    progression jsonb,
    CONSTRAINT ck_plan_decision_level CHECK ((level = ANY (ARRAY['week'::text, 'key_session'::text, 'block'::text, 'macro'::text]))),
    CONSTRAINT ck_plan_decision_retired_names_who CHECK (((status = 'retired'::text) = (retired_by IS NOT NULL))),
    CONSTRAINT ck_plan_decision_status CHECK ((status = ANY (ARRAY['active'::text, 'superseded'::text, 'retired'::text]))),
    CONSTRAINT ck_plan_decision_superseded_has_successor CHECK (((status = 'superseded'::text) = (superseded_by IS NOT NULL))),
    CONSTRAINT plan_decisions_pkey PRIMARY KEY (id),
    CONSTRAINT plan_decisions_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_plan_decisions_athlete_id ON plan_decisions USING btree (athlete_id);
CREATE INDEX ix_plan_decisions_status ON plan_decisions USING btree (athlete_id, status);
CREATE INDEX ix_plan_decisions_subject ON plan_decisions USING btree (athlete_id, level, subject);
ALTER TABLE ONLY plan_decisions FORCE ROW LEVEL SECURITY;
ALTER TABLE plan_decisions ENABLE ROW LEVEL SECURITY;
CREATE POLICY plan_decisions_tenant_isolation ON plan_decisions USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE question_register (
    id text NOT NULL,
    source_key text NOT NULL,
    question text NOT NULL,
    owner text NOT NULL,
    settled_by text NOT NULL,
    follow_up_on date NOT NULL,
    subject text,
    question_id text,
    answer_state text NOT NULL,
    outcome text DEFAULT 'open'::text NOT NULL,
    outcome_note text,
    settled_at timestamp with time zone,
    created_by text NOT NULL,
    run_key text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    detail jsonb,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT ck_register_answer_state CHECK ((answer_state = ANY (ARRAY['not_asked'::text, 'awaiting'::text, 'answered'::text, 'missing'::text]))),
    CONSTRAINT ck_register_outcome CHECK ((outcome = ANY (ARRAY['open'::text, 'unresolved'::text, 'answered'::text, 'dropped'::text]))),
    CONSTRAINT ck_register_outcome_note CHECK (((outcome = 'open'::text) OR (outcome_note IS NOT NULL))),
    CONSTRAINT question_register_pkey PRIMARY KEY (id),
    CONSTRAINT uq_register_source UNIQUE (athlete_id, source_key),
    CONSTRAINT question_register_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE,
    CONSTRAINT question_register_question_id_fkey FOREIGN KEY (question_id) REFERENCES questions(id) ON DELETE SET NULL
);
CREATE INDEX ix_question_register_athlete_id ON question_register USING btree (athlete_id);
CREATE INDEX ix_question_register_question_id ON question_register USING btree (question_id);
CREATE INDEX ix_register_owner_outcome ON question_register USING btree (athlete_id, owner, outcome);
ALTER TABLE ONLY question_register FORCE ROW LEVEL SECURITY;
ALTER TABLE question_register ENABLE ROW LEVEL SECURITY;
CREATE POLICY question_register_tenant_isolation ON question_register USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));
"""


def upgrade() -> None:
    for table in _TABLES:
        op.drop_table(table)


def downgrade() -> None:
    op.execute(_RECREATE_SQL)
