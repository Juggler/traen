"""athletes.timezone — the athlete's own calendar zone

Revision ID: b8e2d4f6a1c3
Revises: c3f9a1d7e2b4
Create Date: 2026-09-03

Load, week grouping, plan matching and supersession keyed on the UTC date of
``activity_results.started_at`` while the plan, the wellness rows and the
check-in answers live on the athlete's calendar (agent-data-pipeline audit
§2.14). The Dockerfile pins ``TZ=Europe/Copenhagen`` for the whole circle as
an interim; this column is the real fix it names.

An IANA name (``Europe/Copenhagen``), NULL on every existing row and NULL for
every new athlete until someone sets it (`traen athlete set-timezone`, the
`set_athlete_timezone` tool) — and NULL keeps exactly the pinned-process
behaviour, so nothing changes for an athlete nobody has configured.
Validated at the write path (``traen.timezone.zone_from_name``); the table
is the unscoped operator registry, so no RLS policy is touched.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "b8e2d4f6a1c3"
down_revision: str | None = "c3f9a1d7e2b4"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("athletes", sa.Column("timezone", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("athletes", "timezone")
