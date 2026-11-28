"""routine_runs.seq — the order runs were recorded in, for rows that share a ran_at

Revision ID: 7e9861b0fdbb
Revises: d4e8f1a2b3c5
Create Date: 2026-09-25

``ran_at`` is read from the recording process's clock when a run ENDS, and runs
recorded back to back can carry the same value: Windows' clock ticks every
~15.6 ms, and a frozen test clock never moves. Postgres returns rows that tie on
every ORDER BY key in whatever order its scan meets them, so "the latest run" was
luck on a tie — for the pipeline weekly's ledger (the last row per slot), the
author half's "today's review", ``traen routine runs`` and the groom attribution
window. The id cannot break the tie: it is a random ``run_<hex>``.

``seq`` is an identity column. Every insert draws the next value, so it IS the
recording order, and every "latest run" read orders ``ran_at, seq``. ``GENERATED
ALWAYS``: nothing may supply it, so no import or test can put a row out of order.
Rows already on the table are numbered in the order the rewrite scans them; their
``ran_at`` values come from Linux's microsecond clock and do not tie, so no
existing order changes. An INSERT draws an identity column's value without a
USAGE grant on its sequence, so the app role needs nothing new.

Stacked on the current head (never an edit of an existing migration: every
migration on ``main`` has already run against production).
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "7e9861b0fdbb"
down_revision: str | None = "d4e8f1a2b3c5"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("routine_runs", sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False))


def downgrade() -> None:
    op.drop_column("routine_runs", "seq")
