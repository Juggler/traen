"""plan_macro.availability_windows — dated exceptions to the time budget (gap 20)

`weekly_availability` is one per-weekday budget applied to every week of the
season, so the audit scored a training camp, a work trip and a pool closure
against an ordinary week. Measured on the live store before this landed: 9 of 9
AVAILABILITY_EXCEEDED flags fell on a day inside a camp block and 0 of 9 fell
outside it.

Its own JSON column rather than nesting inside `weekly_availability`, which is
typed dict[str, float] with a weekday-key validator and is the field the
knowledge registry's presence rule reads — nesting there breaks all three.
Gap 2 needed no migration for RaceDemands because a demand nests inside an
already-JSON `goal_races`; a macro-level list has no such parent.

Nullable, so the existing row needs no backfill: absent means "no windows
declared", which resolves to today's behaviour exactly.

Revision ID: d4a91c62e807
Revises: b8e2c47f1a35
Create Date: 2026-08-02

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd4a91c62e807'
down_revision: Union[str, Sequence[str], None] = 'b8e2c47f1a35'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('plan_macro', sa.Column('availability_windows', sa.JSON(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('plan_macro', 'availability_windows')
