"""athlete_claims + athlete_claim_revisions — the typed athlete-model ledger (#327)

One athlete-scoped row per claim of the athlete model (a registry item whose
home section is rendered from claims), keyed on a readable text id
(``clm_<hex>``) because the id lives inline on the rendered page; and an
append-only revision trail carrying the whole claim after every verb. RLS on
both, the ``session_assessments`` shape. The CHECKs mirror
``traen.schemas.claims`` verbatim (status, verb, the statement bound).

Stacked on the current head (never an edit of an existing migration: every
migration on ``main`` has already run against production).

Revision ID: d4e8f1a2b3c5
Revises: f1a4c7e2b9d6
Create Date: 2026-09-19

"""
from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base  # for the UTCDateTime custom type used in column definitions
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd4e8f1a2b3c5'
down_revision: Union[str, Sequence[str], None] = 'f1a4c7e2b9d6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SCOPED_TABLES = ("athlete_claims", "athlete_claim_revisions")

# Mirrors traen.schemas.claims.CLAIM_STATUSES / CLAIM_VERBS / STATEMENT_MAX verbatim.
_STATUSES = "status IN ('active', 'contradicted', 'retired', 'superseded')"
_VERBS = "verb IN ('record', 'migrate', 'confirm', 'contradict', 'retire', 'supersede')"


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'athlete_claims',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('item', sa.Text(), nullable=False),
        sa.Column('page', sa.Text(), nullable=False),
        sa.Column('section', sa.Text(), nullable=False),
        sa.Column('statement', sa.Text(), nullable=False),
        sa.Column('confounders', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('evidence', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('sources', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('confidence', sa.Text(), nullable=False),
        sa.Column('first_seen', sa.Date(), nullable=False),
        sa.Column('last_confirmed', sa.Date(), nullable=False),
        sa.Column('review_after', sa.Date(), nullable=False),
        sa.Column('status', sa.Text(), nullable=False),
        sa.Column('contradicted_by', sa.Text(), nullable=True),
        sa.Column('superseded_by', sa.Text(), nullable=True),
        sa.Column('author', sa.Text(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('created_at', traen.db.base.UTCDateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', traen.db.base.UTCDateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column(
            'athlete_id', sa.Uuid(),
            server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False,
        ),
        sa.CheckConstraint(_STATUSES, name='ck_athlete_claim_status'),
        sa.CheckConstraint("confidence IN ('high', 'medium', 'low')", name='ck_athlete_claim_confidence'),
        sa.CheckConstraint('char_length(statement) <= 280', name='ck_athlete_claim_statement_len'),
        sa.CheckConstraint('revision >= 1', name='ck_athlete_claim_revision_positive'),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['superseded_by'], ['athlete_claims.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_athlete_claims_athlete_id'), 'athlete_claims', ['athlete_id'], unique=False)
    op.create_index('ix_athlete_claims_page', 'athlete_claims', ['athlete_id', 'page'], unique=False)
    op.create_index('ix_athlete_claims_item', 'athlete_claims', ['athlete_id', 'item'], unique=False)

    op.create_table(
        'athlete_claim_revisions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('claim_id', sa.Text(), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('verb', sa.Text(), nullable=False),
        sa.Column('author', sa.Text(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('state', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('ts', traen.db.base.UTCDateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column(
            'athlete_id', sa.Uuid(),
            server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False,
        ),
        sa.CheckConstraint(_VERBS, name='ck_athlete_claim_revision_verb'),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['claim_id'], ['athlete_claims.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('athlete_id', 'claim_id', 'revision', name='uq_athlete_claim_revision'),
    )
    op.create_index(
        op.f('ix_athlete_claim_revisions_athlete_id'), 'athlete_claim_revisions', ['athlete_id'], unique=False
    )

    # RLS: same tenant policy as the rest of the athlete-scoped store. The traen
    # role owns the tables, so FORCE is required. db/session.py stamps
    # app.athlete_id per transaction.
    for table in _SCOPED_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
            "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
        )


def downgrade() -> None:
    """Downgrade schema."""
    for table in reversed(_SCOPED_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.drop_index(op.f('ix_athlete_claim_revisions_athlete_id'), table_name='athlete_claim_revisions')
    op.drop_table('athlete_claim_revisions')
    op.drop_index('ix_athlete_claims_item', table_name='athlete_claims')
    op.drop_index('ix_athlete_claims_page', table_name='athlete_claims')
    op.drop_index(op.f('ix_athlete_claims_athlete_id'), table_name='athlete_claims')
    op.drop_table('athlete_claims')
