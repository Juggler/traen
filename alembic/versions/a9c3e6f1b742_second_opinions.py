"""second_opinions: what a second reader said about a block, a taper or a return; tool_calls.caller takes ``opinion``

A new table, empty, and one value more in a closed list; nothing stored changes, so the release before this one runs on
it as it is. What a row holds: ``traen/db/second_opinion_models.py``. Athlete-scoped with the tenant policy of the rest
of the store (ENABLE + FORCE). No data-version trigger: no stored page reads it (``traen.pages.cache.UNREAD_TABLES``).
The read-only role reads it by column (``traen.db.readonly_grants``, applied after every migration).

The first statement bounds every lock this takes: after five seconds the upgrade fails instead of queueing
readers behind it, and the deploy can be run again.

**Downgrade** refuses while the table holds a row (what the athlete said is in it, and it is the only place it is) or
the call record a call by the reader, whose caller would have nowhere to go.

Revision ID: a9c3e6f1b742
Revises: e7b1d4f8a203
Create Date: 2026-12-30
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base
from alembic import op

revision = "a9c3e6f1b742"
down_revision = "e7b1d4f8a203"
branch_labels = None
depends_on = None

_TABLE = "second_opinions"
_OLD_CALLERS = "caller IN ('mcp', 'cli', 'coach', 'check')"
_NEW_CALLERS = "caller IN ('mcp', 'cli', 'coach', 'check', 'opinion')"


def _held(table: str, condition: str = "true") -> int:
    """How many rows of ``table`` meet ``condition``. FORCE hides every row from the owner, the role a downgrade runs
    as, so it is lifted for the count in this same transaction (a refusal rolls the lift back) and set again."""
    op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    held = op.get_bind().execute(sa.text(f"SELECT count(*) FROM {table} WHERE {condition}")).scalar_one()
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    return held


def _count(name: str, *, default: str | None = None) -> sa.Column:
    return sa.Column(name, sa.Integer(), server_default=default, nullable=default is None)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("caller", sa.String(length=10), nullable=False),
        sa.Column("decision", sa.String(length=10), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=False),
        sa.Column("asked", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="queued", nullable=False),
        sa.Column("error", sa.String(length=40), nullable=True),
        _count("attempts", default="0"),
        _count("claim_token", default="0"),
        sa.Column("started_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("heartbeat_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("finished_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("model", sa.String(length=80), nullable=True),
        sa.Column("report", postgresql.JSONB(none_as_null=True), nullable=True),
        _count("material"),
        _count("choices"),
        _count("withdrawn"),
        sa.Column("answers", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        _count("changed", default="0"),
        _count("partly", default="0"),
        _count("kept", default="0"),
        sa.Column("athlete_id", sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"),
                  nullable=False),
        sa.CheckConstraint("caller IN ('coach', 'mcp')", name="ck_second_opinion_caller"),
        sa.CheckConstraint("decision IN ('block', 'taper', 'return')", name="ck_second_opinion_decision"),
        sa.CheckConstraint("status IN ('queued', 'running', 'done', 'failed')", name="ck_second_opinion_status"),
        sa.CheckConstraint("ends_on >= starts_on", name="ck_second_opinion_dates"),
        sa.CheckConstraint("(status = 'done') = (report IS NOT NULL)", name="ck_second_opinion_report"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_second_opinions_athlete_id"), _TABLE, ["athlete_id"], unique=False)
    op.create_index("ix_second_opinions_created", _TABLE, ["athlete_id", "created_at"], unique=False)
    op.create_index("uq_second_opinion_open", _TABLE, ["athlete_id"], unique=True,
                    postgresql_where=sa.text("status IN ('queued', 'running')"))
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {_TABLE}_tenant_isolation ON {_TABLE} "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )
    op.drop_constraint("ck_tool_call_caller", "tool_calls", type_="check")
    op.create_check_constraint("ck_tool_call_caller", "tool_calls", _NEW_CALLERS)


def downgrade() -> None:
    if rows := _held(_TABLE):
        raise RuntimeError(f"{_TABLE} holds {rows} row(s) of athlete data with nowhere to go below this revision; "
                           "export them first. Nothing was changed.")
    if calls := _held("tool_calls", "caller = 'opinion'"):
        raise RuntimeError(f"tool_calls holds {calls} calls by the second reader: the callers' list keeps it")
    op.drop_constraint("ck_tool_call_caller", "tool_calls", type_="check")
    op.create_check_constraint("ck_tool_call_caller", "tool_calls", _OLD_CALLERS)
    op.drop_table(_TABLE)
