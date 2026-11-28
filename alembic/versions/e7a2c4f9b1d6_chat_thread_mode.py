"""chat thread mode (chat | modify | plan) + per-turn trace mode

Revision ID: e7a2c4f9b1d6
Revises: d9f3b1c7a2e4
Create Date: 2026-07-19

The coach chat grows athlete-selectable modes (traen/chat/modes.py): the
thread carries its current mode (existing threads backfill to 'chat', the
default), and each turn trace records the mode it ran under so latency/cost
can be dissected per mode.
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e7a2c4f9b1d6"
down_revision: Union[str, Sequence[str], None] = "d9f3b1c7a2e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "chat_threads",
        sa.Column("mode", sa.Text(), server_default="chat", nullable=False),
    )
    op.add_column("chat_turn_traces", sa.Column("mode", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("chat_turn_traces", "mode")
    op.drop_column("chat_threads", "mode")
