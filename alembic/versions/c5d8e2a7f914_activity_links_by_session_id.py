"""activity links name the planned session by its id, not by its place in its week

Until this revision a planned-to-done link was the session's PLACE in its week,
``iso_week:position:day:sport:slug`` (``position`` its index in the week's ordinal order, ``slug``
its title lowercased with every run of other characters than ``a-z0-9`` turned into one ``-``).
Removing, moving or reordering any earlier session of the week moved the position, so the plan
write refused every such edit beside a done session, and a link written before an edit could
dangle. From this revision a link is the session's own id (``plan_sessions.id``, ``s_…``), which
never changes while the session exists (``traen.plan.match_source``).

This revision rewrites the three places a link is stored, per athlete, in its own tenant scope:

* ``activity_results.planned_session_id`` — the link every reader uses;
* ``raw_activities.completion_claim`` — the dashboard tick's claim (``uq_raw_activity_completion_claim``);
* ``raw_activities.raw_data -> 'planned_session_id'`` on manual rows — the tick's payload, from which
  a retransform derives the link again. The payload is ``json``, so it is read and written as text
  (``json.dumps`` with the app's settings): only that one value changes.

A positional link is rewritten to the id of the session it resolves to NOW, by the rule the readers
used until this revision, so every link names exactly the session it named before. **A positional
link that resolves to no session is left exactly as it is**: it named nothing before and names
nothing after (a link is never deleted). A link that is already an ``s_`` id is not touched.
``withdrawn_activities.raw_data`` (an un-ticked payload kept for its sets) is not rewritten: it is
a record of the payload as it stood, and nothing reads a link from it.

:func:`census` counts what this revision would do, read-only and for every athlete, so it can be
run against production before the deploy (the dry run). The deploy log gets the same counts. The dry
run of 2026-11-27, over three athletes and 323 sessions: 238 activity links, 100 completion claims
and 101 manual payload links to rewrite, none naming no session, no week with a shared ordinal, no
claim that would collide.

The old image runs for about a minute on the rewritten data while the deploy rolls (``operations.md``);
it reads an id link as it reads a positional one, but a link it writes in that minute is positional
and would name nothing here. The deploy is timed away from the sync's runs and read back: a
positional link found after it is rewritten by a revision stacked on this one.

Tenancy: these tables are under FORCED row-level security, so the walk enters each athlete's scope
with ``set_config`` and names the athlete in every predicate (the ``e2b6d4f80c17`` shape).

Revision ID: c5d8e2a7f914
Revises: e3c8a1f0b7d2
Create Date: 2026-11-27
"""

from __future__ import annotations

import json
import logging
import re
import sys
from functools import partial

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from alembic import op

revision: str = "c5d8e2a7f914"
down_revision: str | None = "e3c8a1f0b7d2"
branch_labels: str | None = None
depends_on: str | None = None

_log = logging.getLogger("alembic.runtime.migration")
_SLUG = re.compile(r"[^a-z0-9]+")
#: The app's JSON writer (``traen.db.session._JSON``), frozen here.
_JSON = partial(json.dumps, allow_nan=False)

#: The three stores of a link, as ``(name, query of the distinct links stored)``.
_STORED_LINKS = {
    "activity links": "SELECT DISTINCT planned_session_id FROM activity_results"
                      " WHERE athlete_id = :aid AND planned_session_id IS NOT NULL",
    "completion claims": "SELECT DISTINCT completion_claim FROM raw_activities"
                         " WHERE athlete_id = :aid AND completion_claim IS NOT NULL",
    "manual payload links": "SELECT DISTINCT raw_data ->> 'planned_session_id' FROM raw_activities"
                            " WHERE athlete_id = :aid AND provider = 'manual'"
                            " AND raw_data ->> 'planned_session_id' IS NOT NULL",
}


def _say(message: str) -> None:
    _log.info(message)
    sys.stderr.write(f"[{revision}] {message}\n")


def _scope(conn: Connection, athlete_id: object) -> None:
    conn.execute(sa.text("SELECT set_config('app.athlete_id', :aid, true)"), {"aid": str(athlete_id)})


def positional_links(conn: Connection, athlete_id: object) -> tuple[dict[str, str], set[str], int]:
    """The athlete's ``{positional link -> session id}``, by the readers' rule until this revision
    (``plan_sessions_for_links``: every row counts toward the positions, in ``ordinal`` order; a
    row missing a day, sport or title cannot be named), every session id, and how many weeks hold
    two sessions on one ordinal. Their order, and so their positions, was never defined (the
    readers took them as the database returned them), so the id breaks the tie here: production's
    dry run (2026-11-27) found no such week."""
    rows = conn.execute(
        sa.text("SELECT iso_week, ordinal, id, day, sport, title FROM plan_sessions"
                " WHERE athlete_id = :aid ORDER BY iso_week, ordinal, id"),
        {"aid": athlete_id},
    ).all()
    mapping: dict[str, str] = {}
    positions: dict[str, int] = {}
    ordinals: dict[str, set[int]] = {}
    ties: set[str] = set()
    for iso_week, ordinal, session_id, day, sport, title in rows:
        position = positions.get(iso_week, 0)
        positions[iso_week] = position + 1
        if ordinal in ordinals.setdefault(iso_week, set()):
            ties.add(iso_week)
        ordinals[iso_week].add(ordinal)
        if day is not None and sport is not None and title is not None:
            slug = _SLUG.sub("-", title.lower()).strip("-")
            mapping[f"{iso_week}:{position}:{day}:{sport}:{slug}"] = session_id
    return mapping, {row[2] for row in rows}, len(ties)


def _athletes(conn: Connection) -> list[object]:
    return [row[0] for row in conn.execute(sa.text("SELECT id FROM athletes ORDER BY id"))]


def _athlete_census(conn: Connection, athlete_id: object) -> dict[str, int]:
    """One athlete's counts (the athlete's scope already entered): per store, the distinct links
    already a session id, the positional ones rewritten, and the ones left (naming nothing)."""
    mapping, ids, ties = positional_links(conn, athlete_id)
    out = {"sessions": len(ids), "weeks with a shared ordinal": ties}
    for store, query in _STORED_LINKS.items():
        links = {row[0] for row in conn.execute(sa.text(query), {"aid": athlete_id})}
        out[f"{store}: session ids"] = len(links & ids)
        out[f"{store}: rewritten"] = len({link for link in links - ids if link in mapping})
        out[f"{store}: left, naming nothing"] = len({link for link in links - ids if link not in mapping})
    # Two live claims that would name one session after the rewrite break the claim index: counted,
    # and the rewrite refuses. One session has one positional link at a time, but a claim an earlier
    # edit orphaned can name, by now, a session that holds its own live claim: production's dry run
    # (2026-11-27) found none.
    claims = conn.execute(
        sa.text("SELECT completion_claim FROM raw_activities WHERE athlete_id = :aid"
                " AND completion_claim IS NOT NULL AND superseded_by IS NULL"),
        {"aid": athlete_id},
    ).scalars().all()
    rewritten = [mapping.get(claim, claim) for claim in claims]
    out["live claims that would collide"] = len(rewritten) - len(set(rewritten))
    return out


def census(conn: Connection) -> dict[str, dict[str, int]]:
    """What :func:`upgrade` would rewrite, per athlete (by its id), changing nothing: counts
    only, so it may run on production's read-only role."""
    out: dict[str, dict[str, int]] = {}
    for athlete_id in _athletes(conn):
        _scope(conn, athlete_id)
        out[str(athlete_id)] = _athlete_census(conn, athlete_id)
    conn.execute(sa.text("SELECT set_config('app.athlete_id', '', true)"))
    return out


#: One statement per column: every stored link found in the mapping, set to its session id.
_REWRITE_COLUMN = (
    "UPDATE {table} AS t SET {column} = m.new"
    " FROM unnest(CAST(:olds AS text[]), CAST(:news AS text[])) AS m(old, new)"
    " WHERE t.athlete_id = :aid AND t.{column} = m.old"
)


def _rewrite(conn: Connection, athlete_id: object, mapping: dict[str, str]) -> dict[str, int]:
    """Rewrite one athlete's positional links that resolve (scope entered); rows changed per store."""
    olds = sorted(mapping)
    pairs = {"aid": athlete_id, "olds": olds, "news": [mapping[old] for old in olds]}
    counts = {
        "activity links": conn.execute(
            sa.text(_REWRITE_COLUMN.format(table="activity_results", column="planned_session_id")), pairs
        ).rowcount,
        "completion claims": conn.execute(
            sa.text(_REWRITE_COLUMN.format(table="raw_activities", column="completion_claim")), pairs
        ).rowcount,
        "manual payload links": 0,
    }
    payloads = conn.execute(sa.text(
        "SELECT id, raw_data::text FROM raw_activities WHERE athlete_id = :aid AND provider = 'manual'"
        " AND raw_data ->> 'planned_session_id' IS NOT NULL"
    ), {"aid": athlete_id}).all()
    for raw_id, text in payloads:
        payload = json.loads(text)
        new = mapping.get(payload.get("planned_session_id"))
        if new is None:
            continue
        payload["planned_session_id"] = new
        conn.execute(
            sa.text("UPDATE raw_activities SET raw_data = CAST(:payload AS json) WHERE athlete_id = :aid AND id = :id"),
            {"aid": athlete_id, "id": raw_id, "payload": _JSON(payload)},
        )
        counts["manual payload links"] += 1
    return counts


def upgrade() -> None:
    bind = op.get_bind()
    totals = {store: 0 for store in _STORED_LINKS}
    athletes = _athletes(bind)
    for athlete_id in athletes:
        _scope(bind, athlete_id)
        report = _athlete_census(bind, athlete_id)
        if report["live claims that would collide"]:
            raise RuntimeError(
                f"athlete {str(athlete_id)[:8]}: {report['live claims that would collide']} live completion claims"
                " would name one session after the rewrite; nothing was rewritten"
            )
        mapping, _ids, _ties = positional_links(bind, athlete_id)
        for store, count in _rewrite(bind, athlete_id, mapping).items():
            totals[store] += count
        _say(f"athlete {str(athlete_id)[:8]}: " + ", ".join(f"{k} {v}" for k, v in report.items()))
    # Leave the transaction-local GUC unset rather than on the last athlete: a later migration in
    # the same upgrade run must not inherit a tenant scope.
    bind.execute(sa.text("SELECT set_config('app.athlete_id', '', true)"))
    _say(f"done over {len(athletes)} athlete(s), rows rewritten: " + ", ".join(f"{k} {v}" for k, v in totals.items()))


def downgrade() -> None:
    """Not reversed: the positions a link would be rebuilt from move with every plan edit after this
    revision, so a downgrade could not name the sessions the links name now."""
