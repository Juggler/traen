"""coach_epochs.kept; the kind ``card`` of a chat message

What the in-app coach starts from (``traen/chat/card.py``, ``traen/chat/compaction.py``): the athlete card that comes
with a day's first message, and the latest messages an epoch keeps word for word after its summary. One nullable column
and one value more in a closed list; no row changes, so the release before this one runs on it as it is. ``kept`` holds
the conversation's words, so it is fenced from the read-only role, which is granted ``coach_epochs`` by column
(``traen.db.readonly_grants``) and so never gains it.

The first statement bounds every lock this takes: after five seconds the upgrade fails instead of queueing
readers behind it, and the deploy can be run again.

**Downgrade** refuses while a card is held, whose kind would have nowhere to go. ``kept`` goes with it: every word in it
is also in ``coach_messages``.

Revision ID: f6a1c9e4b275
Revises: d3e8b5c1a946
Create Date: 2027-01-01
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "f6a1c9e4b275"
down_revision = "d3e8b5c1a946"
branch_labels = None
depends_on = None

_OLD = "kind IN ('athlete', 'clock', 'reply', 'results', 'note', 'review', 'check', 'look')"
_NEW = "kind IN ('athlete', 'clock', 'reply', 'results', 'note', 'review', 'check', 'look', 'card')"


def _kinds(allowed: str) -> None:
    op.drop_constraint("ck_coach_message_kind", "coach_messages", type_="check")
    op.create_check_constraint("ck_coach_message_kind", "coach_messages", allowed)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    _kinds(_NEW)
    op.add_column("coach_epochs", sa.Column("kept", sa.Text(), nullable=True))


def downgrade() -> None:
    # FORCE hides every row from the owner, the role a downgrade runs as: it is lifted for the count in this same
    # transaction, and a refusal rolls the lift back.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("ALTER TABLE coach_messages NO FORCE ROW LEVEL SECURITY")
    held = op.get_bind().execute(sa.text("SELECT count(*) FROM coach_messages WHERE kind = 'card'")).scalar_one()
    op.execute("ALTER TABLE coach_messages FORCE ROW LEVEL SECURITY")
    if held:
        raise RuntimeError(f"coach_messages holds {held} messages of kind card: their kind has nowhere to go")
    op.drop_column("coach_epochs", "kept")
    _kinds(_OLD)
