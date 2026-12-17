"""garmin_credentials: the token relay's address and the kept access token (WORKLOG D290)

Additive, four nullable columns; no row changes and nothing is backfilled. ``relay_url_enc`` holds
the address of the athlete's Google Apps Script relay (Fernet ciphertext) and ``relay_saved_at`` when
it was stored; ``api_token_enc`` the last 24-hour access token (Fernet ciphertext) and
``api_token_expires_at`` when it stops working (``traen.db.garmin_models``). The table stays a
secret table (``traen.db.readonly_grants.SECRET_TABLES``) and unread by pages
(``traen.pages.cache.UNREAD_TABLES``), so it needs no new grant or trigger.

The first statement bounds every lock this takes: after five seconds the upgrade fails instead of
queueing readers behind it, and the deploy can be run again.

**Downgrade** drops the four columns, the relay's address and the kept token with them.

Revision ID: 5d7595288dc8
Revises: faa863afeb58
Create Date: 2026-12-17
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "5d7595288dc8"
down_revision: str | None = "faa863afeb58"
branch_labels: str | None = None
depends_on: str | None = None

_TABLE = "garmin_credentials"
_COLUMNS = ("relay_url_enc", "relay_saved_at", "api_token_enc", "api_token_expires_at")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for name in _COLUMNS:
        op.add_column(_TABLE, sa.Column(name, sa.Text(), nullable=True))


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for name in reversed(_COLUMNS):
        op.drop_column(_TABLE, name)
