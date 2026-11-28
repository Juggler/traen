"""Merge the two heads main grew when a long-lived branch landed on a moved chain

`main` has carried TWO Alembic heads since 2026-08-12 15:29, and every test in
every branch cut from it has errored at schema setup ever since:

    alembic.util.exc.CommandError: Multiple head revisions are present for
    given argument 'head'

The two heads:

- ``a1d7f3c92b40`` (garmin_token_version) — branched when ``d4c8f1b6e307`` was
  head and merged as PR #79 long after the chain had moved on;
- ``b41f7c0d29ae`` (llm_cost_provider_columns) — on the chain that did move,
  via ``e072d1de0884``.

Neither is wrong and neither is a duplicate: they touch different tables
(``garmin_tokens`` vs ``llm_cost_events``) and commute. The break is purely
topological — the branch's CI was green because its own tree had one head, and
the second head only exists once both are on `main`. That is the failure mode a
long-lived branch produces, and it is invisible until merge.

This is an empty merge node, which is the fix that touches neither existing
migration: CLAUDE.md forbids editing a migration that is already on `main`, and
repointing ``a1d7f3c92b40``'s ``down_revision`` would be exactly that. It is
also correct regardless of where any database currently sits — production never
ran ``a1d7f3c92b40`` (the red checks gated the deploy, so it is still on the
pre-#79 image), and a database that HAD run either head reaches this node with
no work to do.

There is nothing to upgrade and nothing to undo; ``downgrade`` cannot re-split
a merge, so it is a no-op rather than a lie.

Revision ID: f5a2c8e14b73
Revises: a1d7f3c92b40, b41f7c0d29ae
"""

revision = "f5a2c8e14b73"
down_revision = ("a1d7f3c92b40", "b41f7c0d29ae")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """No schema change — this revision exists only to rejoin the two heads."""


def downgrade() -> None:
    """A merge node has nothing to reverse; the two parents remain as they were."""
