"""garmin_credentials: the retired sign-in's columns dropped (WORKLOG D272)

The second step of D105 for the unofficial Garmin sign-in: the image deployed with ``d91c3cf6a075`` no
longer maps these columns, so this one drops them while it runs. Gone with them: the Garmin email,
password and token still stored for an athlete with no key (the dormant second athlete's), erased on
the owner's word (2026-12-12). What stays is each row's key, its expiry, when it was saved and
``updated_at``; a row that held only the sign-in is left holding no key, which reads as "not
connected" like no row at all.

The first statement bounds the lock the drop takes: after five seconds the upgrade fails instead of
queueing readers behind it, and the deploy can be run again.

**Downgrade** puts the five columns back, empty (``token_version`` 0): what was dropped is gone.

Revision ID: faa863afeb58
Revises: d91c3cf6a075
Create Date: 2026-12-12
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "faa863afeb58"
down_revision: str | None = "d91c3cf6a075"
branch_labels: str | None = None
depends_on: str | None = None

_TABLE = "garmin_credentials"
_TEXT_COLUMNS = ("email_enc", "password_enc", "token_enc", "token_updated_at")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_column(_TABLE, "token_version")
    for name in reversed(_TEXT_COLUMNS):
        op.drop_column(_TABLE, name)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for name in _TEXT_COLUMNS:
        op.add_column(_TABLE, sa.Column(name, sa.Text(), nullable=True))
    op.add_column(_TABLE, sa.Column("token_version", sa.Integer(), server_default="0", nullable=False))
