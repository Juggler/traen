"""garmin credentials

Revision ID: c3f8a1e6d420
Revises: a1c4e7f9b2d0
Create Date: 2026-07-07 15:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c3f8a1e6d420'
down_revision: Union[str, Sequence[str], None] = 'a1c4e7f9b2d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ATHLETE_DEFAULT = sa.text("current_setting('app.athlete_id')::uuid")
_TABLE = "garmin_credentials"


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        _TABLE,
        sa.Column('athlete_id', sa.Uuid(), server_default=_ATHLETE_DEFAULT, nullable=False),
        sa.Column('email_enc', sa.Text(), nullable=False),
        sa.Column('password_enc', sa.Text(), nullable=False),
        sa.Column('token_enc', sa.Text(), nullable=True),
        sa.Column('token_updated_at', sa.Text(), nullable=True),
        sa.Column('updated_at', sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('athlete_id'),
    )
    # RLS: scope the row to the athlete on the connection (the traen role owns the
    # table so FORCE is required). See db/session.py, which stamps app.athlete_id.
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {_TABLE}_tenant_isolation ON {_TABLE} "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(f"DROP POLICY IF EXISTS {_TABLE}_tenant_isolation ON {_TABLE}")
    op.execute(f"ALTER TABLE {_TABLE} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} DISABLE ROW LEVEL SECURITY")
    op.drop_table(_TABLE)
