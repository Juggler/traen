"""illness_episodes.symptoms may not be blank (gap 11 review response)

STACKED, never an edit to ``a71c3e5d9b04``. That migration is on ``main`` and the
Fly release command has already run it against production — an in-place edit
would pass the drift guard and CI and never execute there, which is the failure
that took the dashboard down on 2026-07-10.

Narrowing is safe because the live table was verified EMPTY first
(``illness_episodes``: 0 rows, 2026-08-06, alembic head ``a71c3e5d9b04``) — gap
10's rule, and gap 21's: narrowing what is legal must be checked against the
existing population, not only against the new rule.

Why it is needed: ``min_length=1`` accepted ``"   "``, the writer then stripped
it and persisted ``""``, and the Profile renders ``symptoms`` as the episode's
title — so a blank entry appeared with nothing to identify it. The boundary now
strips before it length-checks; this is the same rule one layer down, so no other
writer can reintroduce it.

Revision ID: d92f4a71c6e8
Revises: a71c3e5d9b04
Create Date: 2026-08-06

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'd92f4a71c6e8'
down_revision: Union[str, Sequence[str], None] = 'a71c3e5d9b04'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_check_constraint(
        'ck_illness_symptoms_nonblank',
        'illness_episodes',
        'length(btrim(symptoms)) > 0',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('ck_illness_symptoms_nonblank', 'illness_episodes', type_='check')
