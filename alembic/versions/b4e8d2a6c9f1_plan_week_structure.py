"""plan week declared microcycle structure

Revision ID: b4e8d2a6c9f1
Revises: e7a2c4f9b1d6
Create Date: 2026-07-22

Bidirectional-signals spec Phase 5: a plan week can declare a deliberate
microcycle shape (alternating | clustered | double_day | shock) so the audit's
spacing flags read in context instead of tripping warnings on every deliberate
dense week. Nullable Text — the vocabulary is enforced at the Pydantic boundary
(WeekFile.structure), matching how other authored week-level fields are stored.
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b4e8d2a6c9f1"
down_revision: Union[str, Sequence[str], None] = "e7a2c4f9b1d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("plan_weeks", sa.Column("structure", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("plan_weeks", "structure")
