"""drop the athlete claims and the coaching record

Revision ID: d7f5b1c43e65
Revises: c6e4a0b32d54
Create Date: 2026-10-31

The athlete-model claims rendered into the athlete wiki (D2) and the coaching record fed the
learning loop; both went with #592.

    athlete_claims 26 · athlete_claim_revisions 35 · coaching_beliefs 0 · belief_reviews 15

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

revision: str = "d7f5b1c43e65"
down_revision: str | None = "c6e4a0b32d54"
branch_labels: str | None = None
depends_on: str | None = None

#: Children before the tables they reference.
_TABLES = (
    "athlete_claim_revisions",
    "athlete_claims",
    "belief_reviews",
    "coaching_beliefs",
)

_RECREATE_SQL = r"""
CREATE TABLE athlete_claims (
    id text NOT NULL,
    item text NOT NULL,
    page text NOT NULL,
    section text NOT NULL,
    statement text NOT NULL,
    confounders jsonb NOT NULL,
    evidence jsonb NOT NULL,
    sources jsonb NOT NULL,
    confidence text NOT NULL,
    first_seen date NOT NULL,
    last_confirmed date NOT NULL,
    review_after date NOT NULL,
    status text NOT NULL,
    contradicted_by text,
    superseded_by text,
    author text NOT NULL,
    reason text,
    revision integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    premises jsonb DEFAULT '[]'::jsonb NOT NULL,
    fades integer DEFAULT 0 NOT NULL,
    CONSTRAINT ck_athlete_claim_confidence CHECK ((confidence = ANY (ARRAY['high'::text, 'medium'::text, 'low'::text]))),
    CONSTRAINT ck_athlete_claim_fades CHECK ((fades >= 0)),
    CONSTRAINT ck_athlete_claim_revision_positive CHECK ((revision >= 1)),
    CONSTRAINT ck_athlete_claim_statement_len CHECK ((char_length(statement) <= 280)),
    CONSTRAINT ck_athlete_claim_status CHECK ((status = ANY (ARRAY['active'::text, 'contradicted'::text, 'retired'::text, 'superseded'::text]))),
    CONSTRAINT athlete_claims_pkey PRIMARY KEY (id),
    CONSTRAINT athlete_claims_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE,
    CONSTRAINT athlete_claims_superseded_by_fkey FOREIGN KEY (superseded_by) REFERENCES athlete_claims(id) ON DELETE SET NULL
);
CREATE INDEX ix_athlete_claims_athlete_id ON athlete_claims USING btree (athlete_id);
CREATE INDEX ix_athlete_claims_item ON athlete_claims USING btree (athlete_id, item);
CREATE INDEX ix_athlete_claims_page ON athlete_claims USING btree (athlete_id, page);
ALTER TABLE ONLY athlete_claims FORCE ROW LEVEL SECURITY;
ALTER TABLE athlete_claims ENABLE ROW LEVEL SECURITY;
CREATE POLICY athlete_claims_tenant_isolation ON athlete_claims USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE SEQUENCE athlete_claim_revisions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
CREATE TABLE athlete_claim_revisions (
    id integer NOT NULL,
    claim_id text NOT NULL,
    revision integer NOT NULL,
    verb text NOT NULL,
    author text NOT NULL,
    reason text,
    state jsonb NOT NULL,
    ts timestamp with time zone DEFAULT now() NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT ck_athlete_claim_revision_verb CHECK ((verb = ANY (ARRAY['record'::text, 'migrate'::text, 'confirm'::text, 'contradict'::text, 'retire'::text, 'supersede'::text, 'keep'::text]))),
    CONSTRAINT athlete_claim_revisions_pkey PRIMARY KEY (id),
    CONSTRAINT uq_athlete_claim_revision UNIQUE (athlete_id, claim_id, revision),
    CONSTRAINT athlete_claim_revisions_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE,
    CONSTRAINT athlete_claim_revisions_claim_id_fkey FOREIGN KEY (claim_id) REFERENCES athlete_claims(id) ON DELETE CASCADE
);
ALTER SEQUENCE athlete_claim_revisions_id_seq OWNED BY athlete_claim_revisions.id;
ALTER TABLE ONLY athlete_claim_revisions ALTER COLUMN id SET DEFAULT nextval('athlete_claim_revisions_id_seq'::regclass);
CREATE INDEX ix_athlete_claim_revisions_athlete_id ON athlete_claim_revisions USING btree (athlete_id);
ALTER TABLE ONLY athlete_claim_revisions FORCE ROW LEVEL SECURITY;
ALTER TABLE athlete_claim_revisions ENABLE ROW LEVEL SECURITY;
CREATE POLICY athlete_claim_revisions_tenant_isolation ON athlete_claim_revisions USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE coaching_beliefs (
    id text NOT NULL,
    topic text NOT NULL,
    stance text NOT NULL,
    statement text NOT NULL,
    evidence jsonb NOT NULL,
    confounders jsonb NOT NULL,
    status text NOT NULL,
    first_seen date NOT NULL,
    last_confirmed date NOT NULL,
    review_after date NOT NULL,
    revises text,
    revision_label text,
    superseded_by text,
    retired_reason text,
    author text NOT NULL,
    run_key text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    fades integer DEFAULT 0 NOT NULL,
    CONSTRAINT ck_coaching_belief_fades CHECK ((fades >= 0)),
    CONSTRAINT ck_coaching_belief_retired_reason CHECK (((status <> 'retired'::text) OR (retired_reason IS NOT NULL))),
    CONSTRAINT ck_coaching_belief_revision_label CHECK (((revision_label IS NULL) OR (revision_label = ANY (ARRAY['athlete_changed'::text, 'earlier_wrong'::text])))),
    CONSTRAINT ck_coaching_belief_revision_labelled CHECK (((revises IS NULL) = (revision_label IS NULL))),
    CONSTRAINT ck_coaching_belief_stance CHECK ((stance = ANY (ARRAY['holds'::text, 'overshoots'::text, 'undershoots'::text, 'misses'::text, 'overridden'::text]))),
    CONSTRAINT ck_coaching_belief_statement_len CHECK ((char_length(statement) <= 280)),
    CONSTRAINT ck_coaching_belief_status CHECK ((status = ANY (ARRAY['active'::text, 'superseded'::text, 'retired'::text]))),
    CONSTRAINT coaching_beliefs_pkey PRIMARY KEY (id),
    CONSTRAINT coaching_beliefs_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_coaching_beliefs_athlete_id ON coaching_beliefs USING btree (athlete_id);
CREATE INDEX ix_coaching_beliefs_topic ON coaching_beliefs USING btree (athlete_id, topic);
ALTER TABLE ONLY coaching_beliefs FORCE ROW LEVEL SECURITY;
ALTER TABLE coaching_beliefs ENABLE ROW LEVEL SECURITY;
CREATE POLICY coaching_beliefs_tenant_isolation ON coaching_beliefs USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE belief_reviews (
    id text NOT NULL,
    run_key text NOT NULL,
    belief text NOT NULL,
    listed_because text,
    disposition text,
    note text,
    author text,
    recorded_on date,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    disposed_at timestamp with time zone,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT ck_belief_review_disposition CHECK (((disposition IS NULL) OR (disposition = ANY (ARRAY['new'::text, 'confirmed'::text, 'revised_athlete_changed'::text, 'revised_earlier_wrong'::text, 'retired'::text, 'kept_low_evidence'::text, 'unchanged'::text])))),
    CONSTRAINT ck_belief_review_note CHECK (((disposition IS NULL) OR (note IS NOT NULL))),
    CONSTRAINT belief_reviews_pkey PRIMARY KEY (id),
    CONSTRAINT uq_belief_review_run_belief UNIQUE (athlete_id, run_key, belief),
    CONSTRAINT belief_reviews_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_belief_reviews_athlete_id ON belief_reviews USING btree (athlete_id);
CREATE INDEX ix_belief_reviews_run_key ON belief_reviews USING btree (run_key);
ALTER TABLE ONLY belief_reviews FORCE ROW LEVEL SECURITY;
ALTER TABLE belief_reviews ENABLE ROW LEVEL SECURITY;
CREATE POLICY belief_reviews_tenant_isolation ON belief_reviews USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));
"""


def upgrade() -> None:
    for table in _TABLES:
        op.drop_table(table)


def downgrade() -> None:
    op.execute(_RECREATE_SQL)
