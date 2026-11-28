"""drop the coach output tables

Revision ID: b5d3f9a21c43
Revises: a4c2e8f10b32
Create Date: 2026-10-31

The coach's logs and athlete messages, and the athlete's replies to them. Their writers went with
the agent stack (#590), the Logs page and the message card with the dashboard teardown (#582, #586).

    coach_logs 184 · email_log 128 · message_replies 2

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

revision: str = "b5d3f9a21c43"
down_revision: str | None = "a4c2e8f10b32"
branch_labels: str | None = None
depends_on: str | None = None

#: Children before the tables they reference.
_TABLES = (
    "message_replies",
    "email_log",
    "coach_logs",
)

_RECREATE_SQL = r"""
CREATE TABLE coach_logs (
    id text NOT NULL,
    log_date text NOT NULL,
    routine text NOT NULL,
    decision text NOT NULL,
    headline text NOT NULL,
    body text NOT NULL,
    created_at text NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    superseded_by text,
    author text,
    CONSTRAINT coach_logs_pkey PRIMARY KEY (id),
    CONSTRAINT coach_logs_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_coach_logs_athlete_id ON coach_logs USING btree (athlete_id);
CREATE INDEX ix_coach_logs_created_at ON coach_logs USING btree (created_at);
ALTER TABLE ONLY coach_logs FORCE ROW LEVEL SECURITY;
ALTER TABLE coach_logs ENABLE ROW LEVEL SECURITY;
CREATE POLICY coach_logs_tenant_isolation ON coach_logs USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE email_log (
    id text NOT NULL,
    to_addr text NOT NULL,
    subject text NOT NULL,
    body text NOT NULL,
    provider text NOT NULL,
    provider_message_id text,
    routine text,
    sent_on text NOT NULL,
    created_at text NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    dismissed_at text,
    day_slot integer NOT NULL,
    delivery_state text NOT NULL,
    delivery_error text,
    run_id text,
    run_key text,
    CONSTRAINT email_log_pkey PRIMARY KEY (id),
    CONSTRAINT uq_email_log_day_slot UNIQUE (athlete_id, sent_on, day_slot),
    CONSTRAINT email_log_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_email_log_athlete_id ON email_log USING btree (athlete_id);
CREATE INDEX ix_email_log_created_at ON email_log USING btree (created_at);
CREATE INDEX ix_email_log_sent_on ON email_log USING btree (sent_on);
CREATE UNIQUE INDEX uq_email_log_run_key ON email_log USING btree (athlete_id, run_key) WHERE (run_key IS NOT NULL);
ALTER TABLE ONLY email_log FORCE ROW LEVEL SECURITY;
ALTER TABLE email_log ENABLE ROW LEVEL SECURITY;
CREATE POLICY email_log_tenant_isolation ON email_log USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE SEQUENCE message_replies_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
CREATE TABLE message_replies (
    id integer NOT NULL,
    message_id text NOT NULL,
    body text NOT NULL,
    source text DEFAULT 'athlete'::text NOT NULL,
    created_at text NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT message_replies_pkey PRIMARY KEY (id),
    CONSTRAINT message_replies_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE,
    CONSTRAINT message_replies_message_id_fkey FOREIGN KEY (message_id) REFERENCES email_log(id)
);
ALTER SEQUENCE message_replies_id_seq OWNED BY message_replies.id;
ALTER TABLE ONLY message_replies ALTER COLUMN id SET DEFAULT nextval('message_replies_id_seq'::regclass);
CREATE INDEX ix_message_replies_athlete_id ON message_replies USING btree (athlete_id);
CREATE INDEX ix_message_replies_message_id ON message_replies USING btree (message_id);
ALTER TABLE ONLY message_replies FORCE ROW LEVEL SECURITY;
ALTER TABLE message_replies ENABLE ROW LEVEL SECURITY;
CREATE POLICY message_replies_tenant_isolation ON message_replies USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));
"""


def upgrade() -> None:
    for table in _TABLES:
        op.drop_table(table)


def downgrade() -> None:
    op.execute(_RECREATE_SQL)
