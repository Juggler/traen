"""coach_messages.kind takes ``review``, coach_threads.weekly_review: the weekly review in the coach chat (D301)

The kind check constraint is replaced by one that adds ``review`` to the closed list, and ``coach_threads`` takes
``weekly_review`` (boolean, not null, false): switched on for a thread whose monthly cap is lifted, which is the
owner's alone (D300: a friend's thread starts with the default cap), since he asked for the review; every other
thread, and every one made after, stays off until ``traen chat review --on``. No message is touched. FORCE hides
every row from the owner role a migration runs as, so it is lifted for that one update in this transaction. What a
review is: ``traen/chat/review.py``.

The first statement bounds every lock this takes: after five seconds the upgrade fails instead of queueing
readers behind it, and the deploy can be run again.

**Downgrade** refuses while any review message is held (it would have no kind below this revision), then drops the
column and gives the old list back.

Revision ID: d5e2b8c41a07
Revises: c0a7e3d91f42
Create Date: 2026-12-20
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "d5e2b8c41a07"
down_revision = "c0a7e3d91f42"
branch_labels = None
depends_on = None

_OLD = "kind IN ('athlete', 'clock', 'reply', 'results', 'note')"
_NEW = "kind IN ('athlete', 'clock', 'reply', 'results', 'note', 'review')"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_constraint("ck_coach_message_kind", "coach_messages", type_="check")
    op.create_check_constraint("ck_coach_message_kind", "coach_messages", _NEW)
    op.add_column("coach_threads", sa.Column("weekly_review", sa.Boolean(), nullable=False,
                                             server_default=sa.text("false")))
    op.execute("ALTER TABLE coach_threads NO FORCE ROW LEVEL SECURITY")
    op.execute("UPDATE coach_threads SET weekly_review = true WHERE monthly_cap_usd IS NULL")
    op.execute("ALTER TABLE coach_threads FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    """Refuses while a review message is held. FORCE hides every row from the owner, the role a downgrade runs as,
    so it is lifted for the count in this same transaction (a refusal rolls the lift back) and set again."""
    bind = op.get_bind()
    op.execute("ALTER TABLE coach_messages NO FORCE ROW LEVEL SECURITY")
    held = bind.execute(sa.text("SELECT count(*) FROM coach_messages WHERE kind = 'review'")).scalar_one()
    op.execute("ALTER TABLE coach_messages FORCE ROW LEVEL SECURITY")
    if held:
        raise RuntimeError(f"coach_messages holds {held} weekly review messages: their kind has nowhere to go")
    op.drop_column("coach_threads", "weekly_review")
    op.drop_constraint("ck_coach_message_kind", "coach_messages", type_="check")
    op.create_check_constraint("ck_coach_message_kind", "coach_messages", _OLD)
