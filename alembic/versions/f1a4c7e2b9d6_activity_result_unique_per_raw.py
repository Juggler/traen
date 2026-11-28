"""activity_results: one result per raw activity (#145)

Revision ID: f1a4c7e2b9d6
Revises: c9d3e7f2a1b4
Create Date: 2026-09-19

Issue #145. ``SyncService._transform_raw`` is a replace-and-rebuild: it reads
the raw's prior result, deletes it and its children, and inserts a fresh one.
Nothing serialized two of them — the cron sync, the dashboard sync-now and an
operator ``db retransform`` each run on their own connection — so two transforms
of one raw could both read the same prior result, both delete it, and both
insert, leaving two live ``activity_results`` rows for one raw, both counting
toward load. ``raw_activity_id`` carried a plain index and no unique constraint,
so nothing refused the second row (the 2026-08-12 retransform collapsed three
such pairs by hand; #262's claim index is a different invariant — one RAW per
planned session — and does not cover this).

The transform now takes the raw row ``FOR UPDATE`` before it reads the prior
result (``_lock_raw``), so the second writer waits and replaces the first's
committed result. This revision adds the constraint that holds for a writer
that never took the lock:

* ``uq_activity_result_raw_activity (raw_activity_id)`` — UNIQUE, global (a raw
  id is a uuid; no two athletes share one). It replaces the plain
  ``ix_activity_results_raw_activity_id`` index, which a unique index makes
  redundant.

**Existing duplicates are resolved first, deliberately, one raw at a time.**
For every raw carrying more than one result:

* the NEWEST result is kept — by ``created_at`` then ``id``, the ordering
  ``scoped.activity_result_ids_by_raw_id`` and ``activity_view`` already use to
  pick "the row a transform would have left behind" — and the older ones go,
  children first (``activity_streams``, ``activity_splits``, ``peak_efforts``);
* UNLESS a durable evidence record names an older result's id: a threshold
  candidate's ``evidence_ref`` (the reviewed tier writes ``activity_id`` /
  ``activity_ids`` — ``ActivityResult`` ids) or a capability observation's
  legacy ``peak:<result id>:…`` key / ``evidence_ref.activity_result_id``. A
  REFERENCED older row wins over an unreferenced newer one, so cited evidence
  keeps resolving. (Session assessments, session reports, questions and the
  current capability keys all name ``raw_activities.id``, which no row here
  touches.)
* If TWO results of one raw are both referenced, this migration STOPS with a
  named error rather than guess which citation to void. Alembic runs the
  upgrade in one transaction, so nothing is half-applied: the operator deletes
  the result that no longer belongs (and its child rows) or re-points the
  evidence, then re-runs ``traen coach upgrade``.

Idempotent: a database with one result per raw does nothing but the DDL, and a
re-run after a partial manual repair resolves only what is still duplicated.

**Before deploying** run, per athlete scope (or under a BYPASSRLS role, once):
``SELECT raw_activity_id, count(*) FROM activity_results GROUP BY 1 HAVING
count(*) > 1`` — the number this migration prints as its first line. Zero is the
expected production answer; anything else is listed raw by raw in the deploy log
with what was kept and why.

Tenancy: ``activity_results`` and its children are under FORCED row-level
security, so even the owner role is subject to the policy. The dedupe walks
``athletes``, enters each tenant's scope with ``set_config`` AND names the
athlete in every predicate — the ``e2b6d4f80c17`` / ``a9c2e4f7b1d3`` shape (the
production owner role carries BYPASSRLS, under which an unfiltered read would
see every tenant's rows).

Stacked on head (never an edit of a landed migration): production is at
``d4f8a2c6e1b3``, so this runs there exactly once.
"""

from __future__ import annotations

import logging
import sys

import sqlalchemy as sa

import traen.db.base  # noqa: F401  (the sibling convention: the one traen import the migration gate admits)
from alembic import op

revision = "f1a4c7e2b9d6"
down_revision = "d4f8a2c6e1b3"
branch_labels = None
depends_on = None

_log = logging.getLogger("alembic.runtime.migration")

#: Every result of every raw that carries more than one, oldest first
#: (``created_at`` then ``id`` — the code's own "newest wins" ordering), with
#: whether a durable evidence record names the result's id. Both evidence stores
#: hold the id inside JSON of several shapes (``activity_id``, ``activity_ids``,
#: a per-trial list), so the match is on the ref's text: a uuid is unambiguous.
_DUPLICATE_RESULTS = sa.text(
    """
    SELECT r.raw_activity_id, r.id,
           (EXISTS (SELECT 1 FROM threshold_anchor_candidates c
                     WHERE c.athlete_id = :aid
                       AND c.evidence_ref::text LIKE '%' || r.id::text || '%')
            OR EXISTS (SELECT 1 FROM capability_observations o
                        WHERE o.athlete_id = :aid
                          AND (o.evidence_key LIKE 'peak:' || r.id::text || ':%'
                               OR o.evidence_ref::text LIKE '%' || r.id::text || '%'))
           ) AS referenced
      FROM activity_results r
     WHERE r.athlete_id = :aid
       AND r.raw_activity_id IN (
           SELECT raw_activity_id FROM activity_results
            WHERE athlete_id = :aid
            GROUP BY raw_activity_id HAVING count(*) > 1)
     ORDER BY r.raw_activity_id, r.created_at, r.id
    """
)

#: Children first: the child FKs are non-nullable with no cascade.
_DELETE_CHILDREN = tuple(
    sa.text(f"DELETE FROM {table} WHERE athlete_id = :aid AND activity_result_id = :rid")
    for table in ("activity_streams", "activity_splits", "peak_efforts")
)
_DELETE_RESULT = sa.text("DELETE FROM activity_results WHERE athlete_id = :aid AND id = :rid")


def _say(message: str) -> None:
    _log.info(message)
    sys.stderr.write(f"[{revision}] {message}\n")


def upgrade() -> None:
    bind = op.get_bind()
    athlete_ids = [row[0] for row in bind.execute(sa.text("SELECT id FROM athletes ORDER BY id"))]

    # Group per (athlete, raw) first, so the count reported is the operator's
    # pre-check number and every group is judged whole before anything goes.
    groups: dict[tuple[object, object], list[tuple[object, bool]]] = {}
    for athlete_id in athlete_ids:
        # The GUC is text; the predicates bind the uuid itself (FORCED RLS means
        # even the owner needs the scope, and naming the athlete keeps each pass
        # to one tenant under a BYPASSRLS role too).
        bind.execute(
            sa.text("SELECT set_config('app.athlete_id', :aid, true)"), {"aid": str(athlete_id)}
        )
        for raw_id, result_id, referenced in bind.execute(_DUPLICATE_RESULTS, {"aid": athlete_id}):
            groups.setdefault((athlete_id, raw_id), []).append((result_id, bool(referenced)))
    _say(
        f"{len(groups)} raw activit{'y' if len(groups) == 1 else 'ies'} with more than one result"
        f" across {len(athlete_ids)} athlete(s)"
    )

    removed = 0
    for (athlete_id, raw_id), rows in groups.items():  # rows: oldest -> newest
        cited = [result_id for result_id, referenced in rows if referenced]
        if len(cited) > 1:
            raise RuntimeError(
                f"[{revision}] raw activity {raw_id} (athlete {athlete_id}) carries "
                f"{len(rows)} results and {len(cited)} of them are cited by durable evidence "
                f"({', '.join(str(r) for r in cited)}): a threshold candidate's evidence_ref or a "
                "capability observation names each. Not guessing which citation to void. "
                "Delete the result that no longer belongs (and its activity_streams / "
                "activity_splits / peak_efforts rows) or re-point the evidence, then re-run "
                "`traen coach upgrade` — nothing from this migration has been applied."
            )
        keeper = cited[0] if cited else rows[-1][0]
        bind.execute(
            sa.text("SELECT set_config('app.athlete_id', :aid, true)"), {"aid": str(athlete_id)}
        )
        for result_id, _referenced in rows:
            if result_id == keeper:
                continue
            for statement in _DELETE_CHILDREN:
                bind.execute(statement, {"aid": athlete_id, "rid": result_id})
            removed += bind.execute(_DELETE_RESULT, {"aid": athlete_id, "rid": result_id}).rowcount
        _say(
            f"athlete {athlete_id} raw {raw_id}: kept result {keeper}"
            f" ({'cited by durable evidence' if cited else 'the newest'}), removed {len(rows) - 1}"
        )
    # Leave the transaction-local GUC unset rather than on the last athlete: a
    # later migration in the same upgrade run must not inherit a tenant scope.
    bind.execute(sa.text("SELECT set_config('app.athlete_id', '', true)"))

    op.drop_index("ix_activity_results_raw_activity_id", table_name="activity_results")
    op.create_unique_constraint(
        "uq_activity_result_raw_activity", "activity_results", ["raw_activity_id"]
    )
    _say(f"done: removed {removed} duplicate result(s); uq_activity_result_raw_activity in place")


def downgrade() -> None:
    # The constraint and the index come back as they were; a duplicate the
    # upgrade removed is not restored (it was a transform's leftover, and the
    # kept row is the one every reader already resolved to).
    op.drop_constraint("uq_activity_result_raw_activity", "activity_results", type_="unique")
    op.create_index(
        "ix_activity_results_raw_activity_id", "activity_results", ["raw_activity_id"], unique=False
    )
