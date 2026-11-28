"""swim_parse_jobs — the swim-report parse as a job the server owns

One row per press of Send on a swim report (``traen/db/interactions_models.py``,
``SwimParseJob``). The press used to hold an HTTP request open for the whole
parse — three samples in series at the highest effort, plus an escalation —
against a browser that gave up after two minutes, so the parse routinely
outlived the request and the athlete's words went with it. The row is what
survives now: a detached task drives the parse and lands the outcome here, a
closed tab or a deploy mid-parse only changes how long the athlete waits, and a
failed parse hands the text back instead of asking for it again.

Athlete-scoped with FORCED row-level security like every other athlete-input
table. Timestamps are ``timestamptz`` (``UTCDateTime``) rather than ISO text
because the stale-heartbeat rule is time arithmetic evaluated in Postgres.

Stacked on the current head; never edit a migration already on ``main``.

Revision ID: f2a7c9d41e58
Revises: d4b1e8f70c39
Create Date: 2026-09-10 10:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f2a7c9d41e58'
down_revision: Union[str, Sequence[str], None] = 'd4b1e8f70c39'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ATHLETE_DEFAULT = sa.text("current_setting('app.athlete_id')::uuid")


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'swim_parse_jobs',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('session_id', sa.Text(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('css_seconds_per_100m', sa.Float(), nullable=True),
        sa.Column('status', sa.Text(), server_default='queued', nullable=False),
        sa.Column('attempts', sa.Integer(), server_default='0', nullable=False),
        sa.Column('progress_done', sa.Integer(), server_default='0', nullable=False),
        sa.Column('progress_total', sa.Integer(), server_default='0', nullable=False),
        sa.Column('result', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('error_detail', sa.Text(), nullable=True),
        sa.Column('created_at', traen.db.base.UTCDateTime(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.Column('started_at', traen.db.base.UTCDateTime(timezone=True), nullable=True),
        sa.Column('heartbeat_at', traen.db.base.UTCDateTime(timezone=True), nullable=True),
        sa.Column('finished_at', traen.db.base.UTCDateTime(timezone=True), nullable=True),
        sa.Column('dismissed_at', traen.db.base.UTCDateTime(timezone=True), nullable=True),
        sa.Column('athlete_id', sa.Uuid(), server_default=_ATHLETE_DEFAULT, nullable=False),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_swim_parse_jobs_athlete_id'), 'swim_parse_jobs', ['athlete_id'], unique=False)
    op.create_index(op.f('ix_swim_parse_jobs_session_id'), 'swim_parse_jobs', ['session_id'], unique=False)
    op.create_index(op.f('ix_swim_parse_jobs_status'), 'swim_parse_jobs', ['status'], unique=False)

    # RLS: scope every job row to the athlete on the connection (the traen role
    # owns the table so FORCE is required). See db/session.py (stamps app.athlete_id).
    op.execute("ALTER TABLE swim_parse_jobs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE swim_parse_jobs FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY swim_parse_jobs_tenant_isolation ON swim_parse_jobs "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP POLICY IF EXISTS swim_parse_jobs_tenant_isolation ON swim_parse_jobs")
    op.execute("ALTER TABLE swim_parse_jobs NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE swim_parse_jobs DISABLE ROW LEVEL SECURITY")
    op.drop_index(op.f('ix_swim_parse_jobs_status'), table_name='swim_parse_jobs')
    op.drop_index(op.f('ix_swim_parse_jobs_session_id'), table_name='swim_parse_jobs')
    op.drop_index(op.f('ix_swim_parse_jobs_athlete_id'), table_name='swim_parse_jobs')
    op.drop_table('swim_parse_jobs')
