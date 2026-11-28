"""chat turn traces

Revision ID: d5b9f1a3c7e2
Revises: a3d47e9c51b0
Create Date: 2026-07-10 00:00:00.000000

Operator-facing per-turn performance traces for the coach chat (latency, tokens,
cost, per-tool timings). Athlete-scoped + RLS like the other chat tables.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'd5b9f1a3c7e2'
down_revision: Union[str, Sequence[str], None] = 'a3d47e9c51b0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ATHLETE_DEFAULT = sa.text("current_setting('app.athlete_id')::uuid")


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'chat_turn_traces',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('thread_id', sa.Text(), nullable=False),
        sa.Column('message_id', sa.Integer(), nullable=True),
        sa.Column('model', sa.Text(), nullable=True),
        sa.Column('effort', sa.Text(), nullable=True),
        sa.Column('status', sa.Text(), nullable=False),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('stop_reason', sa.Text(), nullable=True),
        sa.Column('num_turns', sa.Integer(), nullable=True),
        sa.Column('num_tool_calls', sa.Integer(), server_default='0', nullable=False),
        sa.Column('ttft_ms', sa.Integer(), nullable=True),
        sa.Column('ttft_text_ms', sa.Integer(), nullable=True),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('sdk_duration_ms', sa.Integer(), nullable=True),
        sa.Column('api_duration_ms', sa.Integer(), nullable=True),
        sa.Column('input_tokens', sa.Integer(), nullable=True),
        sa.Column('output_tokens', sa.Integer(), nullable=True),
        sa.Column('cache_read_tokens', sa.Integer(), nullable=True),
        sa.Column('cache_write_tokens', sa.Integer(), nullable=True),
        sa.Column('cost_usd', sa.Float(), nullable=True),
        sa.Column('usage', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('tool_timeline', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('created_at', sa.Text(), nullable=False),
        sa.Column('athlete_id', sa.Uuid(), server_default=_ATHLETE_DEFAULT, nullable=False),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['message_id'], ['chat_messages.id'], ),
        sa.ForeignKeyConstraint(['thread_id'], ['chat_threads.id'], ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_chat_turn_traces_athlete_id'), 'chat_turn_traces', ['athlete_id'], unique=False)
    op.create_index(op.f('ix_chat_turn_traces_created_at'), 'chat_turn_traces', ['created_at'], unique=False)
    op.create_index(op.f('ix_chat_turn_traces_thread_id'), 'chat_turn_traces', ['thread_id'], unique=False)

    # RLS: scope every trace row to the athlete on the connection (the traen role
    # owns the table so FORCE is required). See db/session.py (stamps app.athlete_id).
    op.execute("ALTER TABLE chat_turn_traces ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE chat_turn_traces FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY chat_turn_traces_tenant_isolation ON chat_turn_traces "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP POLICY IF EXISTS chat_turn_traces_tenant_isolation ON chat_turn_traces")
    op.execute("ALTER TABLE chat_turn_traces NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE chat_turn_traces DISABLE ROW LEVEL SECURITY")
    op.drop_index(op.f('ix_chat_turn_traces_thread_id'), table_name='chat_turn_traces')
    op.drop_index(op.f('ix_chat_turn_traces_created_at'), table_name='chat_turn_traces')
    op.drop_index(op.f('ix_chat_turn_traces_athlete_id'), table_name='chat_turn_traces')
    op.drop_table('chat_turn_traces')
