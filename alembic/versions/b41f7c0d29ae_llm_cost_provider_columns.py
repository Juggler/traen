"""llm_cost_events gains provider, cost provenance and reasoning tokens

The cost ledger was built when there was one provider and one thing to say about a
number, so ``cost_usd`` carried no story: the Agent SDK reports money, the Messages
API does not, and a null meant "we could not know" without ever saying so. Adding a
second provider makes both gaps load-bearing, because OpenAI reports tokens only —
every one of its rows would be a silent null.

Four columns:

- ``provider`` — the fifth query dimension. Backfilled to ``anthropic`` because that
  is the only thing that has ever written this table.
- ``cost_source`` — ``provider`` | ``computed`` | ``unknown``. Backfilled from what
  the existing rows can actually support: a row with a ``cost_usd`` got it from the
  Agent SDK (``provider``); a row without one never had a number to explain
  (``unknown``). No existing row is ``computed``, because nothing computed one yet.
- ``pricing_revision`` — which rate table produced a ``computed`` cost. NULL
  everywhere on backfill, and correctly so.
- ``reasoning_tokens`` — billed within ``output_tokens`` by both providers, but only
  OpenAI reports the split. NULL for every historical row rather than 0: we do not
  know that thinking was zero, we know it was never separated.

``server_default`` is set on the two NOT NULL columns so the ALTER can run against a
table with rows, and kept afterwards — a default that matches the backfill is one
fewer thing an INSERT has to remember, and both are still written explicitly by
``traen/llm/accounting.py``.

Revision ID: b41f7c0d29ae
Revises: e072d1de0884
"""

import sqlalchemy as sa
from alembic import op

revision = "b41f7c0d29ae"
down_revision = "e072d1de0884"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "llm_cost_events",
        sa.Column("provider", sa.Text(), nullable=False, server_default="anthropic"),
    )
    op.add_column(
        "llm_cost_events",
        sa.Column("cost_source", sa.Text(), nullable=False, server_default="unknown"),
    )
    op.add_column("llm_cost_events", sa.Column("pricing_revision", sa.Text(), nullable=True))
    op.add_column("llm_cost_events", sa.Column("reasoning_tokens", sa.Integer(), nullable=True))
    op.create_index("ix_llm_cost_events_provider", "llm_cost_events", ["provider"])
    # Every pre-existing row with money came from the Agent SDK's own accounting.
    #
    # `llm_cost_events` is RLS-scoped, so a bare UPDATE sees no rows (and errors on
    # the unset `app.athlete_id`). Enter each athlete's scope in turn — the same
    # pattern f6a2b4c8d901 and c9e4f1a7b230 use for athlete-scoped backfills.
    op.execute(
        """
        DO $$
        DECLARE
            target_athlete_id uuid;
        BEGIN
            FOR target_athlete_id IN SELECT id FROM athletes LOOP
                PERFORM set_config('app.athlete_id', target_athlete_id::text, true);
                UPDATE llm_cost_events SET cost_source = 'provider'
                 WHERE cost_usd IS NOT NULL;
            END LOOP;
        END $$;
        """
    )


def downgrade() -> None:
    op.drop_index("ix_llm_cost_events_provider", table_name="llm_cost_events")
    op.drop_column("llm_cost_events", "reasoning_tokens")
    op.drop_column("llm_cost_events", "pricing_revision")
    op.drop_column("llm_cost_events", "cost_source")
    op.drop_column("llm_cost_events", "provider")
