"""the tool-call record says which refusal: tool_calls.refusal_code

A refused call's row said only ``refused`` (or one of the brief gate's two), never which refusal it met,
so production could not count how often a write is refused for a stale base revision, the past/done guard,
``STRUCTURE_IN_PROSE``, a busy lock or invalid arguments. One nullable column holds that refusal's code,
and one CHECK keeps it a code: the closed pattern ``^[A-Z][A-Z0-9_]{0,39}$`` (an upper-case word of at most
40 characters, so no message, argument or other text fits), and only on a row whose outcome is a refusal
(``refused%``). Which code a call gets is ``traen.app.mcp.calls.refusal_code_of``
(``traen.db.tool_call_models.ToolCall``).

Additive only: every stored row keeps NULL, which the CHECK accepts; nothing is backfilled, nothing
dropped. The read-only role reads ``tool_calls`` by table, so it reads the new column too once the grant
step has run after this upgrade (``traen.db.readonly_grants``); the app role's append-only step leaves it
no UPDATE on any column of the table.

The first statement bounds the lock: every tool call inserts into ``tool_calls``, and an ``ALTER``
queued behind a held lock would hold those inserts back; after five seconds the upgrade fails instead,
and the deploy can be run again. The call recorder's own bound (two seconds, failing open) keeps a
call's answer from waiting on it meanwhile. Adding the nullable column rewrites nothing; adding the
CHECK scans the rows already stored, under the same ACCESS EXCLUSIVE lock. The table is small (a few
hundred rows on production at this revision), so the scan takes milliseconds, and the constraint is
added plain rather than ``NOT VALID`` and validated after.

Revision ID: a7d3f9c2e614
Revises: c5d8e2a7f914
Create Date: 2026-11-29
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "a7d3f9c2e614"
down_revision: str | None = "c5d8e2a7f914"
branch_labels: str | None = None
depends_on: str | None = None

_CHECK = "refusal_code IS NULL OR (outcome LIKE 'refused%' AND refusal_code ~ '^[A-Z][A-Z0-9_]{0,39}$')"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("tool_calls", sa.Column("refusal_code", sa.String(length=40), nullable=True))
    op.create_check_constraint("ck_tool_call_refusal_code", "tool_calls", _CHECK)


def downgrade() -> None:
    """Drops the CHECK and the column: the stored refusal codes are lost, every row stays. They are
    counts of traen's own codes, never the athlete's data."""
    op.drop_constraint("ck_tool_call_refusal_code", "tool_calls", type_="check")
    op.drop_column("tool_calls", "refusal_code")
