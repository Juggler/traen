"""standing_commitments — recurring activity the plan may not author (gap 22)

One athlete-scoped row per commitment, keyed ``(athlete_id, id)`` with a minted
``c_<hex>``. Its own table rather than a field on ``plan_macro`` for three reasons,
in increasing order of force:

1. The macro is written by ``set_macro``, the COACH'S tool. Storing an athlete-owned
   artifact inside a coach-written document and defending it with a field-diff check
   is the shape gap 9's injury-key finding warns about. A separate table makes coach
   authorship structurally impossible rather than guarded.
2. A commitment needs its own history. A job change ends one commute and begins
   another, and the ended row must survive — it is the only thing that explains last
   spring's bike volume to a dose window read from March. A macro field is
   overwritten in place.
3. It is data the athlete provided, so it is ENDED (``active_to``), never deleted.

Deliberately NO natural key. Gap 20 keys ``AvailabilityWindow`` on
``(span, casefolded reason)`` because an id-less whole-document resubmission has to
recover ids by matching, and its own note adds "do not copy this key to an entity
that is cited". A commitment id IS cited, and a commitment is written one at a time
through its own path, so the row is addressed by its primary key — the same
reasoning ``illness_episodes`` records.

``ck_commitment_match_rule_matches_basis`` is the storage half of the load_basis
contract: ``device`` without a rule attributes nothing (so the realisation rate and
the dose split silently read zero), and ``none`` with a rule would match against
activities that by definition never exist.

Revision ID: e072d1de0884
Revises: c8b17f2e40a9
Create Date: 2026-08-09

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import traen.db.base  # for the UTCDateTime custom type used in column definitions


# revision identifiers, used by Alembic.
revision: str = 'e072d1de0884'
# Restacked onto c8b17f2e40a9 before this ever merged. It was authored against
# d92f4a71c6e8, and `c8b17f2e40a9` (sync outcomes, PR #94) landed on main with the
# SAME parent while this branch was open — two heads, which Alembic cannot resolve
# and which would have reached production as a failed release_command. This is NOT
# the forbidden in-place edit of a migration: that rule protects revisions already
# executed against the production database, and this one has never run anywhere but
# a local test DB.
down_revision: Union[str, Sequence[str], None] = 'c8b17f2e40a9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SCOPED_TABLES = ("standing_commitments",)


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'standing_commitments',
        sa.Column('athlete_id', sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False),
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('label', sa.Text(), nullable=False),
        sa.Column('sport', sa.Text(), nullable=False),
        sa.Column('active_from', sa.Date(), nullable=False),
        sa.Column('active_to', sa.Date(), nullable=True),
        sa.Column('recurrence', sa.JSON(), nullable=False),
        sa.Column('expected', sa.JSON(), nullable=False),
        sa.Column('match_rule', sa.JSON(), nullable=True),
        sa.Column('load_basis', sa.Text(), nullable=False),
        sa.Column('consumes_availability', sa.Boolean(), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('declared_at', sa.Text(), nullable=True),
        sa.Column('revision', sa.Integer(), server_default='1', nullable=False),
        sa.Column('created_at', traen.db.base.UTCDateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', traen.db.base.UTCDateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("id LIKE 'c\\_%'", name='ck_commitment_id_prefix'),
        sa.CheckConstraint("sport IN ('run', 'bike', 'swim', 'strength', 'other')", name='ck_commitment_sport'),
        sa.CheckConstraint("load_basis IN ('device', 'none')", name='ck_commitment_load_basis'),
        sa.CheckConstraint('active_to IS NULL OR active_to >= active_from', name='ck_commitment_active_span'),
        sa.CheckConstraint("(load_basis = 'device') = (match_rule IS NOT NULL)", name='ck_commitment_match_rule_matches_basis'),
        sa.ForeignKeyConstraint(['athlete_id'], ['athletes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('athlete_id', 'id'),
    )
    op.create_index('ix_standing_commitments_active', 'standing_commitments', ['athlete_id', 'active_from', 'active_to'], unique=False)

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


def downgrade() -> None:
    """Downgrade schema."""
    for table in _SCOPED_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.drop_index('ix_standing_commitments_active', table_name='standing_commitments')
    op.drop_table('standing_commitments')
