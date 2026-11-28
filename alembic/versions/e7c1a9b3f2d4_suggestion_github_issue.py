"""suggestion github issue mirror

Adds the GitHub-issue-mirror columns to the (LIVE) ``suggestions`` table:
``issue_status`` (pending | created | failed | skipped), ``issue_number``,
``issue_url``, ``issue_error``. All nullable / server-defaulted, so the columns
backfill cleanly on existing production rows. No RLS change — the table's
``suggestions_tenant_isolation`` policy already covers every column.

Stacked on the current head (never edit the create-table migration in place; the
suggestions table has already run against production).

Revision ID: e7c1a9b3f2d4
Revises: f6a2b4c8d901
Create Date: 2026-07-13 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'e7c1a9b3f2d4'
down_revision: Union[str, Sequence[str], None] = 'f6a2b4c8d901'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "suggestions",
        sa.Column("issue_status", sa.Text(), server_default="pending", nullable=False),
    )
    op.add_column("suggestions", sa.Column("issue_number", sa.Integer(), nullable=True))
    op.add_column("suggestions", sa.Column("issue_url", sa.Text(), nullable=True))
    op.add_column("suggestions", sa.Column("issue_error", sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("suggestions", "issue_error")
    op.drop_column("suggestions", "issue_url")
    op.drop_column("suggestions", "issue_number")
    op.drop_column("suggestions", "issue_status")
