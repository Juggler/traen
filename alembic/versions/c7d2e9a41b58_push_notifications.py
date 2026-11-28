"""push notifications: push_subscriptions + notification_preferences + notification_log

Revision ID: c7d2e9a41b58
Revises: 9b3e7c1d4a20
Create Date: 2026-09-13 12:00:00.000000

The mobile notification layer (traen/notifications/, traen/db/notification_models.py):
the devices an athlete enabled (their Web Push subscriptions), the per-kind
switches on their profile (one row per athlete, every kind on by default), and
the dispatch log that is both the audit trail and the coalescing source.

All three are athlete-scoped with the same tenant policy as the rest of the
interactive layer (the traen role owns the tables, so FORCE is required — see
db/session.py, which stamps app.athlete_id per transaction). Stacked on the
current head, never an edit of a landed migration: production is already at
9b3e7c1d4a20, so this DDL runs there exactly once.
"""
from typing import Sequence, Union

import sqlalchemy as sa

import traen.db.base  # for the UTCDateTime custom type used in column definitions
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c7d2e9a41b58'
down_revision: Union[str, Sequence[str], None] = '9b3e7c1d4a20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SCOPED_TABLES = ("push_subscriptions", "notification_preferences", "notification_log")
_ATHLETE_DEFAULT = sa.text("current_setting('app.athlete_id')::uuid")


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'push_subscriptions',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('endpoint', sa.Text(), nullable=False),
        sa.Column('p256dh', sa.Text(), nullable=False),
        sa.Column('auth', sa.Text(), nullable=False),
        sa.Column('user_agent', sa.Text(), nullable=True),
        sa.Column('created_at', traen.db.base.UTCDateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('last_seen_at', traen.db.base.UTCDateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('last_sent_at', traen.db.base.UTCDateTime(timezone=True), nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('athlete_id', sa.Uuid(), server_default=_ATHLETE_DEFAULT, nullable=False),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('athlete_id', 'endpoint', name='uq_push_subscriptions_endpoint'),
    )
    op.create_index(op.f('ix_push_subscriptions_athlete_id'), 'push_subscriptions', ['athlete_id'], unique=False)

    op.create_table(
        'notification_preferences',
        sa.Column('athlete_id', sa.Uuid(), server_default=_ATHLETE_DEFAULT, nullable=False),
        sa.Column('question', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('decision', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('plan_change', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('message', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('updated_at', traen.db.base.UTCDateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('athlete_id'),
    )

    op.create_table(
        'notification_log',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('kind', sa.Text(), nullable=False),
        sa.Column('title', sa.Text(), nullable=False),
        sa.Column('body', sa.Text(), nullable=True),
        sa.Column('navigate', sa.Text(), nullable=False),
        sa.Column('tag', sa.Text(), nullable=True),
        sa.Column('source_id', sa.Text(), nullable=True),
        sa.Column('devices', sa.Integer(), nullable=False),
        sa.Column('delivered', sa.Integer(), nullable=False),
        sa.Column('failed', sa.Integer(), nullable=False),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('created_at', traen.db.base.UTCDateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('athlete_id', sa.Uuid(), server_default=_ATHLETE_DEFAULT, nullable=False),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_notification_log_athlete_id'), 'notification_log', ['athlete_id'], unique=False)
    op.create_index('ix_notification_log_kind_created', 'notification_log', ['athlete_id', 'kind', 'created_at'],
                    unique=False)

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
    op.drop_index('ix_notification_log_kind_created', table_name='notification_log')
    op.drop_index(op.f('ix_notification_log_athlete_id'), table_name='notification_log')
    op.drop_table('notification_log')
    op.drop_table('notification_preferences')
    op.drop_index(op.f('ix_push_subscriptions_athlete_id'), table_name='push_subscriptions')
    op.drop_table('push_subscriptions')
