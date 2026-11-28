"""session_assessments — the revisioned per-session interpretation record (#322),
and questions.raw_activity_id — the analyst's one question joins back to its activity.

One athlete-scoped row per (activity, revision), keyed on ``raw_activity_id``
rather than ``activity_results.id`` for the reason ``session_reports`` is: the
result row is deleted and re-inserted by every transform, the raw row is updated
in place. Never updated; a later trigger writes the next revision. The FK
cascades so an activity the athlete deletes as a mistaken entry takes its
assessments with it (``delete_logged_activity`` names what went).

``questions.raw_activity_id`` is the foreign key gap 9's design left open: a
situational ask minted about one session (``ask_athlete(activity_key=…)``) now
carries the activity, so its answer can trigger the next revision. ``SET NULL``
on delete — the question outlives a deleted self-report, unlinked.

Stacked on the current head (never an edit of an existing migration: every
migration on ``main`` has already run against production).

Revision ID: 7e2f9c4b1a63
Revises: f4a7c2d9e1b3
Create Date: 2026-09-13

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base  # for the UTCDateTime custom type used in column definitions


# revision identifiers, used by Alembic.
revision: str = '7e2f9c4b1a63'
down_revision: Union[str, Sequence[str], None] = 'f4a7c2d9e1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SCOPED_TABLES = ("session_assessments",)

# Mirrors traen.schemas.session_assessment.ASSESSMENT_TRIGGERS verbatim.
_TRIGGERS = (
    "trigger IN ('sync', 'session_report', 'comment', 'answer', 'wellness_next_morning', "
    "'superseded', 'operator')"
)


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'session_assessments',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('raw_activity_id', sa.Uuid(), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('trigger', sa.Text(), nullable=False),
        sa.Column('trigger_ref', sa.Text(), nullable=True),
        sa.Column('run_id', sa.Text(), nullable=True),
        sa.Column('author', sa.Text(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('snapshot', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('record', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('created_at', traen.db.base.UTCDateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column(
            'athlete_id', sa.Uuid(),
            server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False,
        ),
        sa.CheckConstraint('revision >= 1', name='ck_session_assessment_revision_positive'),
        sa.CheckConstraint(_TRIGGERS, name='ck_session_assessment_trigger'),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['raw_activity_id'], ['raw_activities.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('athlete_id', 'raw_activity_id', 'revision', name='uq_session_assessment_revision'),
    )
    op.create_index(op.f('ix_session_assessments_athlete_id'), 'session_assessments', ['athlete_id'], unique=False)

    # RLS: same tenant policy as the rest of the athlete-scoped store. The traen
    # role owns the table, so FORCE is required. db/session.py stamps
    # app.athlete_id per transaction.
    for table in _SCOPED_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
            "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
        )

    op.add_column('questions', sa.Column('raw_activity_id', sa.Uuid(), nullable=True))
    # NOT VALID, the `5989e65f68e5` shape: adding a validated constraint scans the
    # existing rows, and that scan evaluates `raw_activities`' FORCED RLS policy
    # — `current_setting('app.athlete_id')::uuid`, unset during a migration — so
    # a plain ADD CONSTRAINT fails outright under a NOBYPASSRLS role. Every FUTURE
    # insert or update is still checked in full; the pre-existing rows all carry
    # NULL in the new column and satisfy the rule trivially.
    op.execute(
        "ALTER TABLE questions ADD CONSTRAINT questions_raw_activity_id_fkey "
        "FOREIGN KEY (raw_activity_id) REFERENCES raw_activities (id) ON DELETE SET NULL NOT VALID"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('questions_raw_activity_id_fkey', 'questions', type_='foreignkey')
    op.drop_column('questions', 'raw_activity_id')
    for table in _SCOPED_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.drop_index(op.f('ix_session_assessments_athlete_id'), table_name='session_assessments')
    op.drop_table('session_assessments')
