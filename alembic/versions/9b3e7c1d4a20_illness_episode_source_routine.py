"""illness episode source: admit `routine` (the illness rung relaying a report)

Revision ID: 9b3e7c1d4a20
Revises: f2a7c9d41e58
Create Date: 2026-09-10 20:00:00.000000

Issue #306. An illness episode is the athlete's own report, and the write is
athlete-owned (#204): an unattended routine is refused because it has nobody to
have told it. The illness rung is the one exception — it exists only because the
athlete's report summoned it, and it relays that report. The row must say so:
`source = 'routine'`, beside `dashboard`, `chat` and `health_screen`.

Stacked on the current head, never an edit of `a71c3e5d9b04` (every migration on
`main` has already run against production). Widens the CHECK constraint in place:
`ck_illness_source` is dropped and re-created with the new list; no row changes.
"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = '9b3e7c1d4a20'
down_revision: Union[str, Sequence[str], None] = 'f2a7c9d41e58'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OLD = "source IN ('dashboard', 'chat', 'health_screen')"
_NEW = "source IN ('dashboard', 'chat', 'health_screen', 'routine')"


def upgrade() -> None:
    """Admit `routine` as an illness-episode source."""
    op.drop_constraint('ck_illness_source', 'illness_episodes', type_='check')
    op.create_check_constraint('ck_illness_source', 'illness_episodes', _NEW)


def downgrade() -> None:
    """Refuse `routine` again — fails if any row already carries it, by design."""
    op.drop_constraint('ck_illness_source', 'illness_episodes', type_='check')
    op.create_check_constraint('ck_illness_source', 'illness_episodes', _OLD)
