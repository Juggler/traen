"""garmin_credentials: the retired sign-in's columns dropped (WORKLOG D272)

The second step of D105 for the unofficial Garmin sign-in: the image deployed with ``d91c3cf6a075`` no
longer maps these columns, so this one drops them while it runs. Gone with them: the Garmin email,
password and token still stored for an athlete with no key (the dormant second athlete's), erased on
the owner's word (2026-12-12). What stays is each row's key, its expiry, when it was saved and
``updated_at``; a row that held only the sign-in is left holding no key, which reads as "not
connected" like no row at all. ``traen.db.garmin_models.RETIRED_SIGN_IN_COLUMNS``, which
``d91c3cf6a075`` names, left the code with them.

**One row at most.** On 2026-12-12, after ``d91c3cf6a075``, one row still holds a sign-in value, the
second athlete's, and the owner's word covers that row. So the migration counts the rows holding one
(walking ``athletes`` under the table's FORCED row-level security, as ``d91c3cf6a075`` does) and
refuses, changing nothing, when there are more.

The first statement bounds the lock the drop takes: after five seconds the upgrade fails instead of
queueing readers behind it, and the deploy can be run again.

**Downgrade** puts the five columns back, empty (``token_version`` 0): what was dropped is gone.

Revision ID: faa863afeb58
Revises: d91c3cf6a075
Create Date: 2026-12-12
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "faa863afeb58"
down_revision: str | None = "d91c3cf6a075"
branch_labels: str | None = None
depends_on: str | None = None

_TABLE = "garmin_credentials"
_TEXT_COLUMNS = ("email_enc", "password_enc", "token_enc", "token_updated_at")


_HOLDS_A_SIGN_IN = sa.text(
    "SELECT count(*) FROM garmin_credentials WHERE athlete_id = :aid"
    " AND (email_enc IS NOT NULL OR password_enc IS NOT NULL OR token_enc IS NOT NULL)"
)


def _rows_holding_a_sign_in() -> int:
    bind = op.get_bind()
    held = 0
    for (athlete_id,) in bind.execute(sa.text("SELECT id FROM athletes ORDER BY id")):
        bind.execute(sa.text("SELECT set_config('app.athlete_id', :aid, true)"), {"aid": str(athlete_id)})
        held += bind.execute(_HOLDS_A_SIGN_IN, {"aid": athlete_id}).scalar_one()
    # Leave the transaction-local setting unset: a later migration in the run must not inherit a scope.
    bind.execute(sa.text("SELECT set_config('app.athlete_id', '', true)"))
    return held


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    held = _rows_holding_a_sign_in()
    if held > 1:
        raise RuntimeError(f"faa863afeb58: {held} rows hold a sign-in; the owner's word covers one (module docstring)")
    op.drop_column(_TABLE, "token_version")
    for name in reversed(_TEXT_COLUMNS):
        op.drop_column(_TABLE, name)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    for name in _TEXT_COLUMNS:
        op.add_column(_TABLE, sa.Column(name, sa.Text(), nullable=True))
    op.add_column(_TABLE, sa.Column("token_version", sa.Integer(), server_default="0", nullable=False))
