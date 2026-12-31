"""tool_calls.caller takes ``subagent``: the reads of the subagent the in-app coach starts

One value more in a closed list; no row changes, so the release before this one runs on it as it is. A subagent's reads
carry a caller of their own because the coach's reads mean something: its last ``plan_brief`` is what the next one
counts from, and a read of a session closes the event a look would have been made for (``traen.chat.looks``).

The first statement bounds every lock this takes: after five seconds the upgrade fails instead of queueing
readers behind it, and the deploy can be run again.

**Downgrade** refuses while the call record holds a call by a subagent, whose caller would have nowhere to go.

Revision ID: d3e8b5c1a946
Revises: c7e2a9d4f158
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "d3e8b5c1a946"
down_revision = "c7e2a9d4f158"
branch_labels = None
depends_on = None

_OLD_CALLERS = "caller IN ('mcp', 'cli', 'coach', 'check', 'opinion')"
_NEW_CALLERS = "caller IN ('mcp', 'cli', 'coach', 'check', 'opinion', 'subagent')"


def _callers(allowed: str) -> None:
    op.drop_constraint("ck_tool_call_caller", "tool_calls", type_="check")
    op.create_check_constraint("ck_tool_call_caller", "tool_calls", allowed)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    _callers(_NEW_CALLERS)


def downgrade() -> None:
    # FORCE hides every row from the owner, the role a downgrade runs as: it is lifted for the count in this same
    # transaction, and a refusal rolls the lift back.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("ALTER TABLE tool_calls NO FORCE ROW LEVEL SECURITY")
    held = op.get_bind().execute(sa.text("SELECT count(*) FROM tool_calls WHERE caller = 'subagent'")).scalar_one()
    op.execute("ALTER TABLE tool_calls FORCE ROW LEVEL SECURITY")
    if held:
        raise RuntimeError(f"tool_calls holds {held} calls by a subagent: the callers' list keeps it")
    _callers(_OLD_CALLERS)
