"""drop plan_revisions.assessment_id and coach_meta.synced_change_seq (WP32 step 4, WORKLOG D57, D103, D104)

Two columns nothing reads, each dropped with its ORM field:

- ``plan_revisions.assessment_id`` named the capability assessment a ``capability`` justification
  rested on. The assessments' tables left with ``e8a6c2d54f76`` (their export keeps them), the
  foreign key and the check that bound the column left with ``e3a1c7d09f21``, and no writer has set
  it since. The owner: "Drop the empty two" (2026-11-16, D103).
- ``coach_meta.synced_change_seq`` was the plan sync's "last synced" counter of the single-operator
  era. Nothing reads it; its only writer was ``seed_athlete``, which wrote 0. The owner: "Yes, drop it
  too" (2026-11-16, D104, to "Drop coach_meta.synced_change_seq too, with its one value (21) recorded
  in the migration?").

What production held on 2026-11-16 at ``c07893e12031`` (read-only role, per athlete scope and the
placeholder tenant's; counts and catalog only):

- ``plan_revisions``: 685, 113 and 0 rows in the three tenants, 798 in all; ``assessment_id`` (``text``,
  nullable, no default) is set on none.
- ``coach_meta``: one row per tenant, three in all; ``synced_change_seq`` (``integer``, NOT NULL, no
  default) is 0 on each of the two users' rows and **21 on the placeholder tenant's row**
  (``00000000-0000-0000-0000-000000000001``, the tenant no user belongs to). That 21 is the only value
  this migration loses; it is recorded here, and the downgrade does not bring it back.
- No constraint, index, trigger, view or statistics object depends on either column, and no
  function's source names either.

Irreversible in production: no row sets ``assessment_id``; ``synced_change_seq`` is 0 on the two
users' rows and 21 on the placeholder tenant's row, and that number is recorded above.

``upgrade`` first counts the ``plan_revisions`` rows with ``assessment_id`` set and refuses, naming the
count and never a value, if there is one: that would mean the production count above was wrong, and a
person must look before history is dropped. ``synced_change_seq`` has no such guard: its values are
known and the owner approved losing them.

What the guard sees. Production's migrating role, ``traen_owner``, is neither a superuser nor
BYPASSRLS; it owns ``plan_revisions`` and ``coach_meta``, and both have row-level security enabled and
FORCED (read on 2026-11-16 from ``pg_roles`` and ``pg_class``). The tenant policy reads
``current_setting('app.athlete_id')``, which no migration sets, so an unscoped count would fail, and the
guard does not switch row security off. It counts per tenant instead: for each row of ``athletes`` (a
registry without row security) it stamps ``set_config('app.athlete_id', id, true)`` and collects the
ids of that tenant's rows with ``assessment_id`` set. Every ``plan_revisions`` row references an
``athletes`` row (``plan_revisions_athlete_id_fkey``), so the tenants together are the whole table.
The ids are collected as a set, so under a role that bypasses row security, where each pass sees the
whole table, the count is still exact. When it is done the guard puts ``app.athlete_id`` back as it
found it; a setting that was never defined in the session cannot be undefined again, so it comes
back as the empty string, which the policy's ``::uuid`` cast refuses just as it refused the unset one.

No ``CASCADE`` and no ``IF EXISTS``: nothing depends on either column, so an unexpected dependant, or a
database without one of them, fails here loudly.

``downgrade`` adds both columns back as they stood at ``c07893e12031``, in the last position of their
tables (Postgres appends a re-added column; it stood 11th of 17 in ``plan_revisions`` and 3rd of 4 in
``coach_meta``):

- ``plan_revisions.assessment_id``: ``text``, nullable, no default, no constraint, empty.
- ``coach_meta.synced_change_seq``: ``integer``, NOT NULL, no default, 0 on every row. It is added
  with ``DEFAULT 0`` (which fills the existing rows without a rewrite or a row trigger) and the default
  is then dropped. The 21 does not come back.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "4a68bf36f5f5"
down_revision: str | None = "c07893e12031"
branch_labels: str | None = None
depends_on: str | None = None


_STAMP = sa.text("SELECT set_config('app.athlete_id', :value, true)")


def _rows_with_assessment_id(bind: sa.Connection) -> set[int]:
    """The ids of every tenant's ``plan_revisions`` rows with ``assessment_id`` set, one tenant at a
    time under its own scope; ``app.athlete_id`` is left as it was found."""
    found = bind.execute(sa.text("SELECT current_setting('app.athlete_id', true)")).scalar_one()
    held: set[int] = set()
    for athlete_id in bind.execute(sa.text("SELECT id FROM athletes ORDER BY id")).scalars().all():
        bind.execute(_STAMP, {"value": str(athlete_id)})
        held.update(bind.execute(
            sa.text("SELECT id FROM plan_revisions WHERE assessment_id IS NOT NULL")
        ).scalars())
    bind.execute(_STAMP, {"value": found if found is not None else ""})
    return held


def upgrade() -> None:
    held = len(_rows_with_assessment_id(op.get_bind()))
    if held:
        raise RuntimeError(
            f"[{revision}] plan_revisions.assessment_id is set on {held} row(s); production counted none. "
            "Look at those rows before dropping the column. Nothing was changed."
        )
    op.execute("ALTER TABLE plan_revisions DROP COLUMN assessment_id")
    op.execute("ALTER TABLE coach_meta DROP COLUMN synced_change_seq")


def downgrade() -> None:
    op.execute("ALTER TABLE plan_revisions ADD COLUMN assessment_id text")
    op.execute("ALTER TABLE coach_meta ADD COLUMN synced_change_seq integer NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE coach_meta ALTER COLUMN synced_change_seq DROP DEFAULT")
