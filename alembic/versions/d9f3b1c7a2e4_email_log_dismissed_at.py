"""email_log.dismissed_at (athlete message widget)

Revision ID: d9f3b1c7a2e4
Revises: e7c3a91d5f20
Create Date: 2026-07-14 09:00:00.000000

The ``send_athlete_message`` tool now also surfaces each message as a widget on
the dashboard home page. The widget shows every message whose ``sent_on`` is
today and clears the next morning; letting the athlete close one early needs a
per-row flag, so this adds a nullable ``dismissed_at`` (ISO timestamp) to the
existing ``email_log`` row — the same row that already carries the subject/body.

Stacked on head (never edit a landed migration in place): production is already
at ``e7c3a91d5f20``, so this new column DDL runs there exactly once.
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd9f3b1c7a2e4'
down_revision: Union[str, Sequence[str], None] = 'e7c3a91d5f20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Nullable, no default: existing rows are historical sends whose widget window
    # has long passed, so a null dismissed_at is correct for them (they no longer
    # match today's sent_on anyway). RLS on email_log is unchanged.
    op.add_column('email_log', sa.Column('dismissed_at', sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('email_log', 'dismissed_at')
