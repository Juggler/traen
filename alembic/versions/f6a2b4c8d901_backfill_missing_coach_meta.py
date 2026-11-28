"""backfill missing per-athlete coach meta rows

Revision ID: f6a2b4c8d901
Revises: c4e1f7a2b9d0
Create Date: 2026-07-13 12:00:00.000000

Early multi-user provisioning ran through Neon's owner role, which carries
BYPASSRLS. The scoped ``get_meta_or_none()`` seed check therefore saw the
default athlete's row and skipped creating ``coach_meta`` for new athletes.
Once runtime traffic moved to the RLS-enforcing app role, wiki and macro writes
failed when they tried to increment the missing per-athlete change counter.

Set the tenant GUC for each insert so this repair also runs under the
NOBYPASSRLS role used by CI. Existing counters are preserved; missing counters
start at zero because the historical default row was shared across tenants and
cannot be attributed safely.
"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f6a2b4c8d901"
down_revision: Union[str, Sequence[str], None] = "c4e1f7a2b9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Seed the required singleton for every existing athlete missing one."""
    op.execute(
        """
        DO $$
        DECLARE
            target_athlete_id uuid;
        BEGIN
            FOR target_athlete_id IN SELECT id FROM athletes LOOP
                PERFORM set_config('app.athlete_id', target_athlete_id::text, true);
                INSERT INTO coach_meta (
                    athlete_id, change_seq, synced_change_seq, updated_at
                ) VALUES (
                    target_athlete_id, 0, 0, CURRENT_TIMESTAMP::text
                )
                ON CONFLICT (athlete_id) DO NOTHING;
            END LOOP;
        END $$;
        """
    )


def downgrade() -> None:
    """Do not remove repaired tenant data on downgrade."""
