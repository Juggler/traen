"""raw_activities.completion_claim — one live completion per planned session

Revision ID: e2b6d4f80c17
Revises: c1f70b3d8a52
Create Date: 2026-09-06

Issue #262. ``materialize_completion`` (the dashboard completed-click) SELECTed
for an existing completion and, finding none, called ``log_manual_activity`` to
create one — with nothing serializing the two. ``interactions_api`` gives every
request its own transaction, so a double-click or a retry had both callers look,
both see nothing, and both write: two ``RawActivity`` rows and two
``ActivityResult`` rows for one planned session, both counting toward completed
training and load. The unique ``raw_activity_id`` protection never covered it —
each request creates a DIFFERENT raw activity. A check taken before an insert is
not a guard; a UNIQUE index is.

Two changes to ``raw_activities``:

* ``completion_claim`` — the planned session a self-report was written to
  complete, in the synthetic form the click already compares on. Set only by
  ``materialize_completion``; NULL on Garmin rows, on chat logs, and on manual
  rows that name no session.
* ``uq_raw_activity_completion_claim (athlete_id, completion_claim)``, partial on
  ``completion_claim IS NOT NULL AND superseded_by IS NULL`` — THE invariant. The
  click now takes its claim with a single ``INSERT … ON CONFLICT DO NOTHING``, so
  the loser of a race writes nothing and reads the winner's row back instead. A
  future caller that forgets the protocol still cannot create the second
  completion, which is what no lock could have given.

  ``superseded_by IS NULL`` is in the predicate rather than in the supersession
  code: a self-report a device sync replaced emits no ``ActivityResult`` and is
  therefore no longer a completion, so it must stop holding the claim — and
  releasing it in schema means nobody can forget to. Its column keeps the value,
  which stays the record of what that row once claimed.

**Existing duplicates: recorded, never removed.** Within one athlete's live
dashboard completions for one planned session, the OLDEST (``ingested_at``, then
``id``) takes the claim; every other row keeps ``completion_claim`` NULL. Nothing
is deleted, hidden, unlinked or re-pointed — a duplicate is athlete-visible
completed training, and removing one is the athlete's call, made through the
dashboard's own un-toggle, not a migration's. So:

* the index is satisfied on any production data whatever the race left, and this
  DDL cannot fail a deploy over history it did not cause;
* the rows left behind are exactly ``provider = 'manual' AND generated_by =
  'dashboard' AND superseded_by IS NULL AND raw_data ->> 'planned_session_id' IS
  NOT NULL AND completion_claim IS NULL`` — a queryable set, and one this run
  NAMES (athlete, planned session, extra rows) onto stderr and the migration log,
  so the deploy is a durable record of which sessions were doubled at the moment
  it ran. The same query answers differently later, as the athlete resolves them;
* they keep counting toward load exactly as they do today. This revision changes
  no athlete-visible number; it only stops NEW ones appearing.

(The race is independently reproduced against a synthetic database — three of
three attempts, ``tests/traen/test_manual_completion_concurrency.py``. That it
also PRODUCED any particular historical row is not established, and this
migration assumes nothing of the kind: it claims the oldest row of every group
whether the group has one member or four.)

Tenancy: ``raw_activities`` is under FORCED row-level security, so even the owner
role is subject to the policy and a bare ``UPDATE`` would fail on
``current_setting('app.athlete_id')::uuid`` with the GUC unset. The backfill walks
``athletes``, enters each tenant's scope with ``set_config`` AND names the athlete
in every predicate — the ``d65e554ba82c`` / ``c1f70b3d8a52`` shape.

Stacked on head (never edit a landed migration in place): production is already at
``c1f70b3d8a52``, so this runs there exactly once. RLS on ``raw_activities`` is
otherwise unchanged — the new column inherits the table's existing tenant policy.
"""

from __future__ import annotations

import logging
import sys

import sqlalchemy as sa

from alembic import op

revision = "e2b6d4f80c17"
down_revision = "c1f70b3d8a52"
branch_labels = None
depends_on = None

_log = logging.getLogger("alembic.runtime.migration")

#: A row that IS a live dashboard completion — the only rows a claim belongs on.
#: ``raw_data`` is ``json``, and ``->>`` reads a JSON ``null`` back as SQL NULL,
#: so a payload without a session is excluded here rather than claiming "null".
_LIVE_DASHBOARD_COMPLETION = (
    "provider = 'manual' AND generated_by = 'dashboard' AND superseded_by IS NULL"
    " AND raw_data ->> 'planned_session_id' IS NOT NULL"
)

#: One claim per (athlete, planned session): the oldest row takes it, the rest
#: keep NULL and are left exactly as they are (see the module docstring).
_CLAIM_THE_OLDEST = sa.text(
    "UPDATE raw_activities AS r SET completion_claim = ranked.link FROM ("
    "  SELECT id, raw_data ->> 'planned_session_id' AS link,"
    "         ROW_NUMBER() OVER (PARTITION BY raw_data ->> 'planned_session_id'"
    "                            ORDER BY ingested_at, id) AS rn"
    f"    FROM raw_activities WHERE athlete_id = :aid AND {_LIVE_DASHBOARD_COMPLETION}"
    ") AS ranked"
    " WHERE r.id = ranked.id AND r.athlete_id = :aid AND ranked.rn = 1"
)

#: The rows left holding no claim — the duplicates, named. Reported rather than
#: only counted so the deploy log is a durable record of WHICH sessions were
#: doubled at the moment this ran; the same query later answers differently, as
#: the athlete resolves them through the dashboard's un-toggle.
_LEFT_UNCLAIMED = sa.text(
    "SELECT raw_data ->> 'planned_session_id' AS link, count(*) FROM raw_activities"
    f" WHERE athlete_id = :aid AND {_LIVE_DASHBOARD_COMPLETION} AND completion_claim IS NULL"
    " GROUP BY 1 ORDER BY 1"
)


def _say(message: str) -> None:
    _log.info(message)
    sys.stderr.write(f"[{revision}] {message}\n")


def upgrade() -> None:
    op.add_column("raw_activities", sa.Column("completion_claim", sa.String(length=200), nullable=True))

    bind = op.get_bind()
    athlete_ids = [row[0] for row in bind.execute(sa.text("SELECT id FROM athletes ORDER BY id"))]
    claimed = 0
    unclaimed: list[tuple[str, str, int]] = []  # (athlete, planned session, extra rows)
    for athlete_id in athlete_ids:
        # The GUC is text; the predicates bind the uuid itself (FORCED RLS means
        # even the owner needs the scope, and naming the athlete keeps each pass
        # to one tenant under a BYPASSRLS role too).
        bind.execute(
            sa.text("SELECT set_config('app.athlete_id', :aid, true)"), {"aid": str(athlete_id)}
        )
        claimed += bind.execute(_CLAIM_THE_OLDEST, {"aid": athlete_id}).rowcount
        unclaimed += [
            (str(athlete_id), link, count)
            for link, count in bind.execute(_LEFT_UNCLAIMED, {"aid": athlete_id})
        ]
    # Leave the transaction-local GUC unset rather than on the last athlete: a
    # later migration in the same upgrade run must not inherit a tenant scope.
    bind.execute(sa.text("SELECT set_config('app.athlete_id', '', true)"))

    op.create_index(
        "uq_raw_activity_completion_claim",
        "raw_activities",
        ["athlete_id", "completion_claim"],
        unique=True,
        postgresql_where=sa.text("completion_claim IS NOT NULL AND superseded_by IS NULL"),
    )

    _say(f"done over {len(athlete_ids)} athlete(s): {claimed} completion(s) hold their claim")
    if unclaimed:
        extra = sum(count for _aid, _link, count in unclaimed)
        _say(
            f"LEFT AS IS: {extra} dashboard completion(s) across {len(unclaimed)} planned"
            " session(s) share their session with an older completion and hold no claim."
            " Nothing was deleted — a duplicate completion is athlete-visible training, and"
            " which one goes (if any) is the athlete's call, made through the dashboard's own"
            " un-toggle. Find them again with: provider = 'manual' AND generated_by ="
            " 'dashboard' AND superseded_by IS NULL AND raw_data ->> 'planned_session_id' IS"
            " NOT NULL AND completion_claim IS NULL"
        )
        for athlete, link, count in unclaimed:
            _say(f"  athlete {athlete} session {link}: {count} completion(s) beyond the first")


def downgrade() -> None:
    op.drop_index("uq_raw_activity_completion_claim", table_name="raw_activities")
    op.drop_column("raw_activities", "completion_claim")
