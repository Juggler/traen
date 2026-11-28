"""routine layer tables

Revision ID: a1c4e7f9b2d0
Revises: f359ee53810e
Create Date: 2026-07-07 13:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a1c4e7f9b2d0'
down_revision: Union[str, Sequence[str], None] = 'f359ee53810e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_ATHLETE_DEFAULT = sa.text("current_setting('app.athlete_id')::uuid")
_SCOPED_TABLES = ("routine_directives", "routine_runs")


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'routine_directives',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('routine', sa.Text(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('active', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('created_at', sa.Text(), nullable=False),
        sa.Column('athlete_id', sa.Uuid(), server_default=_ATHLETE_DEFAULT, nullable=False),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_routine_directives_athlete_id'), 'routine_directives', ['athlete_id'], unique=False)
    op.create_index(op.f('ix_routine_directives_routine'), 'routine_directives', ['routine'], unique=False)

    op.create_table(
        'routine_runs',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('routine', sa.Text(), nullable=False),
        sa.Column('ok', sa.Boolean(), nullable=False),
        sa.Column('num_turns', sa.Integer(), nullable=True),
        sa.Column('cost_usd', sa.Float(), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('ran_at', sa.Text(), nullable=False),
        sa.Column('athlete_id', sa.Uuid(), server_default=_ATHLETE_DEFAULT, nullable=False),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_routine_runs_athlete_id'), 'routine_runs', ['athlete_id'], unique=False)
    op.create_index(op.f('ix_routine_runs_routine'), 'routine_runs', ['routine'], unique=False)
    op.create_index(op.f('ix_routine_runs_ran_at'), 'routine_runs', ['ran_at'], unique=False)

    # RLS: scope every routine-layer row to the athlete on the connection (same
    # tenant policy as the baseline; the traen role owns the tables so FORCE is
    # required). See db/session.py, which stamps app.athlete_id per transaction.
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
    op.drop_index(op.f('ix_routine_runs_ran_at'), table_name='routine_runs')
    op.drop_index(op.f('ix_routine_runs_routine'), table_name='routine_runs')
    op.drop_index(op.f('ix_routine_runs_athlete_id'), table_name='routine_runs')
    op.drop_table('routine_runs')
    op.drop_index(op.f('ix_routine_directives_routine'), table_name='routine_directives')
    op.drop_index(op.f('ix_routine_directives_athlete_id'), table_name='routine_directives')
    op.drop_table('routine_directives')
