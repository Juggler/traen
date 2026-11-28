"""records that tell the truth — the agent design's G2

- ``coach_logs.superseded_by`` and ``coach_logs.author``: a second entry for the same
  day and routine is a new row, and the earlier one points forward to it instead of
  being overwritten; ``author`` is the surface that wrote the entry (``routine:<name>``,
  ``chat``, ``mcp``, ``cli``). NULL on every earlier row: not recorded, never guessed.
- ``illness_episodes.updated_by`` and ``session_reports.updated_by``: who made the
  latest write. ``source`` now says who ENTERED the record and never changes after, so
  a rung updating an episode the athlete entered no longer rewrites its source.
- ``mcp`` joins the source lists of illness episodes, session reports and health
  screens: the athlete's own Claude on /mcp was recorded as ``chat``.

Stacked on the current head (never an edit of an existing migration: every
migration on ``main`` has already run against production). No row changes.

Revision ID: c3e5a7f9b2d4
Revises: b8d2e4f6a1c3
Create Date: 2026-09-27
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "c3e5a7f9b2d4"
down_revision: str | None = "b8d2e4f6a1c3"
branch_labels: str | None = None
depends_on: str | None = None

#: (table, constraint, sources before, sources after) — each mirrors its model's tuple.
_SOURCES = (
    ("illness_episodes", "ck_illness_source",
     ("dashboard", "chat", "health_screen", "routine"), ("dashboard", "chat", "health_screen", "routine", "mcp")),
    ("session_reports", "ck_session_report_source",
     ("dashboard", "chat", "routine"), ("dashboard", "chat", "routine", "mcp")),
    ("health_screens", "ck_health_screen_source", ("dashboard", "chat"), ("dashboard", "chat", "mcp")),
)


def _in(values: tuple[str, ...]) -> str:
    return "source IN ('" + "', '".join(values) + "')"


def upgrade() -> None:
    op.add_column("coach_logs", sa.Column("superseded_by", sa.Text(), nullable=True))
    op.add_column("coach_logs", sa.Column("author", sa.Text(), nullable=True))
    op.add_column("illness_episodes", sa.Column("updated_by", sa.Text(), nullable=True))
    op.add_column("session_reports", sa.Column("updated_by", sa.Text(), nullable=True))
    for table, name, _old, new in _SOURCES:
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, _in(new))


def downgrade() -> None:
    """Fails if a row already carries ``mcp``, by design."""
    for table, name, old, _new in _SOURCES:
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, _in(old))
    op.drop_column("session_reports", "updated_by")
    op.drop_column("illness_episodes", "updated_by")
    op.drop_column("coach_logs", "author")
    op.drop_column("coach_logs", "superseded_by")
