"""store structured strength set execution on activity results

Revision ID: e7c3a91d5f20
Revises: e7c1a9b3f2d4
Create Date: 2026-07-13 00:00:00.000000

``raw_activities.raw_data`` already preserves the canonical validated manual
payload.  This nullable projection makes the set log available to dashboard,
comparison, CLI, and progression reads without introducing a second completion
store or a child table with new RLS/delete responsibilities.
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "e7c3a91d5f20"
down_revision: Union[str, Sequence[str], None] = "e7c1a9b3f2d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the nullable structured strength-set projection."""
    op.add_column(
        "activity_results",
        sa.Column("strength_sets", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    """Remove the strength-set projection."""
    op.drop_column("activity_results", "strength_sets")
