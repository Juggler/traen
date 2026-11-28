"""llm cost events ledger

Revision ID: c8f4a2d7b3e9
Revises: b4e8d2a6c9f1
Create Date: 2026-07-23 00:00:00.000000

The LLM cost ledger: one append-only row per (agent run × model), written by
traen/llm/accounting.py for every server-side Claude spend (chat turns, routine
runs). Athlete-scoped + RLS like the other operator-observability tables.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'c8f4a2d7b3e9'
down_revision: Union[str, Sequence[str], None] = 'b4e8d2a6c9f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ATHLETE_DEFAULT = sa.text("current_setting('app.athlete_id')::uuid")


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'llm_cost_events',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('occurred_at', sa.Text(), nullable=False),
        sa.Column('consumer', sa.Text(), nullable=False),
        sa.Column('model', sa.Text(), nullable=False),
        sa.Column('cost_usd', sa.Float(), nullable=True),
        sa.Column('input_tokens', sa.Integer(), nullable=True),
        sa.Column('output_tokens', sa.Integer(), nullable=True),
        sa.Column('cache_read_tokens', sa.Integer(), nullable=True),
        sa.Column('cache_write_tokens', sa.Integer(), nullable=True),
        sa.Column('session_id', sa.Text(), nullable=True),
        sa.Column('detail', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('athlete_id', sa.Uuid(), server_default=_ATHLETE_DEFAULT, nullable=False),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_llm_cost_events_athlete_id'), 'llm_cost_events', ['athlete_id'], unique=False)
    op.create_index(op.f('ix_llm_cost_events_consumer'), 'llm_cost_events', ['consumer'], unique=False)
    op.create_index(op.f('ix_llm_cost_events_model'), 'llm_cost_events', ['model'], unique=False)
    op.create_index(op.f('ix_llm_cost_events_occurred_at'), 'llm_cost_events', ['occurred_at'], unique=False)

    # RLS: scope every ledger row to the athlete on the connection (the traen role
    # owns the table so FORCE is required). See db/session.py (stamps app.athlete_id).
    op.execute("ALTER TABLE llm_cost_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE llm_cost_events FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY llm_cost_events_tenant_isolation ON llm_cost_events "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP POLICY IF EXISTS llm_cost_events_tenant_isolation ON llm_cost_events")
    op.execute("ALTER TABLE llm_cost_events NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE llm_cost_events DISABLE ROW LEVEL SECURITY")
    op.drop_index(op.f('ix_llm_cost_events_occurred_at'), table_name='llm_cost_events')
    op.drop_index(op.f('ix_llm_cost_events_model'), table_name='llm_cost_events')
    op.drop_index(op.f('ix_llm_cost_events_consumer'), table_name='llm_cost_events')
    op.drop_index(op.f('ix_llm_cost_events_athlete_id'), table_name='llm_cost_events')
    op.drop_table('llm_cost_events')
