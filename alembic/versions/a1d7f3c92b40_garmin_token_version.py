"""garmin token version counter

Adds ``token_version`` to the (LIVE) ``garmin_credentials`` table: a monotonic
counter bumped on every token write, replacing ``token_updated_at`` as the
compare-and-swap token for stale-lineage detection.

A wall-clock timestamp cannot serve as a version token. Two writes landing in the
same clock tick share a value — 15.6 ms on Windows/py3.12, and non-zero on any
platform — so a stale blob could pass the "unchanged since I read it" guard and
clobber a live rotation; NTP stepping the clock backwards opens the same hole.
Garmin rotates the refresh token on every grant, so a clobbered rotation bricks
the athlete until a manual re-onboard. The counter is exact whatever the clock does.

``token_updated_at`` stays, now display-only ("last refreshed").

Server-defaulted to 0 so existing production rows backfill cleanly: a row mid-flight
across the upgrade reads baseline 0 and its write bumps to 1, which is exactly the
first-mint path. No RLS change — the table's tenant-isolation policy already covers
every column.

Stacked on the current head (never edit the create-table migration in place; the
garmin_credentials table has already run against production).

Revision ID: a1d7f3c92b40
Revises: d4c8f1b6e307
Create Date: 2026-08-02 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'a1d7f3c92b40'
down_revision: Union[str, Sequence[str], None] = 'd4c8f1b6e307'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "garmin_credentials",
        sa.Column("token_version", sa.Integer(), server_default="0", nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("garmin_credentials", "token_version")
