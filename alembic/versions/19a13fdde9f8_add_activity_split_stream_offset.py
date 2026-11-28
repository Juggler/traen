"""add activity split stream offset

Revision ID: 19a13fdde9f8
Revises: d5b9f1a3c7e2
Create Date: 2026-07-11 23:22:43.278252

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = '19a13fdde9f8'
down_revision: Union[str, Sequence[str], None] = 'd5b9f1a3c7e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "activity_splits",
        sa.Column("stream_offset_s", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("activity_splits", "stream_offset_s")
