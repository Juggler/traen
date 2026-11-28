"""email_log day_slot + delivery_state (the atomic daily message quota)

Revision ID: c1f70b3d8a52
Revises: e7a1c3d95b02
Create Date: 2026-09-06 10:00:00.000000

Issue #207. ``send_athlete_message`` counted today's rows, called the email
transport, then inserted the audit/card row — so four simultaneous callers all
read "0 sent today" and all inserted, past a cap of three. A count taken before
an insert is not a cap; a UNIQUE constraint is.

Two changes to ``email_log``:

* ``day_slot`` + ``uq_email_log_day_slot (athlete_id, sent_on, day_slot)`` — the
  day holds a fixed set of numbered slots and one message claims one of them with
  a single ``INSERT … ON CONFLICT DO NOTHING``. Two racers cannot both take slot 0
  whatever they counted a moment earlier.
* ``delivery_state`` (pending | sent | failed) + ``delivery_error`` — the row is
  now written BEFORE the transport runs (it is the reservation AND the dashboard
  card, which must survive a failed send), so it needs to be able to say whether
  the email behind the card ever went out. The transport's error was previously
  logged and forgotten; it is now on the row.

Backfill, for the rows already in production:

* ``day_slot`` = the row's position within its own (athlete, day), oldest first.
  Historical rows therefore satisfy the new constraint whatever the old code let
  through, and no CHECK pins the cap in schema (bumping it stays a code change).
* ``delivery_state`` = ``sent`` where a real provider is recorded, ``failed``
  where ``provider = 'none'`` — which is exactly what that sentinel meant on the
  old write path (the email did not go out). No historical row is ``pending``:
  every one of them was written after its send attempt had already resolved.

Tenancy: ``email_log`` is under FORCED row-level security, so even the owner role
is subject to the policy and a bare ``UPDATE`` would fail on
``current_setting('app.athlete_id')::uuid`` with the GUC unset. The backfill walks
``athletes``, enters each tenant's scope with ``set_config`` AND names the athlete
in every predicate — the shape ``d65e554ba82c`` / ``f6a2b4c8d901`` use.

Stacked on head (never edit a landed migration in place): production is already
at ``e7a1c3d95b02``, so this DDL runs there exactly once. RLS on ``email_log`` is
otherwise unchanged — the new columns inherit the table's existing tenant policy.
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c1f70b3d8a52'
down_revision: Union[str, Sequence[str], None] = 'e7a1c3d95b02'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Added nullable, backfilled, then made NOT NULL: an existing table cannot
    # take a NOT NULL column without a value for the rows already in it, and the
    # values here are computed per row rather than being one server default.
    op.add_column('email_log', sa.Column('day_slot', sa.Integer(), nullable=True))
    op.add_column('email_log', sa.Column('delivery_state', sa.Text(), nullable=True))
    op.add_column('email_log', sa.Column('delivery_error', sa.Text(), nullable=True))

    bind = op.get_bind()
    athlete_ids = [row[0] for row in bind.execute(sa.text("SELECT id FROM athletes ORDER BY id"))]
    for athlete_id in athlete_ids:
        # The GUC is text; the predicates bind the uuid itself (FORCED RLS means
        # even the owner needs the scope, and naming the athlete keeps each pass
        # to one tenant under a BYPASSRLS role too).
        bind.execute(
            sa.text("SELECT set_config('app.athlete_id', :aid, true)"), {"aid": str(athlete_id)}
        )
        # ROW_NUMBER over the row's own day, oldest first — the slot it would have
        # been reserved into. `created_at, id` makes the order total, so a day
        # whose two rows share a timestamp still gets two distinct slots.
        bind.execute(
            sa.text(
                "UPDATE email_log AS e SET day_slot = ordered.slot FROM ("
                " SELECT id, (ROW_NUMBER() OVER (PARTITION BY sent_on"
                "             ORDER BY created_at, id) - 1) AS slot"
                " FROM email_log WHERE athlete_id = :aid"
                ") AS ordered WHERE e.id = ordered.id AND e.athlete_id = :aid"
            ),
            {"aid": athlete_id},
        )
        # The old write path's `provider = 'none'` meant "no email went out";
        # anything else is a provider that accepted the message.
        bind.execute(
            sa.text(
                "UPDATE email_log SET delivery_state ="
                " CASE WHEN provider = 'none' THEN 'failed' ELSE 'sent' END"
                " WHERE athlete_id = :aid"
            ),
            {"aid": athlete_id},
        )
    # Leave the transaction-local GUC unset rather than on the last athlete: a
    # later migration in the same upgrade run must not inherit a tenant scope.
    bind.execute(sa.text("SELECT set_config('app.athlete_id', '', true)"))

    op.alter_column('email_log', 'day_slot', existing_type=sa.Integer(), nullable=False)
    op.alter_column('email_log', 'delivery_state', existing_type=sa.Text(), nullable=False)

    # THE CAP. Per athlete because athlete_id leads the key, so one athlete's
    # traffic can never consume another's quota.
    op.create_unique_constraint(
        'uq_email_log_day_slot', 'email_log', ['athlete_id', 'sent_on', 'day_slot']
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('uq_email_log_day_slot', 'email_log', type_='unique')
    op.drop_column('email_log', 'delivery_error')
    op.drop_column('email_log', 'delivery_state')
    op.drop_column('email_log', 'day_slot')
