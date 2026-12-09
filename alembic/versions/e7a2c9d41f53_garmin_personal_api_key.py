"""garmin_credentials: the athlete's Garmin Personal API key (WORKLOG D219)

Additive, plus two NOT NULLs relaxed; no row changes and nothing is backfilled.

Three nullable columns hold the key Garmin's official Personal API gives every Garmin Connect user
(``traen.garmin.personal_api``): ``api_key_enc``, the key Fernet-encrypted like every other secret in
the row; ``api_key_expires_on``, the expiry the athlete chose when creating it (Garmin does not say it
again); and ``api_key_saved_at``, when it was stored. ``email_enc`` and ``password_enc`` become
nullable: an athlete who connects with a key alone never gives traen a Garmin password. The table stays
a secret table (``traen.db.readonly_grants.SECRET_TABLES``) and unread by pages
(``traen.pages.cache.UNREAD_TABLES``), so it needs no new grant or trigger.

The first statement bounds every lock this takes: after five seconds the upgrade fails instead of
queueing readers behind it, and the deploy can be run again.

**Downgrade** drops the three columns, the stored key with them, and puts the NOT NULLs back, which
fails while a row holds a key and no password: delete such a row first, or stay on this revision.

Revision ID: e7a2c9d41f53
Revises: c4e8a1f6b2d9
Create Date: 2026-12-09
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "e7a2c9d41f53"
down_revision: str | None = "c4e8a1f6b2d9"
branch_labels: str | None = None
depends_on: str | None = None

_TABLE = "garmin_credentials"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(_TABLE, sa.Column("api_key_enc", sa.Text(), nullable=True))
    op.add_column(_TABLE, sa.Column("api_key_expires_on", sa.Date(), nullable=True))
    op.add_column(_TABLE, sa.Column("api_key_saved_at", sa.Text(), nullable=True))
    op.alter_column(_TABLE, "email_enc", existing_type=sa.Text(), nullable=True)
    op.alter_column(_TABLE, "password_enc", existing_type=sa.Text(), nullable=True)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.alter_column(_TABLE, "password_enc", existing_type=sa.Text(), nullable=False)
    op.alter_column(_TABLE, "email_enc", existing_type=sa.Text(), nullable=False)
    op.drop_column(_TABLE, "api_key_saved_at")
    op.drop_column(_TABLE, "api_key_expires_on")
    op.drop_column(_TABLE, "api_key_enc")
