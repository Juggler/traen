"""chat display prefs

Adds the two account-synced coach-chat display preferences to ``chat_settings``:
``show_tool_calls`` (surface the tool-call chips in the transcript) and
``text_size`` (reading size for replies). Both carry a server default so the
column backfills cleanly on the existing production row.

Revision ID: c4e1f7a2b9d0
Revises: b2f4e6a8c1d3
Create Date: 2026-07-12 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'c4e1f7a2b9d0'
down_revision: Union[str, Sequence[str], None] = 'b2f4e6a8c1d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "chat_settings",
        sa.Column("show_tool_calls", sa.Boolean(), server_default="true", nullable=False),
    )
    op.add_column(
        "chat_settings",
        sa.Column("text_size", sa.Text(), server_default="medium", nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("chat_settings", "text_size")
    op.drop_column("chat_settings", "show_tool_calls")
