"""the change log: write ids on plan revisions, the answer history, the tool-call record (package 1, PR A)

One migration for the whole of package 1, additive only: no row changes, no backfill, nothing dropped.

- ``plan_revisions`` gains three nullable columns. ``write_id``: the write that cut the row, ``w_`` + 16 of
  ``[a-z0-9]``, the same on every row one write cuts (``ck_plan_rev_write_id``); NULL on every row stored
  before this. ``reverts_write_id``: on a row an undo of a whole write cuts, the write it undoes, only beside
  a ``write_id`` of its own (``ck_plan_rev_reverts_write_id``). ``reason_links``: the session ids the reason
  names, as JSONB. Two plain indexes, ``(athlete_id, write_id)`` and ``(athlete_id, reverts_write_id)``.
- ``answer_history``: what a check-in answer was before a different value replaced it, one row per
  replacement (``traen.db.interactions_models.AnswerHistory``). It names its question through
  ``(athlete_id, question_id)`` (``fk_answer_history_question``), for which ``questions`` gains
  ``UNIQUE (athlete_id, id)`` (``uq_question_athlete_id``; ``id`` is already unique, so no row can fail it):
  a foreign-key check bypasses row-level security, and a key on ``id`` alone accepts another athlete's
  question.
- ``tool_calls``: one row per tool call, never an argument, a result or a raw client string
  (``traen.db.tool_call_models.ToolCall``); the tool's name, outcome, caller, client reference and client
  family are checked.

Both new tables carry the tenant policy of the rest of the store, forced, and NO data-version trigger: no page
reads either (``traen.pages.cache.UNREAD_TABLES``). ``traen_app`` gets its DML through the owner's default
privileges; the read-only role reads both (re-granted after every upgrade, ``traen.db.readonly_grants``).

The first statement bounds every lock this takes: ``plan_revisions`` is read by every page and written by
every plan write, so an ``ALTER`` queued behind a long reader would block them all; after five seconds the
upgrade fails instead, and the deploy can be run again.

Revision ID: 8f75de16fc5b
Revises: d5a1c7e3f962
Create Date: 2026-11-19
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "8f75de16fc5b"
down_revision: str | None = "d5a1c7e3f962"
branch_labels: str | None = None
depends_on: str | None = None

_TABLES = ("answer_history", "tool_calls")
_WRITE_ID = "^w_[a-z0-9]{16}$"


def _athlete_id() -> sa.Column:
    return sa.Column(
        "athlete_id", sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False
    )


def _tenant(table: str) -> None:
    # RLS: the tenant policy of the rest of the athlete-scoped store. The migrating role owns the table, so
    # FORCE is required; db/session.py stamps app.athlete_id. No data-version trigger: no page reads it.
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {table}_tenant_isolation ON {table} "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")

    op.add_column("plan_revisions", sa.Column("write_id", sa.Text(), nullable=True))
    op.add_column("plan_revisions", sa.Column("reverts_write_id", sa.Text(), nullable=True))
    op.add_column(
        "plan_revisions", sa.Column("reason_links", postgresql.JSONB(none_as_null=True), nullable=True)
    )
    op.create_check_constraint(
        "ck_plan_rev_write_id", "plan_revisions", f"write_id IS NULL OR write_id ~ '{_WRITE_ID}'"
    )
    op.create_check_constraint(
        "ck_plan_rev_reverts_write_id", "plan_revisions",
        f"reverts_write_id IS NULL OR (write_id IS NOT NULL AND reverts_write_id ~ '{_WRITE_ID}')",
    )
    op.create_index("ix_plan_revisions_write", "plan_revisions", ["athlete_id", "write_id"], unique=False)
    op.create_index("ix_plan_revisions_reverts", "plan_revisions", ["athlete_id", "reverts_write_id"], unique=False)

    # The key a history row names its question by: a foreign-key check bypasses row-level security,
    # so the athlete goes into the key, or a row could name another athlete's question.
    op.create_unique_constraint("uq_question_athlete_id", "questions", ["athlete_id", "id"])
    op.create_table(
        "answer_history",
        sa.Column("question_id", sa.Text(), nullable=False),
        sa.Column("answer_date", sa.Text(), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("answered_at", sa.Text(), nullable=False),
        sa.Column("replaced_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _athlete_id(),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["athlete_id", "question_id"], ["questions.athlete_id", "questions.id"], name="fk_answer_history_question",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_answer_history_athlete_id"), "answer_history", ["athlete_id"], unique=False)
    op.create_index(
        "ix_answer_history_question_date", "answer_history", ["athlete_id", "question_id", "answer_date"],
        unique=False,
    )

    op.create_table(
        "tool_calls",
        sa.Column("tool", sa.String(length=80), nullable=False),
        sa.Column("called_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(length=24), nullable=False),
        sa.Column("caller", sa.String(length=10), nullable=False),
        sa.Column("client_ref", sa.String(length=32), nullable=True),
        sa.Column("client_family", sa.String(length=20), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        _athlete_id(),
        sa.CheckConstraint("tool ~ '^[a-z][a-z0-9_]{0,79}$'", name="ck_tool_call_tool"),
        sa.CheckConstraint("duration_ms >= 0", name="ck_tool_call_duration"),
        sa.CheckConstraint(
            "outcome IN ('ok', 'refused', 'refused_no_brief', 'refused_stale_brief', 'error')",
            name="ck_tool_call_outcome",
        ),
        sa.CheckConstraint("caller IN ('mcp', 'cli')", name="ck_tool_call_caller"),
        sa.CheckConstraint("client_ref IS NULL OR client_ref ~ '^[0-9a-f]{32}$'", name="ck_tool_call_client_ref"),
        sa.CheckConstraint(
            "client_family IS NULL OR client_family IN ('claude-ai', 'claude-code', 'chatgpt', 'other')",
            name="ck_tool_call_client_family",
        ),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_tool_calls_athlete_id"), "tool_calls", ["athlete_id"], unique=False)
    op.create_index("ix_tool_calls_called", "tool_calls", ["athlete_id", "called_at"], unique=False)

    for table in _TABLES:
        _tenant(table)


def downgrade() -> None:
    """Refuses while an answer's history or a write's id is held: the earlier answers are the athlete's, and a
    write id is the only record of which revisions one write cut; neither has anywhere to go below this
    revision. The call record goes with its table.

    FORCE hides every row from the owner, the role a downgrade runs as, and with no athlete in scope its policy
    raises on the unset setting. So it is lifted for the counts, in this same transaction (a refusal rolls the
    lift back with everything else), and set again on ``plan_revisions``, which stays.
    """
    bind = op.get_bind()
    op.execute("ALTER TABLE answer_history NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE plan_revisions NO FORCE ROW LEVEL SECURITY")
    answers = bind.execute(sa.text("SELECT count(*) FROM answer_history")).scalar_one()
    writes = bind.execute(sa.text(
        "SELECT count(*) FROM plan_revisions "
        "WHERE write_id IS NOT NULL OR reverts_write_id IS NOT NULL OR reason_links IS NOT NULL"
    )).scalar_one()
    if answers or writes:
        raise RuntimeError(
            f"answer_history holds {answers} row(s) and plan_revisions {writes} row(s) with a write id or links, "
            "with nowhere to go below this revision; export them first. Nothing was changed."
        )
    op.execute("ALTER TABLE plan_revisions FORCE ROW LEVEL SECURITY")
    for table in reversed(_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_tool_calls_called", table_name="tool_calls")
    op.drop_index(op.f("ix_tool_calls_athlete_id"), table_name="tool_calls")
    op.drop_table("tool_calls")
    op.drop_index("ix_answer_history_question_date", table_name="answer_history")
    op.drop_index(op.f("ix_answer_history_athlete_id"), table_name="answer_history")
    op.drop_table("answer_history")
    op.drop_constraint("uq_question_athlete_id", "questions", type_="unique")
    op.drop_index("ix_plan_revisions_reverts", table_name="plan_revisions")
    op.drop_index("ix_plan_revisions_write", table_name="plan_revisions")
    op.drop_constraint("ck_plan_rev_reverts_write_id", "plan_revisions", type_="check")
    op.drop_constraint("ck_plan_rev_write_id", "plan_revisions", type_="check")
    op.drop_column("plan_revisions", "reason_links")
    op.drop_column("plan_revisions", "reverts_write_id")
    op.drop_column("plan_revisions", "write_id")
