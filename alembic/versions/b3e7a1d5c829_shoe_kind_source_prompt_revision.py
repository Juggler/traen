"""session_shoes.kind_source and shoe_pick_jobs.prompt_revision (WP46 PR 3)

Two nullable columns and one CHECK; nothing existing is dropped or altered.

- ``session_shoes.kind_source``: who named the kind of run on a pick: ``model`` (the pick job's call), ``plan``
  (the plan's workout type by the fixed rule, when the model gave no kind; the line beside the pick says so),
  ``athlete`` (to come). ``ck_session_shoe_kind_source`` holds the three. Existing rows keep NULL, read as the
  model's.
- ``shoe_pick_jobs.prompt_revision``: the prompt revision a job was settled at. A job settled at an older one
  (NULL included) counts as not asked: the sweep queues that same row again. The unique key on athlete, session
  and content (``uq_shoe_pick_job_content``) stays as it is, because the image still running during a deploy
  inserts with it.

Neither column holds athlete-provided data (codes and a number), so the downgrade drops them.

Revision ID: b3e7a1d5c829
Revises: b8d2f4a6c913
Create Date: 2026-11-17
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "b3e7a1d5c829"
down_revision: str | None = "b8d2f4a6c913"
branch_labels: str | None = None
depends_on: str | None = None

_CHECK = "ck_session_shoe_kind_source"


def upgrade() -> None:
    op.add_column("session_shoes", sa.Column("kind_source", sa.String(length=10), nullable=True))
    op.create_check_constraint(
        _CHECK, "session_shoes", "kind_source IS NULL OR kind_source IN ('model', 'plan', 'athlete')",
    )
    op.add_column("shoe_pick_jobs", sa.Column("prompt_revision", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("shoe_pick_jobs", "prompt_revision")
    op.drop_constraint(_CHECK, "session_shoes", type_="check")
    op.drop_column("session_shoes", "kind_source")
