"""drop the chat tables

Revision ID: a4c2e8f10b32
Revises: e3a1c7d09f21
Create Date: 2026-10-31

The in-app coach chat is gone: its router and UI left in WP0 (#577), its engine with the agent
stack in WP2b-1 (#590). Nothing reads or writes these tables.

    chat_threads 73 · chat_messages 353 · chat_turn_traces 171 · chat_settings 2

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

revision: str = "a4c2e8f10b32"
down_revision: str | None = "e3a1c7d09f21"
branch_labels: str | None = None
depends_on: str | None = None

#: Children before the tables they reference.
_TABLES = (
    "chat_turn_traces",
    "chat_messages",
    "chat_threads",
    "chat_settings",
)

_RECREATE_SQL = r"""
CREATE TABLE chat_threads (
    id text NOT NULL,
    title text NOT NULL,
    created_at text NOT NULL,
    updated_at text NOT NULL,
    archived_at text,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    mode text DEFAULT 'chat'::text NOT NULL,
    CONSTRAINT chat_threads_pkey PRIMARY KEY (id),
    CONSTRAINT chat_threads_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
CREATE INDEX ix_chat_threads_athlete_id ON chat_threads USING btree (athlete_id);
CREATE INDEX ix_chat_threads_updated_at ON chat_threads USING btree (updated_at);
ALTER TABLE ONLY chat_threads FORCE ROW LEVEL SECURITY;
ALTER TABLE chat_threads ENABLE ROW LEVEL SECURITY;
CREATE POLICY chat_threads_tenant_isolation ON chat_threads USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE SEQUENCE chat_messages_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
CREATE TABLE chat_messages (
    id integer NOT NULL,
    thread_id text NOT NULL,
    role text NOT NULL,
    content text NOT NULL,
    tool_steps jsonb,
    status text DEFAULT 'complete'::text NOT NULL,
    cost_usd double precision,
    error text,
    created_at text NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT chat_messages_pkey PRIMARY KEY (id),
    CONSTRAINT chat_messages_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE,
    CONSTRAINT chat_messages_thread_id_fkey FOREIGN KEY (thread_id) REFERENCES chat_threads(id)
);
ALTER SEQUENCE chat_messages_id_seq OWNED BY chat_messages.id;
ALTER TABLE ONLY chat_messages ALTER COLUMN id SET DEFAULT nextval('chat_messages_id_seq'::regclass);
CREATE INDEX ix_chat_messages_athlete_id ON chat_messages USING btree (athlete_id);
CREATE INDEX ix_chat_messages_created_at ON chat_messages USING btree (created_at);
CREATE INDEX ix_chat_messages_thread_id ON chat_messages USING btree (thread_id);
ALTER TABLE ONLY chat_messages FORCE ROW LEVEL SECURITY;
ALTER TABLE chat_messages ENABLE ROW LEVEL SECURITY;
CREATE POLICY chat_messages_tenant_isolation ON chat_messages USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE chat_turn_traces (
    id text NOT NULL,
    thread_id text NOT NULL,
    message_id integer,
    model text,
    effort text,
    status text NOT NULL,
    error text,
    stop_reason text,
    num_turns integer,
    num_tool_calls integer DEFAULT 0 NOT NULL,
    ttft_ms integer,
    ttft_text_ms integer,
    duration_ms integer,
    sdk_duration_ms integer,
    api_duration_ms integer,
    input_tokens integer,
    output_tokens integer,
    cache_read_tokens integer,
    cache_write_tokens integer,
    cost_usd double precision,
    usage jsonb,
    tool_timeline jsonb,
    created_at text NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    mode text,
    CONSTRAINT chat_turn_traces_pkey PRIMARY KEY (id),
    CONSTRAINT chat_turn_traces_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE,
    CONSTRAINT chat_turn_traces_message_id_fkey FOREIGN KEY (message_id) REFERENCES chat_messages(id),
    CONSTRAINT chat_turn_traces_thread_id_fkey FOREIGN KEY (thread_id) REFERENCES chat_threads(id)
);
CREATE INDEX ix_chat_turn_traces_athlete_id ON chat_turn_traces USING btree (athlete_id);
CREATE INDEX ix_chat_turn_traces_created_at ON chat_turn_traces USING btree (created_at);
CREATE INDEX ix_chat_turn_traces_thread_id ON chat_turn_traces USING btree (thread_id);
ALTER TABLE ONLY chat_turn_traces FORCE ROW LEVEL SECURITY;
ALTER TABLE chat_turn_traces ENABLE ROW LEVEL SECURITY;
CREATE POLICY chat_turn_traces_tenant_isolation ON chat_turn_traces USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE chat_settings (
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    instructions text DEFAULT ''::text NOT NULL,
    updated_at text NOT NULL,
    show_tool_calls boolean DEFAULT true NOT NULL,
    text_size text DEFAULT 'medium'::text NOT NULL,
    CONSTRAINT chat_settings_pkey PRIMARY KEY (athlete_id),
    CONSTRAINT chat_settings_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
ALTER TABLE ONLY chat_settings FORCE ROW LEVEL SECURITY;
ALTER TABLE chat_settings ENABLE ROW LEVEL SECURITY;
CREATE POLICY chat_settings_tenant_isolation ON chat_settings USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));
"""


def upgrade() -> None:
    for table in _TABLES:
        op.drop_table(table)


def downgrade() -> None:
    op.execute(_RECREATE_SQL)
