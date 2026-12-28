"""coach_turns.check_*, coach_messages.kind and tool_calls.caller take ``check``: the check of the weekly review

Five nullable columns on ``coach_turns``, the record of the check of the review a turn answered: ``check_status``
(a closed list), ``check_error`` (a code), ``check_points`` and ``check_findings`` (counts) and ``check_started_at``.
No text: the read-only role reads this table whole. ``coach_messages.kind`` takes ``check``, the message that tells
the coach what the check found, and ``tool_calls.caller`` takes ``check``, the reader's own calls. What the check
is: ``traen/chat/check.py``. All of it is additive, so the release before this one runs on it unchanged.

The first statement bounds every lock this takes: after five seconds the upgrade fails instead of queueing
readers behind it, and the deploy can be run again.

**Downgrade** refuses while a ``check`` message or a ``check`` call is held (each would have no kind or caller below
this revision), then drops the columns and gives the two old lists back.

Revision ID: e7b1d4f8a203
Revises: c4f7a2d9e618
Create Date: 2026-12-28
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import traen.db.base

revision = "e7b1d4f8a203"
down_revision = "c4f7a2d9e618"
branch_labels = None
depends_on = None

_OLD_KINDS = "kind IN ('athlete', 'clock', 'reply', 'results', 'note', 'review')"
_NEW_KINDS = "kind IN ('athlete', 'clock', 'reply', 'results', 'note', 'review', 'check')"
_OLD_CALLERS = "caller IN ('mcp', 'cli', 'coach')"
_NEW_CALLERS = "caller IN ('mcp', 'cli', 'coach', 'check')"
_COLUMNS = ("check_status", "check_error", "check_points", "check_findings", "check_started_at")


def _held(table: str, condition: str) -> int:
    """How many rows of ``table`` meet ``condition``. FORCE hides every row from the owner, the role a downgrade runs
    as, so it is lifted for the count in this same transaction (a refusal rolls the lift back) and set again."""
    op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    held = op.get_bind().execute(sa.text(f"SELECT count(*) FROM {table} WHERE {condition}")).scalar_one()
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    return held


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("coach_turns", sa.Column("check_status", sa.String(length=10), nullable=True))
    op.add_column("coach_turns", sa.Column("check_error", sa.String(length=40), nullable=True))
    op.add_column("coach_turns", sa.Column("check_points", sa.Integer(), nullable=True))
    op.add_column("coach_turns", sa.Column("check_findings", sa.Integer(), nullable=True))
    op.add_column("coach_turns", sa.Column("check_started_at", traen.db.base.UTCDateTime(), nullable=True))
    op.create_check_constraint(
        "ck_coach_turn_check_status", "coach_turns",
        "check_status IS NULL OR check_status IN ('running', 'clean', 'found', 'failed')",
    )
    op.drop_constraint("ck_coach_message_kind", "coach_messages", type_="check")
    op.create_check_constraint("ck_coach_message_kind", "coach_messages", _NEW_KINDS)
    op.drop_constraint("ck_tool_call_caller", "tool_calls", type_="check")
    op.create_check_constraint("ck_tool_call_caller", "tool_calls", _NEW_CALLERS)


def downgrade() -> None:
    if messages := _held("coach_messages", "kind = 'check'"):
        raise RuntimeError(f"coach_messages holds {messages} review check messages: their kind has nowhere to go")
    if calls := _held("tool_calls", "caller = 'check'"):
        raise RuntimeError(f"tool_calls holds {calls} calls by the review check: the callers' list keeps it")
    op.drop_constraint("ck_tool_call_caller", "tool_calls", type_="check")
    op.create_check_constraint("ck_tool_call_caller", "tool_calls", _OLD_CALLERS)
    op.drop_constraint("ck_coach_message_kind", "coach_messages", type_="check")
    op.create_check_constraint("ck_coach_message_kind", "coach_messages", _OLD_KINDS)
    op.drop_constraint("ck_coach_turn_check_status", "coach_turns", type_="check")
    for column in _COLUMNS:
        op.drop_column("coach_turns", column)
