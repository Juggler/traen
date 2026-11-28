"""nullable JSON columns: the JSON scalar ``null`` becomes SQL NULL

Revision ID: d65e554ba82c
Revises: e1f8c4b26a95
Create Date: 2026-09-02

A DATA migration; the schema does not change. SQLAlchemy's ``JSON``/``JSONB``
types persist an explicitly assigned Python ``None`` as the JSON scalar ``null``
(``none_as_null=False``, the default), and every writer in traen assigns its
columns explicitly — ``SyncService._transform_raw`` builds the whole
``ActivityResult`` row — so the nullable JSON columns filled with non-NULL
``null`` values: on one athlete ``conditions`` 2 129, ``strength_sets`` 2 151,
``garmin_hr_zones`` 1 708, ``interval_analysis`` 1 602, ``power_zone_distribution``
1 599, ``anomalies`` 1 326, ``weather`` 1 260 (agent-data-pipeline audit §2.11,
2026-09-02). ``col IS NULL`` and ``count(col)`` lied, and the three
``strength_sets IS NOT NULL`` filters (rehab series, strength progression,
evidence plan) matched every strength row and were correct only by a Python guard.

The models now declare ``none_as_null=True`` on every nullable JSON column
(``traen/db/base.py::NullableJSON`` / ``NullableJSONB``), so new writes land as
SQL NULL. This migration brings the LIVE rows onto the same convention — for each
of the 34 nullable JSON columns, per athlete::

    UPDATE <table> SET <col> = NULL
     WHERE athlete_id = :aid AND <col> IS NOT NULL AND json_typeof(<col>) = 'null'

(``jsonb_typeof`` for the JSONB columns). A real value — ``{}`` and ``[]``
included — has another type and is untouched. Idempotent: a second run finds
nothing. After it, ``IS NULL`` on these columns is trustworthy.

One column is guarded. ``standing_commitments.match_rule`` sits under
``ck_commitment_match_rule_matches_basis`` — ``(load_basis = 'device') =
(match_rule IS NOT NULL)`` — so a ``device`` row whose rule is JSON ``null``
(nothing the app can write: the Pydantic model refuses ``device`` without a rule)
would violate the constraint once nulled. Such a row is left as it is and
COUNTED, never guessed at. ``none`` rows are converted — and none can exist yet:
the same constraint refused ``none`` + JSON ``null`` on INSERT, which is why no
``none``-basis commitment could be saved before the model change.

Tenancy: every table here is under FORCED row-level security, and CI runs
migrations as a NOBYPASSRLS role — a bare UPDATE would silently match nothing.
The migration walks ``athletes``, enters each tenant's scope with
``set_config('app.athlete_id', …)`` (the shape f6a2b4c8d901 / c9e4f1a7b230 /
a9c2e4f7b1d3 use) AND names the athlete in every predicate, so under the
production owner role (BYPASSRLS) each pass still touches one tenant's rows.

Runs inside Alembic's single transaction, so a failure leaves every row as it
was. Counts go to stderr (stdout is reserved for ``--json``) and to the
``alembic.runtime.migration`` logger.
"""

from __future__ import annotations

import logging
import sys
from collections import Counter

import sqlalchemy as sa

from alembic import op

revision = "d65e554ba82c"
down_revision = "e1f8c4b26a95"
branch_labels = None
depends_on = None

_log = logging.getLogger("alembic.runtime.migration")

_JSON = "json_typeof"
_JSONB = "jsonb_typeof"

#: Every nullable JSON/JSONB column in the models at this revision, as
#: ``(table, column, typeof function, extra predicate)``. Frozen here on purpose:
#: a column added later is born ``none_as_null`` and never holds a JSON ``null``.
_COLUMNS: tuple[tuple[str, str, str, str], ...] = (
    ("activity_results", "zone_distribution", _JSON, ""),
    ("activity_results", "power_zone_distribution", _JSON, ""),
    ("activity_results", "strength_sets", _JSON, ""),
    ("activity_results", "conditions", _JSON, ""),
    ("activity_results", "anomalies", _JSON, ""),
    ("activity_results", "session_intent", _JSON, ""),
    ("activity_results", "intensity_histogram", _JSON, ""),
    ("activity_results", "interval_analysis", _JSON, ""),
    ("activity_results", "interval_adherence", _JSON, ""),
    ("activity_results", "garmin_hr_zones", _JSON, ""),
    ("activity_results", "garmin_power_zones", _JSON, ""),
    ("activity_results", "split_summaries", _JSON, ""),
    ("activity_results", "weather", _JSON, ""),
    ("activity_splits", "zone_hr", _JSON, ""),
    ("activity_splits", "zone_power", _JSON, ""),
    ("capability_observations", "evidence_ref", _JSON, ""),
    ("capability_observations", "conditions", _JSON, ""),
    ("chat_messages", "tool_steps", _JSONB, ""),
    ("chat_turn_traces", "usage", _JSONB, ""),
    ("chat_turn_traces", "tool_timeline", _JSONB, ""),
    ("decisions", "answer", _JSON, ""),
    ("llm_cost_events", "detail", _JSONB, ""),
    ("plan_macro", "goal_races", _JSON, ""),
    ("plan_macro", "blocks", _JSON, ""),
    ("plan_macro", "weekly_availability", _JSON, ""),
    ("plan_macro", "availability_windows", _JSON, ""),
    ("plan_macro", "athlete_profile", _JSON, ""),
    ("plan_revisions", "content", _JSON, ""),
    ("raw_activities", "detail_data", _JSON, ""),
    ("raw_activities", "weather_data", _JSON, ""),
    ("routine_runs", "tool_timeline", _JSONB, ""),
    # Guarded by ck_commitment_match_rule_matches_basis (see the docstring).
    ("standing_commitments", "match_rule", _JSON, " AND load_basis = 'none'"),
    ("threshold_anchor_candidates", "evidence_ref", _JSON, ""),
    ("wiki_revisions", "frontmatter", _JSON, ""),
)

_LEFT_BEHIND = sa.text(
    "SELECT count(*) FROM standing_commitments"
    " WHERE athlete_id = :aid AND match_rule IS NOT NULL"
    " AND json_typeof(match_rule) = 'null'"
)


def _say(message: str) -> None:
    _log.info(message)
    sys.stderr.write(f"[d65e554ba82c] {message}\n")


def upgrade() -> None:
    bind = op.get_bind()
    athlete_ids = [row[0] for row in bind.execute(sa.text("SELECT id FROM athletes ORDER BY id"))]
    converted: Counter[str] = Counter()
    left_behind = 0

    for athlete_id in athlete_ids:
        # The GUC is text; the uuid predicates are bound as uuid.UUID (what the
        # athletes read returns) so the driver sends the uuid OID.
        bind.execute(
            sa.text("SELECT set_config('app.athlete_id', :aid, true)"), {"aid": str(athlete_id)}
        )
        for table, column, typeof, guard in _COLUMNS:
            result = bind.execute(
                sa.text(
                    f"UPDATE {table} SET {column} = NULL"
                    f" WHERE athlete_id = :aid AND {column} IS NOT NULL"
                    f" AND {typeof}({column}) = 'null'{guard}"
                ),
                {"aid": athlete_id},
            )
            converted[f"{table}.{column}"] += result.rowcount
        left_behind += bind.execute(_LEFT_BEHIND, {"aid": athlete_id}).scalar_one()
    # Leave the transaction-local GUC unset rather than on the last athlete: a
    # later migration in the same upgrade run must not inherit a tenant scope.
    bind.execute(sa.text("SELECT set_config('app.athlete_id', '', true)"))

    changed = {name: count for name, count in converted.items() if count}
    _say(
        f"done over {len(athlete_ids)} athlete(s): "
        + (
            ", ".join(f"{name} {count}" for name, count in sorted(changed.items()))
            or "no JSON null found"
        )
    )
    if left_behind:
        _say(
            f"LEFT AS IS: {left_behind} standing_commitments row(s) with load_basis"
            " = 'device' and a JSON null match_rule — nulling them would violate"
            " ck_commitment_match_rule_matches_basis; a device commitment needs a"
            " real rule, so these need a human."
        )


def downgrade() -> None:
    """Deliberately a no-op.

    The JSON ``null`` values carried no information — every reader saw ``None``
    either way — so there is nothing to restore, and rewriting SQL NULLs back
    into JSON ``null`` would re-fabricate the ambiguity this revision removes.
    The model change (``none_as_null=True``) is independent of the stored form:
    older code reads SQL NULL as ``None`` exactly as it read JSON ``null``.
    """
