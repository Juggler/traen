"""email log table

Revision ID: b2f4e6a8c1d3
Revises: 19a13fdde9f8
Create Date: 2026-07-12 18:00:00.000000

The audit trail + per-day rate-limit key for the send_email notification tool.
Athlete-scoped like every athlete-owned table (RLS), so a connection only ever
sees or writes its own athlete's rows.
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b2f4e6a8c1d3'
down_revision: Union[str, Sequence[str], None] = '19a13fdde9f8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_ATHLETE_DEFAULT = sa.text("current_setting('app.athlete_id')::uuid")


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'email_log',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('to_addr', sa.Text(), nullable=False),
        sa.Column('subject', sa.Text(), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('provider', sa.Text(), nullable=False),
        sa.Column('provider_message_id', sa.Text(), nullable=True),
        sa.Column('routine', sa.Text(), nullable=True),
        sa.Column('sent_on', sa.Text(), nullable=False),
        sa.Column('created_at', sa.Text(), nullable=False),
        sa.Column('athlete_id', sa.Uuid(), server_default=_ATHLETE_DEFAULT, nullable=False),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_email_log_athlete_id'), 'email_log', ['athlete_id'], unique=False)
    op.create_index(op.f('ix_email_log_sent_on'), 'email_log', ['sent_on'], unique=False)
    op.create_index(op.f('ix_email_log_created_at'), 'email_log', ['created_at'], unique=False)

    # RLS: scope every email_log row to the athlete on the connection (same tenant
    # policy as the baseline; the traen role owns the table so FORCE is required).
    # See db/session.py, which stamps app.athlete_id per transaction.
    op.execute("ALTER TABLE email_log ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE email_log FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY email_log_tenant_isolation ON email_log "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP POLICY IF EXISTS email_log_tenant_isolation ON email_log")
    op.execute("ALTER TABLE email_log NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE email_log DISABLE ROW LEVEL SECURITY")
    op.drop_index(op.f('ix_email_log_created_at'), table_name='email_log')
    op.drop_index(op.f('ix_email_log_sent_on'), table_name='email_log')
    op.drop_index(op.f('ix_email_log_athlete_id'), table_name='email_log')
    op.drop_table('email_log')
