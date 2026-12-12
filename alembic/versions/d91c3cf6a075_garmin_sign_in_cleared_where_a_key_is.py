"""garmin_credentials: clear the retired sign-in on every row that holds a key (WORKLOG D272)

Data only: no table, column or constraint changes. The unofficial Garmin sign-in is retired; the
athlete's own Personal API key is the one route. On every row that holds a key, the sign-in's Garmin
email, password and token become NULL (``token_updated_at`` too, ``token_version`` back to 0), on the
owner's word for his own (2026-12-12). A row without a key keeps its sign-in columns as they are:
deleting another athlete's stored sign-in waits for its own word, and the columns leave the table with
a later migration (WORKLOG D105: the image deployed with this one no longer maps them,
``traen.db.garmin_models.RETIRED_SIGN_IN_COLUMNS``).

**One row at most.** On 2026-12-12 the owner's row is the only one holding both a key and the sign-in
(the other athlete's sync answers "no Garmin key stored"), and his word covers his row alone. So the
migration refuses, rolling everything back, when more than one row would be cleared: that is a store
this migration was not approved for. ``updated_at`` is left as it was: it dates the athlete's own last
write (the key's save), and no reader dates the sign-in by it.

Tenancy: the table is under FORCED row-level security and CI runs migrations as a NOBYPASSRLS role,
so the migration walks ``athletes``, enters each tenant's scope with ``set_config`` and names the
athlete in its predicate (the shape of ``d65e554ba82c``). One transaction: a failure leaves every row
as it was. The count of rows cleared goes to stderr and the migration logger; no value is printed.

**The deploy's window.** The deploy migrates before it rolls the container, so for a minute or so the
old image still serves. It reads the sign-in only for an athlete with no key (its pulls go through a
stored key), so nothing it serves for such a row changes; the retired token freshener's write-back of a
token it fetched before the clear is the one write that could land a token again, and only in that
minute.

**Downgrade** is a no-op: what was cleared is gone.

Revision ID: d91c3cf6a075
Revises: f3c8a5d17e42
Create Date: 2026-12-12
"""

from __future__ import annotations

import logging
import sys

import sqlalchemy as sa

from alembic import op

revision: str = "d91c3cf6a075"
down_revision: str | None = "f3c8a5d17e42"
branch_labels = None
depends_on = None

_log = logging.getLogger("alembic.runtime.migration")

_CLEAR = sa.text(
    "UPDATE garmin_credentials SET email_enc = NULL, password_enc = NULL, token_enc = NULL,"
    " token_updated_at = NULL, token_version = 0"
    " WHERE athlete_id = :aid AND api_key_enc IS NOT NULL"
    " AND (email_enc IS NOT NULL OR password_enc IS NOT NULL OR token_enc IS NOT NULL)"
)


def _say(message: str) -> None:
    _log.info(message)
    sys.stderr.write(f"[d91c3cf6a075] {message}\n")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind = op.get_bind()
    athlete_ids = [row[0] for row in bind.execute(sa.text("SELECT id FROM athletes ORDER BY id"))]
    cleared = 0
    for athlete_id in athlete_ids:
        bind.execute(sa.text("SELECT set_config('app.athlete_id', :aid, true)"), {"aid": str(athlete_id)})
        cleared += bind.execute(_CLEAR, {"aid": athlete_id}).rowcount
    if cleared > 1:
        raise RuntimeError(
            f"d91c3cf6a075: {cleared} rows hold a key and the sign-in; the owner's word covers one (module docstring)"
        )
    # Leave the transaction-local setting unset, not on the last athlete: a later migration in the same
    # run must not inherit a tenant's scope.
    bind.execute(sa.text("SELECT set_config('app.athlete_id', '', true)"))
    _say(f"over {len(athlete_ids)} athlete(s): the retired Garmin sign-in cleared on {cleared} row(s) holding a key")


def downgrade() -> None:
    """Deliberately a no-op (the module docstring)."""
