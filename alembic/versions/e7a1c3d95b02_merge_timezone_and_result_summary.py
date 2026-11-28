"""merge the two heads: athletes.timezone and routine_runs.result_summary

Revision ID: e7a1c3d95b02
Revises: b8e2d4f6a1c3, b8e41f6c92da
Create Date: 2026-09-05

Two revisions were cut from the same parent (``c3f9a1d7e2b4``) on different
branches: ``b8e2d4f6a1c3`` (``athletes.timezone``, audit §2.14) and
``b8e41f6c92da`` (``routine_runs.result_summary``, #192). They touch different
tables and commute, so neither is wrong and neither branch's own CI could see a
problem — a single tree has a single head. The second head exists only in the
MERGED tree, which is exactly what ``check_alembic_single_head`` guards and what
PR CI checks out (``refs/pull/N/merge``).

Empty on purpose: a merge revision joins the graph, it does not migrate. The fix
is never to repoint either parent's ``down_revision`` — CLAUDE.md forbids editing
a migration already on ``main``, and production's ``alembic_version`` would skip
the edit anyway.
"""

from __future__ import annotations

revision: str = "e7a1c3d95b02"
down_revision: tuple[str, str] = ("b8e2d4f6a1c3", "b8e41f6c92da")
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Nothing to do — both parents' changes are already applied."""


def downgrade() -> None:
    """Nothing to undo — the split is re-created by downgrading past this node."""
