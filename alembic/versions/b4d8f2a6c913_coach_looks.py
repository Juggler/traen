"""coach_looks; coach_threads.between_reviews, questions.look_when, session_reports.words_at; the kind ``look``

What the coach looks at between two weekly reviews (``traen/chat/looks.py``). A new table, empty; three new columns and
one value more in a closed list (``coach_messages.kind``). Nothing stored changes but the new switch: ``between_reviews`` starts where the weekly
review is on, since it is that review's work brought forward, and is off for every other thread and every one made
after, until ``traen chat looks --on``. FORCE hides every row from the owner role a migration runs as, so it is lifted
for that one update in this transaction. The release before this one runs on the new schema as it is.

``coach_looks`` is athlete-scoped with the tenant policy of the rest of the store (ENABLE + FORCE). It holds ids, days,
kinds and counts, never text, so the read-only role reads it whole. No data-version trigger: no stored page reads it
(``traen.pages.cache.UNREAD_TABLES``).

The first statement bounds every lock this takes: after five seconds the upgrade fails instead of queueing
readers behind it, and the deploy can be run again.

**Downgrade** refuses while a look's message is held (it would have no kind below this revision) or a check-in carries
the answer its coach looks at. ``words_at`` goes with it: it repeats when a record's words were written.

Revision ID: b4d8f2a6c913
Revises: a9c3e6f1b742
Create Date: 2026-12-30
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base
from alembic import op

revision = "b4d8f2a6c913"
down_revision = "a9c3e6f1b742"
branch_labels = None
depends_on = None

_TABLE = "coach_looks"
_OLD = "kind IN ('athlete', 'clock', 'reply', 'results', 'note', 'review', 'check')"
_NEW = "kind IN ('athlete', 'clock', 'reply', 'results', 'note', 'review', 'check', 'look')"


def _held(table: str, condition: str) -> int:
    """How many rows of ``table`` meet ``condition``. FORCE hides every row from the owner, the role a downgrade runs
    as, so it is lifted for the count in this same transaction (a refusal rolls the lift back) and set again."""
    op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    held = op.get_bind().execute(sa.text(f"SELECT count(*) FROM {table} WHERE {condition}")).scalar_one()
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    return held


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        _TABLE,
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("events", postgresql.JSONB(), nullable=False),
        sa.Column("outcome", sa.String(length=10), nullable=True),
        sa.Column("changes", sa.Integer(), server_default="0", nullable=False),
        sa.Column("asks", sa.Boolean(), nullable=True),
        sa.Column("mattered", postgresql.JSONB(none_as_null=True), nullable=True),
        sa.Column("told_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("athlete_id", sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"),
                  nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "outcome IS NULL OR outcome IN ('changed', 'asked', 'no_change', 'failed', 'stopped')",
            name="ck_coach_look_outcome"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["turn_id"], ["coach_turns.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("turn_id", name="uq_coach_look_turn"),
    )
    op.create_index(op.f("ix_coach_looks_athlete_id"), _TABLE, ["athlete_id"], unique=False)
    op.create_index("ix_coach_look_created", _TABLE, ["athlete_id", "created_at"], unique=False)
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {_TABLE}_tenant_isolation ON {_TABLE} "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )
    op.drop_constraint("ck_coach_message_kind", "coach_messages", type_="check")
    op.create_check_constraint("ck_coach_message_kind", "coach_messages", _NEW)
    op.add_column("questions", sa.Column("look_when", sa.Text(), nullable=True))
    op.add_column("session_reports", sa.Column("words_at", traen.db.base.UTCDateTime(), nullable=True))
    op.add_column("coach_threads", sa.Column("between_reviews", sa.Boolean(), nullable=False,
                                             server_default=sa.text("false")))
    op.execute("ALTER TABLE coach_threads NO FORCE ROW LEVEL SECURITY")
    op.execute("UPDATE coach_threads SET between_reviews = true WHERE weekly_review")
    op.execute("ALTER TABLE coach_threads FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    if held := _held("coach_messages", "kind = 'look'"):
        raise RuntimeError(f"coach_messages holds {held} messages of kind look: their kind has nowhere to go")
    if held := _held("questions", "look_when IS NOT NULL"):
        raise RuntimeError(f"questions holds {held} check-ins with a look_when: it has nowhere to go")
    op.drop_column("coach_threads", "between_reviews")
    op.drop_column("questions", "look_when")
    op.drop_column("session_reports", "words_at")
    op.drop_constraint("ck_coach_message_kind", "coach_messages", type_="check")
    op.create_check_constraint("ck_coach_message_kind", "coach_messages", _OLD)
    op.drop_table(_TABLE)
