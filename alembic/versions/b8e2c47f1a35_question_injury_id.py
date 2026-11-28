"""questions.injury_id — the rehab series' join (gap 9/15)

A monitoring check-in knows only its own free-text prompt, so nothing could pair
its symptom answers with the exercises loading that structure. This carries the
plan macro's `i_…` injury id, as a plain string rather than a foreign key — the
same pattern `activity_results.planned_session_id` uses for a plan session. A
dangling value degrades the series to "unlinked" and is never an error.

Revision ID: b8e2c47f1a35
Revises: c1f7a3d90b42
Create Date: 2026-08-01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b8e2c47f1a35'
down_revision: Union[str, Sequence[str], None] = 'c1f7a3d90b42'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('questions', sa.Column('injury_id', sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('questions', 'injury_id')
