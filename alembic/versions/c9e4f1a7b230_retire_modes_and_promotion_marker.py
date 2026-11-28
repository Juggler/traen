"""rewrite retired chat modes; add questions.promoted_at

Revision ID: c9e4f1a7b230
Revises: b8d5c2e91a47
Create Date: 2026-07-24

Two fixes from review of the ask-channels change:

1. `chat_threads.mode` still holds 'interview'/'decision' for threads created
   before those modes were retired. `ChatMode` is a RESPONSE-model literal, so a
   retired value raises a Pydantic validation error when a thread is serialized
   — taking `GET /api/chat/threads` down with a 500 rather than degrading. The
   runtime also normalizes on read (traen/chat/schemas.normalize_chat_mode), but
   the stored data is rewritten here so the rows are honest.

2. `questions.promoted_at` separates "this ask's display window ended" from
   "groom has written its answer into the wiki". Both were previously carried by
   `active_to`, so an answer submitted near the end of its window and groomed
   after expiry was silently dropped from the integration worklist — the answer
   existed and nothing ever promoted it.

Backfill for (2): every existing one-shot ask whose window has already ended is
marked promoted, preserving today's behaviour for historical rows rather than
resurfacing a backlog of long-dead asks on the next groom run.
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c9e4f1a7b230"
down_revision: Union[str, Sequence[str], None] = "b8d5c2e91a47"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("questions", sa.Column("promoted_at", sa.Text(), nullable=True))
    # Both tables are RLS-scoped, so a bare UPDATE is evaluated against an unset
    # app.athlete_id. Walk the athletes and scope each pass, the same shape the
    # coach_meta backfill uses.
    op.execute(
        """
        DO $$
        DECLARE
            target_athlete_id uuid;
        BEGIN
            FOR target_athlete_id IN SELECT id FROM athletes LOOP
                PERFORM set_config('app.athlete_id', target_athlete_id::text, true);
                UPDATE chat_threads SET mode = 'chat'
                 WHERE mode IN ('interview', 'decision');
                -- Historical one-shot asks whose window already closed: treat as
                -- promoted so the integration worklist starts clean instead of
                -- replaying long-dead answers on the next groom run.
                UPDATE questions SET promoted_at = active_to
                 WHERE cadence = 'once' AND active_to < CURRENT_DATE::text;
            END LOOP;
        END $$;
        """
    )


def downgrade() -> None:
    # The mode rewrite is not reversible — the original value is not recoverable,
    # and 'chat' is a valid mode either way.
    op.drop_column("questions", "promoted_at")
