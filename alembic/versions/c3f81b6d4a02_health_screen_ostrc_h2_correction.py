"""health screens: the real OSTRC-H2 shape (gap 10 review response)

STACKED, never an edit of ``b8e4c1a70d35``. That migration is on ``main`` and the
Fly release command has already run it against production — editing it in place
would pass the drift guard and CI and never execute there, leaving the deployed
model referencing schema that does not exist. That exact failure took the
dashboard down on 2026-07-10 (see ``a3d47e9c51b0_*.py``).

What changes, and why:

- **The instrument was not OSTRC-H2.** ``b8e4c1a70d35`` allowed option indices
  0-4 on items 2 and 3, which is the 2013 OSTRC-O table (five options, scored
  0/6/13/19/25). The 2020 update aligned every item to **four** options at
  0/8/17/25, so the ranges narrow to 0-3.
- **The instrument repeats per health problem.** The published introduction tells
  the athlete to begin with their worst problem and register the others at the
  end. Four item columns on the week row cannot hold that, so the items move to a
  child table and the week row becomes the record that the week was screened.

Safe to narrow and to drop: ``health_screens`` was created minutes before this and
holds **0 rows in production**, verified read-only against Neon on 2026-08-05
(``scripts/gap10_live_state_probe.py``). Nothing satisfies or violates the old
CHECKs because nothing exists, and no athlete-provided data is destroyed — there
is none.

Revision ID: c3f81b6d4a02
Revises: b8e4c1a70d35
Create Date: 2026-08-05

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import traen.db.base  # for the UTCDateTime custom type used in column definitions


# revision identifiers, used by Alembic.
revision: str = 'c3f81b6d4a02'
down_revision: Union[str, Sequence[str], None] = 'b8e4c1a70d35'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # The week row keeps only what makes it a record that the week was screened.
    for name in (
        'ck_health_screen_participation_range',
        'ck_health_screen_volume_range',
        'ck_health_screen_performance_range',
        'ck_health_screen_symptoms_range',
    ):
        op.drop_constraint(name, 'health_screens', type_='check')
    for column in ('participation', 'training_volume', 'performance', 'symptoms', 'problems'):
        op.drop_column('health_screens', column)

    op.create_table(
        'health_screen_problems',
        sa.Column('athlete_id', sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False),
        sa.Column('iso_week', sa.Text(), nullable=False),
        sa.Column('ordinal', sa.Integer(), nullable=False),
        sa.Column('problem_type', sa.Text(), nullable=False),
        sa.Column('location', sa.Text(), nullable=True),
        sa.Column('participation', sa.Integer(), nullable=False),
        sa.Column('training_volume', sa.Integer(), nullable=True),
        sa.Column('performance', sa.Integer(), nullable=True),
        sa.Column('symptoms', sa.Integer(), nullable=False),
        sa.Column('created_at', traen.db.base.UTCDateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', traen.db.base.UTCDateTime(), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('ordinal >= 0', name='ck_health_problem_ordinal'),
        sa.CheckConstraint('participation BETWEEN 0 AND 3', name='ck_health_problem_participation'),
        sa.CheckConstraint('performance IS NULL OR (performance BETWEEN 0 AND 3)', name='ck_health_problem_performance'),
        sa.CheckConstraint('symptoms BETWEEN 0 AND 3', name='ck_health_problem_symptoms'),
        sa.CheckConstraint('training_volume IS NULL OR (training_volume BETWEEN 0 AND 3)', name='ck_health_problem_volume'),
        sa.CheckConstraint('(training_volume IS NULL) = (performance IS NULL)', name='ck_health_problem_skip_pair'),
        sa.CheckConstraint('(participation = 3) = (training_volume IS NULL)', name='ck_health_problem_skip_matches_item1'),
        sa.CheckConstraint("problem_type IN ('injury', 'illness', 'mental_health')", name='ck_health_problem_type'),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(
            ['athlete_id', 'iso_week'],
            ['health_screens.athlete_id', 'health_screens.iso_week'],
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('athlete_id', 'iso_week', 'ordinal'),
    )
    op.create_index('ix_health_screen_problems_week', 'health_screen_problems', ['athlete_id', 'iso_week'], unique=False)

    # RLS, same tenant policy as every other athlete-scoped table. The traen role
    # owns it, so FORCE is required.
    op.execute("ALTER TABLE health_screen_problems ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE health_screen_problems FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY health_screen_problems_tenant_isolation ON health_screen_problems "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP POLICY IF EXISTS health_screen_problems_tenant_isolation ON health_screen_problems")
    op.execute("ALTER TABLE health_screen_problems NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE health_screen_problems DISABLE ROW LEVEL SECURITY")
    op.drop_index('ix_health_screen_problems_week', table_name='health_screen_problems')
    op.drop_table('health_screen_problems')

    op.add_column('health_screens', sa.Column('problems', sa.JSON(), nullable=True))
    op.add_column('health_screens', sa.Column('symptoms', sa.Integer(), nullable=True))
    op.add_column('health_screens', sa.Column('performance', sa.Integer(), nullable=True))
    op.add_column('health_screens', sa.Column('training_volume', sa.Integer(), nullable=True))
    op.add_column('health_screens', sa.Column('participation', sa.Integer(), nullable=False, server_default='0'))
    op.alter_column('health_screens', 'participation', server_default=None)
    op.create_check_constraint('ck_health_screen_participation_range', 'health_screens', 'participation BETWEEN 0 AND 3')
    op.create_check_constraint('ck_health_screen_volume_range', 'health_screens', 'training_volume IS NULL OR (training_volume BETWEEN 0 AND 4)')
    op.create_check_constraint('ck_health_screen_performance_range', 'health_screens', 'performance IS NULL OR (performance BETWEEN 0 AND 4)')
    op.create_check_constraint('ck_health_screen_symptoms_range', 'health_screens', 'symptoms IS NULL OR (symptoms BETWEEN 0 AND 3)')
