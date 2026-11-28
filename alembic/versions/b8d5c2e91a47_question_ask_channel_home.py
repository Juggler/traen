"""questions gain channel + home + why (the situational ask path)

Revision ID: b8d5c2e91a47
Revises: 3baa694c300b
Create Date: 2026-07-24

A `Question` row was already "a thing the coach asked this athlete, with a
window, an answer, and a per-date answer ledger" — it lacked only a home (where
a durable answer belongs) and a channel (card vs. conversation). Adding those
two turns it into the store for situational asks: the questions a coach decides
it needs answered because of what THIS athlete asked for, which no fixed
knowledge registry could anticipate.

`channel` defaults to 'card', which is correct for every pre-existing row (they
are all monitoring check-ins), so no backfill is needed. `home` and `why` stay
null for monitoring questions — their answers are episodic signal, not durable
knowledge, and nothing should promote them to the wiki.

See docs/superpowers/specs/2026-07-24-athlete-ask-channels-design.md.
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b8d5c2e91a47"
down_revision: Union[str, Sequence[str], None] = "3baa694c300b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "questions",
        sa.Column("channel", sa.Text(), server_default="card", nullable=False),
    )
    op.add_column("questions", sa.Column("home", sa.Text(), nullable=True))
    op.add_column("questions", sa.Column("why", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("questions", "why")
    op.drop_column("questions", "home")
    op.drop_column("questions", "channel")
