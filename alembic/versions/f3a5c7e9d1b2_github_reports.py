"""github_reports — the agent design's G4 (GitHub reporting)

- ``github_reports`` (athlete-scoped, RLS + FORCE): one row per unfinished obligation
  reported to GitHub — a logical run (``run:<run_key>``) whose attempts failed or ended
  incomplete, or an obligation past its deadline (``obligation:<root obl id>``) — and the
  one issue it has (``traen.db.routine_models.GitHubReport``). ``key`` is unique per
  athlete, so a repeat failure lands on the same row and the same issue. The row closes
  only when the obligation completes or is retired.

Stacked on the current head (never an edit of an existing migration: every migration on
``main`` has already run against production). A new table: no rows change.

Revision ID: f3a5c7e9d1b2
Revises: e2f4a6c8b0d1
Create Date: 2026-09-27
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "f3a5c7e9d1b2"
down_revision: str | None = "e2f4a6c8b0d1"
branch_labels: str | None = None
depends_on: str | None = None

_SCOPED_TABLES = ("github_reports",)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def upgrade() -> None:
    op.create_table(
        "github_reports",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("owner", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), server_default="open", nullable=False),
        sa.Column("close_reason", sa.Text(), nullable=True),
        sa.Column("close_note", sa.Text(), nullable=True),
        sa.Column("closed_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("closed_by", sa.Text(), nullable=True),
        sa.Column("issue_number", sa.Integer(), nullable=True),
        sa.Column("issue_url", sa.Text(), nullable=True),
        sa.Column("issue_state", sa.Text(), server_default="none", nullable=False),
        sa.Column("occurrences", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("posted", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("first_seen_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("last_seen_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column(
            "athlete_id", sa.Uuid(),
            server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False,
        ),
        sa.CheckConstraint(_in("kind", ("run", "obligation")), name="ck_github_report_kind"),
        sa.CheckConstraint(_in("state", ("open", "closed")), name="ck_github_report_state"),
        sa.CheckConstraint(
            "close_reason IS NULL OR " + _in("close_reason", ("completed", "retired")),
            name="ck_github_report_close_reason",
        ),
        sa.CheckConstraint("(state = 'closed') = (close_reason IS NOT NULL)", name="ck_github_report_closed_has_reason"),
        sa.CheckConstraint(_in("issue_state", ("none", "open", "closed", "unknown")), name="ck_github_report_issue_state"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("athlete_id", "key", name="uq_github_report_key"),
    )
    op.create_index(op.f("ix_github_reports_athlete_id"), "github_reports", ["athlete_id"], unique=False)
    op.create_index(op.f("ix_github_reports_state"), "github_reports", ["state"], unique=False)

    # RLS: the tenant policy of the rest of the athlete-scoped store. The traen role
    # owns the table, so FORCE is required; db/session.py stamps app.athlete_id.
    for table in _SCOPED_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
            "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
        )


def downgrade() -> None:
    for table in _SCOPED_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.drop_index(op.f("ix_github_reports_state"), table_name="github_reports")
    op.drop_index(op.f("ix_github_reports_athlete_id"), table_name="github_reports")
    op.drop_table("github_reports")
