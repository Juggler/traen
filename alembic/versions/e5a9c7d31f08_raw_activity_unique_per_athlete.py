"""raw_activities uniqueness is per athlete

Revision ID: e5a9c7d31f08
Revises: dbfea2a4c2e2
Create Date: 2026-07-10 12:00:00.000000

The baseline made (provider, provider_activity_id) unique GLOBALLY, but the
sync dedupe SELECT is RLS-scoped to the current athlete — so two athletes
carrying the same provider activity id (a shared/family Garmin account, or two
athletes cut over from copies of the same legacy data) collide: the second
athlete's dedupe sees nothing, the INSERT hits the global constraint, and that
athlete's every sync fails with IntegrityError. Same failure class the
wellness_metrics constraint already fixed (models.py notes it) — fold
athlete_id into the constraint here too.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa  # noqa: F401  (kept for parity with sibling migrations)

# revision identifiers, used by Alembic.
revision: str = 'e5a9c7d31f08'
down_revision: Union[str, Sequence[str], None] = 'dbfea2a4c2e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_unique_constraint(
        'uq_raw_activity_provider_id_athlete',
        'raw_activities',
        ['athlete_id', 'provider', 'provider_activity_id'],
    )
    op.drop_constraint('uq_raw_activity_provider_id', 'raw_activities', type_='unique')


def downgrade() -> None:
    """Downgrade schema."""
    op.create_unique_constraint(
        'uq_raw_activity_provider_id',
        'raw_activities',
        ['provider', 'provider_activity_id'],
    )
    op.drop_constraint('uq_raw_activity_provider_id_athlete', 'raw_activities', type_='unique')
