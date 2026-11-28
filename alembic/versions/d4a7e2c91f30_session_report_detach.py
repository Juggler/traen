"""session_reports may outlive their activity: un-ticking keeps the athlete's words (OD-8)

Un-ticking a session deletes its manual activity (the owner's "untoggle = delete", 2026-07-09),
and the post-session record used to go with it. The record stays now, detached:
``raw_activity_id`` goes NULL and three new columns say where it came from.

Every existing row is attached and is untouched: the new columns are NULL on all of them and the
column change rewrites nothing. The unique key ``(athlete_id, raw_activity_id)`` admits several
detached rows as it stands (NULLs are distinct). Row-level security is the table's policy, unchanged.

Revision ID: d4a7e2c91f30
Revises: c2e0a6b98dba
Create Date: 2026-10-31

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import traen.db.base  # for the UTCDateTime custom type used in column definitions


# revision identifiers, used by Alembic.
revision: str = 'd4a7e2c91f30'
down_revision: Union[str, Sequence[str], None] = 'c2e0a6b98dba'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column('session_reports', 'raw_activity_id', existing_type=sa.Uuid(), nullable=True)
    op.add_column('session_reports', sa.Column('detached_from_key', sa.Text(), nullable=True))
    op.add_column('session_reports', sa.Column('detached_from_session', sa.Text(), nullable=True))
    op.add_column('session_reports', sa.Column('detached_at', traen.db.base.UTCDateTime(), nullable=True))
    op.create_check_constraint(
        'ck_session_report_attached_or_detached',
        'session_reports',
        "(raw_activity_id IS NOT NULL AND detached_from_key IS NULL AND detached_from_session IS NULL "
        "AND detached_at IS NULL) "
        "OR (raw_activity_id IS NULL AND detached_from_key IS NOT NULL AND detached_at IS NOT NULL)",
    )


def downgrade() -> None:
    """Downgrade schema.

    A detached row has no place in the old table, and it holds the athlete's words, so nothing
    deletes it: SET NOT NULL refuses while one exists, and the transaction leaves everything as it
    was. Re-attach or export those rows first.
    """
    op.drop_constraint('ck_session_report_attached_or_detached', 'session_reports', type_='check')
    op.alter_column('session_reports', 'raw_activity_id', existing_type=sa.Uuid(), nullable=False)
    op.drop_column('session_reports', 'detached_at')
    op.drop_column('session_reports', 'detached_from_session')
    op.drop_column('session_reports', 'detached_from_key')
