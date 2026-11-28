"""session_reports — the post-session record (gap 9/12/15)

One athlete-scoped row per activity, keyed on ``raw_activity_id`` rather than
``activity_results.id``: the latter is deleted and re-inserted by every
transform, so a record keyed on it would be orphaned by ``traen db retransform``
(the failure that stranded gap 1's capability observations on 2026-07-31).
``raw_activities`` rows are updated in place by both a re-sync and a retransform.

Revision ID: c1f7a3d90b42
Revises: d4c8f1b6e307
Create Date: 2026-08-01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import traen.db.base  # for the UTCDateTime custom type used in column definitions


# revision identifiers, used by Alembic.
revision: str = 'c1f7a3d90b42'
down_revision: Union[str, Sequence[str], None] = 'd4c8f1b6e307'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SCOPED_TABLES = ("session_reports",)


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'session_reports',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('raw_activity_id', sa.Uuid(), nullable=False),
        sa.Column('session_rpe', sa.Integer(), nullable=True),
        sa.Column('feel', sa.Integer(), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('carbs_g', sa.Float(), nullable=True),
        sa.Column('fluid_ml', sa.Float(), nullable=True),
        sa.Column('sodium_mg', sa.Float(), nullable=True),
        sa.Column('gi_severity', sa.Integer(), nullable=True),
        sa.Column('gi_note', sa.Text(), nullable=True),
        sa.Column('fuelling_note', sa.Text(), nullable=True),
        sa.Column('source', sa.Text(), nullable=False),
        sa.Column('created_at', traen.db.base.UTCDateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', traen.db.base.UTCDateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('athlete_id', sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False),
        sa.CheckConstraint('carbs_g IS NULL OR carbs_g >= 0', name='ck_session_report_carbs_nonneg'),
        sa.CheckConstraint('feel IS NULL OR (feel BETWEEN 1 AND 5)', name='ck_session_report_feel_range'),
        sa.CheckConstraint('fluid_ml IS NULL OR fluid_ml >= 0', name='ck_session_report_fluid_nonneg'),
        sa.CheckConstraint('gi_severity IS NULL OR (gi_severity BETWEEN 0 AND 10)', name='ck_session_report_gi_range'),
        sa.CheckConstraint('session_rpe IS NULL OR (session_rpe BETWEEN 1 AND 10)', name='ck_session_report_rpe_range'),
        sa.CheckConstraint('sodium_mg IS NULL OR sodium_mg >= 0', name='ck_session_report_sodium_nonneg'),
        sa.CheckConstraint("source IN ('dashboard', 'chat', 'routine')", name='ck_session_report_source'),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['raw_activity_id'], ['raw_activities.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('athlete_id', 'raw_activity_id', name='uq_session_report_raw'),
    )
    op.create_index(op.f('ix_session_reports_athlete_id'), 'session_reports', ['athlete_id'], unique=False)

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
    op.drop_index(op.f('ix_session_reports_athlete_id'), table_name='session_reports')
    op.drop_table('session_reports')
