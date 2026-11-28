"""illness_episodes — acute illness as a bounded, dated episode (gap 11)

One athlete-scoped row per episode, keyed ``(athlete_id, id)`` with a minted
``il_<hex>``. Deliberately NOT a natural key: every candidate an illness has
moves (``onset_date`` when the athlete corrects it, a syndrome label across a
season), and a table row is addressed by its primary key rather than recovered by
matching, so it does not need one. What replaces it is the invariant illness
actually has — **at most one OPEN episode per athlete**, as a partial unique
index on ``athlete_id WHERE resolved_date IS NULL``.

``onset_date`` is a DATE, which is the whole point of the table:
``athlete_profile.injuries[].onset`` is free text ("2023-09", "Sep 2023") and
therefore cannot be intersected with a training window, which is why gap 3's
determinant row for a recorded course has never had a counter.

Revision ID: a71c3e5d9b04
Revises: c3f81b6d4a02
Create Date: 2026-08-06

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import traen.db.base  # for the UTCDateTime custom type used in column definitions


# revision identifiers, used by Alembic.
revision: str = 'a71c3e5d9b04'
down_revision: Union[str, Sequence[str], None] = 'c3f81b6d4a02'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SCOPED_TABLES = ("illness_episodes",)


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'illness_episodes',
        sa.Column('athlete_id', sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False),
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('onset_date', sa.Date(), nullable=False),
        sa.Column('resolved_date', sa.Date(), nullable=True),
        sa.Column('returned_date', sa.Date(), nullable=True),
        sa.Column('symptoms', sa.Text(), nullable=False),
        sa.Column('systemic', sa.Text(), nullable=False),
        sa.Column('fever', sa.Text(), nullable=False),
        sa.Column('respiratory', sa.Text(), nullable=False),
        sa.Column('gastrointestinal', sa.Text(), nullable=False),
        sa.Column('restriction', sa.Text(), nullable=False),
        sa.Column('restriction_note', sa.Text(), nullable=True),
        sa.Column('relapse_of', sa.Text(), nullable=True),
        sa.Column('source', sa.Text(), nullable=False),
        sa.Column('created_at', traen.db.base.UTCDateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', traen.db.base.UTCDateTime(), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("id LIKE 'il\\_%'", name='ck_illness_id_prefix'),
        sa.CheckConstraint("systemic IN ('systemic', 'localized', 'unclear')", name='ck_illness_systemic'),
        sa.CheckConstraint("fever IN ('yes', 'no', 'unknown')", name='ck_illness_fever'),
        sa.CheckConstraint("respiratory IN ('yes', 'no', 'unknown')", name='ck_illness_respiratory'),
        sa.CheckConstraint("gastrointestinal IN ('yes', 'no', 'unknown')", name='ck_illness_gastrointestinal'),
        sa.CheckConstraint("restriction IN ('none', 'reduced', 'stopped')", name='ck_illness_restriction'),
        sa.CheckConstraint("source IN ('dashboard', 'chat', 'health_screen')", name='ck_illness_source'),
        sa.CheckConstraint('returned_date IS NULL OR returned_date >= onset_date', name='ck_illness_returned_after_onset'),
        sa.CheckConstraint('resolved_date IS NULL OR resolved_date >= onset_date', name='ck_illness_resolved_after_onset'),
        sa.CheckConstraint('resolved_date IS NULL OR returned_date IS NULL OR resolved_date >= returned_date', name='ck_illness_resolved_after_returned'),
        sa.CheckConstraint("resolved_date IS NULL OR restriction = 'none'", name='ck_illness_resolved_has_no_restriction'),
        sa.CheckConstraint('relapse_of IS NULL OR relapse_of <> id', name='ck_illness_relapse_self'),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('athlete_id', 'id'),
        sa.ForeignKeyConstraint(
            ['athlete_id', 'relapse_of'],
            ['illness_episodes.athlete_id', 'illness_episodes.id'],
            ondelete='SET NULL',
            name='fk_illness_relapse_of',
        ),
    )
    op.create_index('ix_illness_episodes_onset', 'illness_episodes', ['athlete_id', 'onset_date'])
    # THE invariant that replaces a natural key. Partial, so any number of closed
    # episodes may coexist — an illness recurs, and two upper-respiratory
    # episodes in a season are two rows.
    op.create_index(
        'uq_illness_one_open_per_athlete',
        'illness_episodes',
        ['athlete_id'],
        unique=True,
        postgresql_where=sa.text('resolved_date IS NULL'),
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
    op.drop_index('uq_illness_one_open_per_athlete', table_name='illness_episodes')
    op.drop_index('ix_illness_episodes_onset', table_name='illness_episodes')
    op.drop_table('illness_episodes')
