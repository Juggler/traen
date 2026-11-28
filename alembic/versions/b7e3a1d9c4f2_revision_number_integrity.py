"""revision-number integrity: unique (entity, revision) per athlete

Revision ID: b7e3a1d9c4f2
Revises: a011d16e70a5
Create Date: 2026-07-09 18:30:00.000000

The write verbs used to hardcode revision=1 when creating a live row, so a
tombstoned entity coming back (revert, a put with the same id, a re-import)
restarted its numbering and collided with the rows already recorded in
plan_revisions / wiki_revisions (live incident 2026-07-02: session
s_ed6eac0972 got a second r1 after a delete-then-revert, corrupting history
order and making `revert --to 1` ambiguous). The writers now allocate
max(history)+1; these unique indexes make any regression fail loudly at commit
instead of silently corrupting revision ordering.

Revision numbers are per-athlete (RLS), so the uniqueness is scoped by
athlete_id — two athletes can each hold revision 1 for their own entity.

Data repair: the original cut of this migration assumed empty tables, but the
deployed database already carried the duplicate rows the incident produced, so
`CREATE UNIQUE INDEX` aborted. Before building each index we renumber the
duplicates: within an entity the earliest row (smallest id) keeps its revision
and every later collision is bumped to max(revision)+1, +2, … in id order, which
appends the erroneous duplicates after the real history and leaves every
previously-unique revision untouched. On clean/empty data (CI, dev, a fresh
bootstrap) it updates zero rows, so behaviour there is unchanged.
"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b7e3a1d9c4f2'
down_revision: Union[str, Sequence[str], None] = 'a011d16e70a5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (table, entity-identifying columns) — the partition a revision number is unique within.
_REVISION_TABLES = (
    ("plan_revisions", "athlete_id, entity_kind, entity_id"),
    ("wiki_revisions", "athlete_id, slug"),
)


def _dedup_revisions(table: str, entity_cols: str) -> None:
    """Renumber duplicate (entity, revision) rows so the unique index can build.

    Keep the earliest row (smallest id) at each existing revision; bump every later
    collision to max(revision)+1, +2, … per entity, ordered by id. A no-op (zero
    rows updated) on data that is already clean.
    """
    op.execute(
        f"""
        WITH ranked AS (
            SELECT id, revision,
                   ROW_NUMBER() OVER (PARTITION BY {entity_cols}, revision ORDER BY id) AS rn,
                   MAX(revision) OVER (PARTITION BY {entity_cols}) AS max_rev,
                   {entity_cols}
            FROM {table}
        ),
        dups AS (
            SELECT id,
                   (max_rev + ROW_NUMBER() OVER (PARTITION BY {entity_cols} ORDER BY id))::int AS new_rev
            FROM ranked
            WHERE rn > 1
        )
        UPDATE {table} t
        SET revision = dups.new_rev
        FROM dups
        WHERE t.id = dups.id
        """
    )


def upgrade() -> None:
    """Upgrade schema."""
    # The renumber is cross-tenant DML, but these tables FORCE row-level security
    # and a migration connection sets no app.athlete_id — so drop FORCE for the
    # repair (the migrating role owns the tables, so it then bypasses RLS) and
    # restore it immediately. The ALTER holds an ACCESS EXCLUSIVE lock for the whole
    # migration transaction, so no other session ever observes the un-forced state.
    for table, entity_cols in _REVISION_TABLES:
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        _dedup_revisions(table, entity_cols)
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")

    op.create_index(
        'ux_plan_revisions_entity_revision',
        'plan_revisions',
        ['athlete_id', 'entity_kind', 'entity_id', 'revision'],
        unique=True,
    )
    op.create_index(
        'ux_wiki_revisions_slug_revision',
        'wiki_revisions',
        ['athlete_id', 'slug', 'revision'],
        unique=True,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ux_wiki_revisions_slug_revision', table_name='wiki_revisions')
    op.drop_index('ux_plan_revisions_entity_revision', table_name='plan_revisions')
