"""suggestions table

Revision ID: dbfea2a4c2e2
Revises: b7e3a1d9c4f2
Create Date: 2026-07-09 17:47:18.575347

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import traen.db.base  # for the UTCDateTime custom type used in column definitions


# revision identifiers, used by Alembic.
revision: str = 'dbfea2a4c2e2'
down_revision: Union[str, Sequence[str], None] = 'b7e3a1d9c4f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SCOPED_TABLES = ("suggestions",)


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('suggestions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('kind', sa.Text(), server_default='idea', nullable=False),
    sa.Column('source', sa.Text(), server_default='athlete', nullable=False),
    sa.Column('created_at', sa.Text(), nullable=False),
    sa.Column('athlete_id', sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False),
    sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_suggestions_athlete_id'), 'suggestions', ['athlete_id'], unique=False)
    op.create_index(op.f('ix_suggestions_created_at'), 'suggestions', ['created_at'], unique=False)

    # RLS: scope every suggestion to the athlete on the connection (same tenant
    # policy as the rest of the interactive layer; the traen role owns the table so
    # FORCE is required). See db/session.py, which stamps app.athlete_id per txn.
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
    op.drop_index(op.f('ix_suggestions_created_at'), table_name='suggestions')
    op.drop_index(op.f('ix_suggestions_athlete_id'), table_name='suggestions')
    op.drop_table('suggestions')
