"""shoe_pick_jobs: the shoe-pick job's queue (WP45, PR 3)

The sweep in the app's background (``traen.shoes.pick_job``) queues one row per planned run and content it asks
the model about; a worker in the app process claims it, calls the model and stores the pick on
``session_shoes``. One new athlete-scoped table (``traen.db.shoe_models.ShoePickJob``); nothing existing is
dropped or altered.

- One job per athlete, session and content (``uq_shoe_pick_job_content``): a session is asked about once per
  content, whatever the answer.
- Row-level security enabled and forced with the tenant policy of the rest of the store. No page reads the queue
  (``traen.pages.cache.UNREAD_TABLES``), so it gets no ``bump_athlete_data_version`` trigger.
- ``traen_app`` gets its DML through the owner's default privileges.

The rows hold no athlete-provided data (a session id, a content hash, codes), so the downgrade drops the table.

Revision ID: d7f3b1a8c264
Revises: c4e8a2f6b913
Create Date: 2026-11-16
"""

from __future__ import annotations

import sqlalchemy as sa

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "d7f3b1a8c264"
down_revision: str | None = "c4e8a2f6b913"
branch_labels: str | None = None
depends_on: str | None = None

_TABLE = "shoe_pick_jobs"
_ATHLETE_DEFAULT = sa.text("current_setting('app.athlete_id')::uuid")


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="queued", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("outcome", sa.String(length=20), nullable=True),
        sa.Column("rule_row", sa.String(length=20), nullable=True),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("started_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("heartbeat_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("finished_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("athlete_id", sa.Uuid(), server_default=_ATHLETE_DEFAULT, nullable=False),
        sa.CheckConstraint("status IN ('queued', 'running', 'done', 'failed')", name="ck_shoe_pick_job_status"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_shoe_pick_jobs_athlete_id"), _TABLE, ["athlete_id"], unique=False)
    op.create_index(op.f("ix_shoe_pick_jobs_status"), _TABLE, ["status"], unique=False)
    op.create_index("uq_shoe_pick_job_content", _TABLE, ["athlete_id", "session_id", "content_hash"], unique=True)
    # RLS: the migrating role owns the table, so FORCE is required; db/session.py stamps app.athlete_id.
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {_TABLE}_tenant_isolation ON {_TABLE} "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {_TABLE}_tenant_isolation ON {_TABLE}")
    op.drop_index("uq_shoe_pick_job_content", table_name=_TABLE)
    op.drop_index(op.f("ix_shoe_pick_jobs_status"), table_name=_TABLE)
    op.drop_index(op.f("ix_shoe_pick_jobs_athlete_id"), table_name=_TABLE)
    op.drop_table(_TABLE)
