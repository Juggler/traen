"""page_views: when each page was last served to the athlete (WP22, WORKLOG D48)

A page is rebuilt ahead of its next view (``traen.pages.rebuild``) only if the athlete opened it
recently, so the rebuild needs to know which pages they open. ``page_views`` holds, per athlete and
page, when it was last served: written by the serving path at most once an hour per page.

Athlete-scoped (RLS + FORCE, the policy of the rest of the store) and derived: deleting a row only
means a page is not rebuilt ahead until its next view. No page reads it, so it carries no
``bump_athlete_data_version`` trigger and writing it moves no data version
(``traen.pages.cache.UNREAD_TABLES``). ``traen_app`` reads and writes it through the owner's default
privileges.

Revision ID: b9d4e1f7a3c2
Revises: e3b7c5a9d2f4
Create Date: 2026-11-05
"""

from __future__ import annotations

import sqlalchemy as sa

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "b9d4e1f7a3c2"
down_revision: str | None = "e3b7c5a9d2f4"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "page_views",
        sa.Column(
            "athlete_id", sa.Uuid(),
            server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False,
        ),
        sa.Column("page", sa.Text(), nullable=False),
        sa.Column("last_served_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("athlete_id", "page"),
    )
    # RLS: the tenant policy of the rest of the athlete-scoped store. The migrating role owns
    # the table, so FORCE is required; db/session.py stamps app.athlete_id.
    op.execute("ALTER TABLE page_views ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE page_views FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY page_views_tenant_isolation ON page_views "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )


def downgrade() -> None:
    """Drops the record: derived, never athlete data."""
    op.drop_table("page_views")
