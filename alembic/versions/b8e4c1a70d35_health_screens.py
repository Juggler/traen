"""health_screens — the weekly OSTRC-H2 health screen (gap 10)

One athlete-scoped row per ISO week, keyed ``(athlete_id, iso_week)`` like
``plan_weeks``: the instrument's recall window is seven days and this system's
planning unit is the ISO week, so "was week W screened?" needs no date
arithmetic and re-answering is an update in place rather than a duplicate.

The four OSTRC-H2 items are stored as OPTION INDICES, never as scores — the
athlete's answer is the fact, the 0-100 severity is a published function of it
and is computed on read.

Revision ID: b8e4c1a70d35
Revises: d4a91c62e807
Create Date: 2026-08-05

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import traen.db.base  # for the UTCDateTime custom type used in column definitions


# revision identifiers, used by Alembic.
revision: str = 'b8e4c1a70d35'
down_revision: Union[str, Sequence[str], None] = 'd4a91c62e807'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SCOPED_TABLES = ("health_screens",)


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'health_screens',
        sa.Column('athlete_id', sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False),
        sa.Column('iso_week', sa.Text(), nullable=False),
        sa.Column('participation', sa.Integer(), nullable=False),
        sa.Column('training_volume', sa.Integer(), nullable=True),
        sa.Column('performance', sa.Integer(), nullable=True),
        sa.Column('symptoms', sa.Integer(), nullable=True),
        sa.Column('problems', sa.JSON(), nullable=True),
        sa.Column('source', sa.Text(), nullable=False),
        sa.Column('created_at', traen.db.base.UTCDateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', traen.db.base.UTCDateTime(), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('participation BETWEEN 0 AND 3', name='ck_health_screen_participation_range'),
        sa.CheckConstraint('performance IS NULL OR (performance BETWEEN 0 AND 4)', name='ck_health_screen_performance_range'),
        sa.CheckConstraint('symptoms IS NULL OR (symptoms BETWEEN 0 AND 3)', name='ck_health_screen_symptoms_range'),
        sa.CheckConstraint('training_volume IS NULL OR (training_volume BETWEEN 0 AND 4)', name='ck_health_screen_volume_range'),
        sa.CheckConstraint("source IN ('dashboard', 'chat')", name='ck_health_screen_source'),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('athlete_id', 'iso_week'),
    )

    # RLS: same tenant policy as the rest of the athlete-scoped store. The traen
    # role owns the table, so FORCE is required. db/session.py stamps
    # app.athlete_id per transaction.
    for table in _SCOPED_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
            "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
        )


def downgrade() -> None:
    """Downgrade schema."""
    for table in _SCOPED_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.drop_table('health_screens')
