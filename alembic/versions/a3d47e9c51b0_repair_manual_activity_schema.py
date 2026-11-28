"""repair: apply the manual-activity schema as a real migration

Revision ID: a3d47e9c51b0
Revises: e5a9c7d31f08
Create Date: 2026-07-10 19:10:00.000000

The manual-activity feature (PR #11) edited ALREADY-APPLIED migrations in
place — adding ``activity_results.title`` + ``raw_activities.superseded_by``
to the baseline and deleting ``session_completions`` from the interactive-layer
migration. Production's alembic_version was already at head, so ``traen coach
upgrade`` no-op'd: the deployed model selected columns the database never got
(``UndefinedColumn: activity_results.title`` — a 500 on every snapshot).

This migration restores the invariant: the in-place edits are reverted to the
content production actually ran, and the schema change ships HERE instead.

- add the two new columns (IF NOT EXISTS: a database built while the edited
  baseline was on main already has them);
- retire ``session_completions``: its rows are the athlete's manually-marked
  completions, which the new code no longer reads — they are preserved in a
  ``retired`` schema (invisible to autogenerate) instead of dropped, so the
  data can be backfilled into manual activities later if wanted.
"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a3d47e9c51b0'
down_revision: Union[str, Sequence[str], None] = 'e5a9c7d31f08'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("ALTER TABLE activity_results ADD COLUMN IF NOT EXISTS title VARCHAR(120)")
    op.execute("ALTER TABLE raw_activities ADD COLUMN IF NOT EXISTS superseded_by VARCHAR(255)")
    # Move (not drop) the retired completions overlay: production still holds
    # the athlete's marked-done rows. The `retired` schema is outside
    # autogenerate's scan, so the drift guard sees the model-matching schema.
    op.execute("CREATE SCHEMA IF NOT EXISTS retired")
    op.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('public.session_completions') IS NOT NULL THEN
                IF to_regclass('retired.session_completions') IS NULL THEN
                    ALTER TABLE public.session_completions SET SCHEMA retired;
                ELSE
                    -- A prior run already preserved the real data (dev/test DBs
                    -- rebuild public repeatedly); later copies are disposable.
                    DROP TABLE public.session_completions;
                END IF;
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('retired.session_completions') IS NOT NULL THEN
                ALTER TABLE retired.session_completions SET SCHEMA public;
            END IF;
        END $$;
        """
    )
    op.execute("ALTER TABLE activity_results DROP COLUMN IF EXISTS title")
    op.execute("ALTER TABLE raw_activities DROP COLUMN IF EXISTS superseded_by")
