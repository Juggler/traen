"""swim_parse_jobs, shoe_pick_jobs: a claim token beside the retry counter (WORKLOG D267's open item)

Additive: one ``claim_token`` column on each model-job table, an integer that is never null, 0 on
every row that exists (a constant default, so Postgres stores it without rewriting the table). Every
claim advances it by one and nothing else writes it, so it only grows; ``traen.job_queue`` binds a
claimant's writes to it, where they matched ``attempts``, which the shoe pick sets back to 0 when it
queues a settled job again. No row changes otherwise and nothing is backfilled: a row claimed before
this runs is matched by no token, so its claimant writes nothing more and the row goes stale and is
adopted, as a row is after a deploy anyway.

Both tables stay unread by pages (``traen.pages.cache.UNREAD_TABLES``), so they take no page-version
trigger, and neither is secret or fenced (``traen.db.readonly_grants``): a counter needs no new grant.

The first statement bounds every lock this takes: after five seconds the upgrade fails instead of
queueing readers behind it, and the deploy can be run again.

**Downgrade** drops the two columns.

Revision ID: b178fccabbc8
Revises: 5d7595288dc8
Create Date: 2026-12-18
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "b178fccabbc8"
down_revision: str | None = "5d7595288dc8"
branch_labels: str | None = None
depends_on: str | None = None

_TABLES = ("swim_parse_jobs", "shoe_pick_jobs")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for table in _TABLES:
        op.add_column(table, sa.Column("claim_token", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for table in reversed(_TABLES):
        op.drop_column(table, "claim_token")
