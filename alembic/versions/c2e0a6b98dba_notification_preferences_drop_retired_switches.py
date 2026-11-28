"""notification_preferences: drop the retired decision and message switches

Revision ID: c2e0a6b98dba
Revises: b1d9f5a87ca9
Create Date: 2026-10-31

The switches of the two push kinds that left with the in-app agents (a staged decision, a coach
message, worklog D5, #585). Nothing reads either column. The table is empty in production: no
athlete has ever flipped a switch (a row is created on the first flip), so no stored value is lost;
the export holds the empty per-athlete files all the same
(``C:/Users/lukad/traen-exports/2026-10-28/tables/notification_preferences/``). The table, its
``question`` and ``plan_change`` switches and its row-level security stay.

The downgrade restores the columns (NOT NULL, default true, the ``c7d2e9a41b58`` definition) at the
end of the table: Postgres cannot put a column back in place, and nothing reads this table by
position.

Stacked on the current head (never an edit of an existing migration: every migration on ``main``
has already run against production).
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "c2e0a6b98dba"
down_revision: str | None = "b1d9f5a87ca9"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.drop_column("notification_preferences", "decision")
    op.drop_column("notification_preferences", "message")


def downgrade() -> None:
    for column in ("decision", "message"):
        op.add_column(
            "notification_preferences",
            sa.Column(column, sa.Boolean(), server_default=sa.text("true"), nullable=False),
        )
