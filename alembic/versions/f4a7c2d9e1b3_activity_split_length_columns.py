"""activity_splits: stroke_count + swim_stroke for pool-length rows (#319)

A pool swim's FIT ``length`` messages become ``activity_splits`` rows with
``split_type`` ``length`` / ``length_idle`` after the laps. Two nullable columns
carry what a length has and a lap does not: the stroke count and the stroke
enum name. Existing rows are untouched (NULL on every lap); the rows themselves
arrive with the next ``traen db retransform`` of the swim archive. RLS on the
table is row-level and unchanged by an added column.

Revision ID: f4a7c2d9e1b3
Revises: c7d2e9a41b58
Create Date: 2026-09-13 10:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f4a7c2d9e1b3'
down_revision: Union[str, Sequence[str], None] = 'c7d2e9a41b58'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("activity_splits", sa.Column("stroke_count", sa.Integer(), nullable=True))
    op.add_column("activity_splits", sa.Column("swim_stroke", sa.String(length=20), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("activity_splits", "swim_stroke")
    op.drop_column("activity_splits", "stroke_count")
