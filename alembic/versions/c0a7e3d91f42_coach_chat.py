"""coach_threads, coach_epochs, coach_messages, coach_turns: the in-app coach chat (WORKLOG D298)

Four new tables, empty; nothing existing changes but the call record's closed list of callers, which takes
``coach`` (the in-app coach's tool calls) beside ``mcp`` and ``cli``. What each table holds is in
``traen/db/coach_chat_models.py``.

Every table is athlete-scoped with the tenant policy of the rest of the store (ENABLE + FORCE). None is read by
a page (``traen.pages.cache.UNREAD_TABLES``), so none takes the page-version trigger. The grant step that runs
after every migration (``traen.db.readonly_grants``) closes their text to the read-only role
(``COLUMN_FENCED_TABLES``) and takes UPDATE and DELETE on ``coach_messages`` from the app role
(``APPEND_ONLY_TABLES``). ``search_vector`` is a stored generated column (``to_tsvector('simple', ...)``,
immutable with its configuration named) with a GIN index; no extension is needed.

The first statement bounds every lock this takes: after five seconds the upgrade fails instead of queueing
readers behind it, and the deploy can be run again.

**Downgrade** refuses while any message is held (the athlete's words have nowhere to go below this revision),
then drops the four tables and gives the callers' list back.

Revision ID: c0a7e3d91f42
Revises: b178fccabbc8
Create Date: 2026-12-20
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

import traen.db.base

revision = "c0a7e3d91f42"
down_revision = "b178fccabbc8"
branch_labels = None
depends_on = None

_TABLES = ("coach_threads", "coach_turns", "coach_epochs", "coach_messages")


def _athlete_id() -> sa.Column:
    return sa.Column(
        "athlete_id", sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False
    )


def _tenant(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {table}_tenant_isolation ON {table} "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )


def _athlete_fk() -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    now = sa.text("now()")

    op.create_table(
        "coach_threads",
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=now, nullable=False),
        sa.Column("monthly_cap_usd", sa.Numeric(8, 2), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        _athlete_id(),
        _athlete_fk(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("athlete_id", name="uq_coach_thread_athlete"),
    )
    op.create_index(op.f("ix_coach_threads_athlete_id"), "coach_threads", ["athlete_id"], unique=False)

    op.create_table(
        "coach_turns",
        sa.Column("thread_id", sa.Uuid(), nullable=False),
        sa.Column("athlete_seq", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="queued", nullable=False),
        sa.Column("error", sa.String(length=40), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("stop_requested", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=now, nullable=False),
        sa.Column("started_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("heartbeat_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("finished_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        _athlete_id(),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'done', 'failed', 'stopped')", name="ck_coach_turn_status"
        ),
        _athlete_fk(),
        sa.ForeignKeyConstraint(["thread_id"], ["coach_threads.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_coach_turns_athlete_id"), "coach_turns", ["athlete_id"], unique=False)
    op.create_index("ix_coach_turn_thread", "coach_turns", ["thread_id", "created_at"], unique=False)
    op.create_index(
        "uq_coach_turn_active", "coach_turns", ["thread_id"], unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )

    op.create_table(
        "coach_epochs",
        sa.Column("thread_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("started_at", traen.db.base.UTCDateTime(), server_default=now, nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("effort", sa.String(length=10), nullable=False),
        sa.Column("system_prompt", sa.Text(), nullable=False),
        sa.Column("tools", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("release", sa.String(length=64), nullable=False),
        sa.Column("summary", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True),
        sa.Column("first_seq", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _athlete_id(),
        sa.CheckConstraint("kind IN ('start', 'nightly', 'size')", name="ck_coach_epoch_kind"),
        _athlete_fk(),
        sa.ForeignKeyConstraint(["thread_id"], ["coach_threads.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("thread_id", "number", name="uq_coach_epoch_number"),
    )
    op.create_index(op.f("ix_coach_epochs_athlete_id"), "coach_epochs", ["athlete_id"], unique=False)

    op.create_table(
        "coach_messages",
        sa.Column("thread_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=10), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=now, nullable=False),
        sa.Column("search_text", sa.Text(), nullable=True),
        sa.Column(
            "search_vector", postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('simple'::regconfig, coalesce(search_text, ''))", persisted=True),
            nullable=True,
        ),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("stop_reason", sa.String(length=40), nullable=True),
        sa.Column("usage", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        _athlete_id(),
        sa.CheckConstraint("role IN ('user', 'assistant', 'system')", name="ck_coach_message_role"),
        sa.CheckConstraint(
            "kind IN ('athlete', 'clock', 'reply', 'results', 'note')", name="ck_coach_message_kind"
        ),
        _athlete_fk(),
        sa.ForeignKeyConstraint(["thread_id"], ["coach_threads.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["turn_id"], ["coach_turns.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("thread_id", "seq", name="uq_coach_message_seq"),
    )
    op.create_index(op.f("ix_coach_messages_athlete_id"), "coach_messages", ["athlete_id"], unique=False)
    op.create_index("ix_coach_message_turn", "coach_messages", ["turn_id"], unique=False)
    op.create_index(
        "ix_coach_message_search", "coach_messages", ["search_vector"], unique=False, postgresql_using="gin"
    )

    for table in _TABLES:
        _tenant(table)

    op.drop_constraint("ck_tool_call_caller", "tool_calls", type_="check")
    op.create_check_constraint("ck_tool_call_caller", "tool_calls", "caller IN ('mcp', 'cli', 'coach')")


def downgrade() -> None:
    """Refuses while a message is held. FORCE hides every row from the owner, the role a downgrade runs as, so it
    is lifted for the counts in this same transaction (a refusal rolls the lift back) and set again on
    ``tool_calls``, which stays."""
    bind = op.get_bind()
    op.execute("ALTER TABLE coach_messages NO FORCE ROW LEVEL SECURITY")
    held = bind.execute(sa.text("SELECT count(*) FROM coach_messages")).scalar_one()
    if held:
        raise RuntimeError(f"coach_messages holds {held} messages: the athlete's conversation has nowhere to go")
    op.execute("ALTER TABLE tool_calls NO FORCE ROW LEVEL SECURITY")
    coach_calls = bind.execute(sa.text("SELECT count(*) FROM tool_calls WHERE caller = 'coach'")).scalar_one()
    op.execute("ALTER TABLE tool_calls FORCE ROW LEVEL SECURITY")
    if coach_calls:
        raise RuntimeError(f"tool_calls holds {coach_calls} calls by the in-app coach: the callers' list keeps it")
    op.drop_constraint("ck_tool_call_caller", "tool_calls", type_="check")
    op.create_check_constraint("ck_tool_call_caller", "tool_calls", "caller IN ('mcp', 'cli')")
    for table in reversed(_TABLES):
        op.drop_table(table)
