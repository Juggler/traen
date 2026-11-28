"""sync_runs records what a run actually did; raw_activities counts FIT attempts

STACKED on ``d92f4a71c6e8``, never an edit to it — every migration on ``main`` has
already run against production, so an in-place edit would pass the drift guard and
CI while never executing there (the failure that took the dashboard down on
2026-07-10).

Why:

``sync_runs`` recorded only successful runs and only the window they covered. That
made two live failures invisible. A crashed sync wrote no row at all, so "broken"
and "fine" left identical evidence. And a run that completed while pulling nothing
looked exactly like a run that completed with a full week of training — one
athlete's feed had been returning zero observed wellness metrics for nine
consecutive days behind green syncs. ``status`` plus the outcome counters make both
states readable; ``wellness_observed`` in particular is what separates "the athlete
rested" from "the watch stopped reporting".

Counters are NULLABLE on purpose: rows written before this migration carry no
counts, and absent must read as "not recorded", never as zero — a backfilled 0
would look exactly like the dead-feed signature the health checks hunt for.
``status`` takes a server default of 'ok' because every pre-existing row was, by
construction, a successful run.

``raw_activities.fit_attempts`` bounds FIT re-downloads. The sync listing window now
reaches back weeks (so a late upload can still be found), which means an activity
Garmin holds no FIT for stays permanently in view; without a ceiling it would be
re-requested on every run forever.

Revision ID: c8b17f2e40a9
Revises: d92f4a71c6e8
Create Date: 2026-08-09

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c8b17f2e40a9'
down_revision: Union[str, Sequence[str], None] = 'd92f4a71c6e8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'sync_runs',
        sa.Column('status', sa.String(length=16), server_default='ok', nullable=False),
    )
    op.add_column('sync_runs', sa.Column('error', sa.Text(), nullable=True))
    for col in (
        'listed_activities',
        'new_activities',
        'transformed',
        'transform_failed',
        'fit_failures',
        'wellness_days_fetched',
        'wellness_observed',
    ):
        op.add_column('sync_runs', sa.Column(col, sa.Integer(), nullable=True))

    op.add_column(
        'raw_activities',
        sa.Column('fit_attempts', sa.Integer(), server_default='0', nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('raw_activities', 'fit_attempts')
    for col in (
        'wellness_observed',
        'wellness_days_fetched',
        'fit_failures',
        'transform_failed',
        'transformed',
        'new_activities',
        'listed_activities',
    ):
        op.drop_column('sync_runs', col)
    op.drop_column('sync_runs', 'error')
    op.drop_column('sync_runs', 'status')
