"""Nullable JSON columns persist a Python ``None`` as SQL NULL (audit §2.11).

SQLAlchemy's default ``JSON`` stores an explicitly assigned ``None`` as the JSON
scalar ``null`` — a value, not a NULL — and ``SyncService._transform_raw`` assigns
every ``ActivityResult`` column explicitly. Production held thousands of such rows
(``conditions`` 2 129, ``strength_sets`` 2 151 on one athlete): ``IS NULL`` and
``count(col)`` lied, and the three ``strength_sets IS NOT NULL`` filters matched
every strength row, correct only by their ``or []`` guard. The models now carry
``none_as_null=True`` (``traen.db.base.NullableJSON`` / ``NullableJSONB``); these
tests pin the metadata invariant, the persistence on both JSON and JSONB, the
SQL-level filter at its call sites, and the one CHECK constraint that read a
JSON ``null`` as "present". Live rows were converted by migration d65e554ba82c.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import JSON, event, func, select
from sqlalchemy.dialects.postgresql import JSONB

from tests.traen.activity_fixtures import add_activity
from tests.traen.engines import create_db_engine
from traen.analytics.strength_progression import build_strength_progressions
from traen.coach import commitments as commitment_store
from traen.db.base import Base
from traen.db.commitment_models import StandingCommitmentRow
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.cost_models import LLMCostEvent
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session, register_models, session_scope
from traen.enums import SportType
from traen.plan.commitments import StandingCommitment

DAY = dt.date(2026, 6, 10)
IDENTITY = "program:calf-raise"


def _set(*, load: float, reps: int = 5, set_index: int = 1) -> dict:
    """One valid ``StrengthSetActual`` on the stable program identity."""
    return {
        "block_index": 0,
        "item_index": 0,
        "set_index": set_index,
        "title": "Single-leg calf raise",
        "program_exercise_id": "calf-raise",
        "prescription_id": None,
        "mode": "reps",
        "actual_reps": reps,
        "actual_load": load,
        "load_unit": "kg",
        "load_semantics": "external",
        "side": "bilateral",
        "status": "done",
    }


def _strength(session, *, key: str, sets, day: dt.date = DAY, hour: int = 17) -> ActivityResult:
    """A strength result assigned the way ``_transform_raw`` assigns: every column
    explicitly, ``None`` included. 17:00 UTC sits inside the same athlete-local day
    in every real zone."""
    return add_activity(session, dt.datetime.combine(day, dt.time(hour), tzinfo=dt.timezone.utc),
                        sport=SportType.STRENGTH, minutes=40, key=key, strength_sets=sets, conditions=None,
                        anomalies=None)


# ── the invariant, at the metadata ──────────────────────────────────────────


def test_every_nullable_json_column_persists_none_as_sql_null():
    """A nullable JSON/JSONB column declared with the bare type would store the
    next assigned ``None`` as a JSON ``null`` again. NOT NULL columns keep the
    bare type on purpose (see ``traen.db.base``)."""
    register_models()
    seen: set[str] = set()
    offenders: list[str] = []
    for table in Base.metadata.sorted_tables:
        for column in table.c:
            if not isinstance(column.type, (JSON, JSONB)) or not column.nullable:
                continue
            seen.add(f"{table.name}.{column.name}")
            if not column.type.none_as_null:
                offenders.append(f"{table.name}.{column.name}")
    # Not a tautology: the sweep must find the columns the audit counted, on both types.
    assert {
        "activity_results.conditions",
        "activity_results.strength_sets",
        "llm_cost_events.detail",
    } <= seen
    assert not offenders, (
        "nullable JSON columns declared with the bare type — an assigned None is stored "
        f"as JSON null there; use traen.db.base.NullableJSON / NullableJSONB: {offenders}"
    )


# ── persistence ─────────────────────────────────────────────────────────────


def test_an_assigned_none_is_sql_null_on_json_and_jsonb_columns():
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        activity_id = _strength(s, key="absent", sets=None).id
        s.add(
            LLMCostEvent(
                id="cost-1", occurred_at="2026-06-10T00:00:00+00:00", consumer="chat",
                model="m", detail=None,
            )
        )
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        # The JSON column: IS NULL finds the row, the typeof is NULL, count() skips it.
        found = s.execute(
            select(ActivityResult.id).where(
                ActivityResult.conditions.is_(None), ActivityResult.strength_sets.is_(None)
            )
        ).scalars().all()
        assert found == [activity_id]
        assert (
            s.execute(
                select(func.json_typeof(ActivityResult.conditions)).where(
                    ActivityResult.id == activity_id
                )
            ).scalar_one()
            is None
        )
        assert s.execute(select(func.count(ActivityResult.conditions))).scalar_one() == 0
        # The JSONB column, the same way.
        assert s.execute(select(LLMCostEvent.id).where(LLMCostEvent.detail.is_(None))).scalars().all() == ["cost-1"]
        assert (
            s.execute(
                select(func.jsonb_typeof(LLMCostEvent.detail)).where(LLMCostEvent.id == "cost-1")
            ).scalar_one()
            is None
        )


def test_strength_sets_is_not_none_excludes_a_none_row_in_sql():
    """With the bare type this counted 3: a JSON ``null`` IS NOT NULL. An empty
    list stays a value — ``[]`` is an answer ("no sets"), not an absence."""
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        _strength(s, key="absent", sets=None)
        _strength(s, key="empty", sets=[], hour=18)
        _strength(s, key="sets", sets=[_set(load=80.0)], hour=19)
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        present = s.execute(
            select(func.count())
            .select_from(ActivityResult)
            .where(ActivityResult.strength_sets.is_not(None))
        ).scalar_one()
        assert present == 2
        kinds = dict(
            s.execute(
                select(RawActivity.provider_activity_id, func.json_typeof(ActivityResult.strength_sets))
                .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            ).all()
        )
        assert kinds == {"absent": None, "empty": "array", "sets": "array"}


# ── the call sites the audit found inert ────────────────────────────────────


def test_the_strength_reader_filters_in_sql_and_still_tolerates_null_rows():
    """The reader emits ``strength_sets IS NOT NULL`` (captured off the cursor)
    and, now that the predicate bites, reads only the rows that carry sets; the
    ``or []`` guard stays for the empty-list rows the predicate rightly keeps. (The
    audit found three; the evidence plan's went with it in the 2026-10 cleanup, and
    the rehab series' with ``checkin_load_history`` in WP30.)"""
    engine = create_db_engine()
    statements: list[str] = []

    @event.listens_for(engine, "before_cursor_execute")
    def _capture(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        statements.append(statement)

    try:
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            _strength(s, key="absent", sets=None)
            _strength(s, key="empty", sets=[], hour=18)
            _strength(s, key="first", sets=[_set(load=80.0)], hour=19)
            _strength(s, key="second", sets=[_set(load=85.0)], day=DAY + dt.timedelta(days=7))
        as_of = DAY + dt.timedelta(days=10)
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            statements.clear()
            progressions = build_strength_progressions(s, as_of=as_of)
        assert [point.top_load for point in progressions[IDENTITY].points] == [80, 85]
        assert sum("strength_sets IS NOT NULL" in stmt for stmt in statements) == 1, statements
    finally:
        event.remove(engine, "before_cursor_execute", _capture)
        engine.dispose()


# ── the CHECK constraint that read a JSON null as "present" ─────────────────


def test_a_none_basis_commitment_persists_now_that_its_absent_rule_is_sql_null():
    """``ck_commitment_match_rule_matches_basis`` is ``(load_basis = 'device') =
    (match_rule IS NOT NULL)``. With the bare type the absent rule was a JSON
    ``null`` — NOT NULL to Postgres — so every ``load_basis='none'`` declaration
    failed the CHECK at flush and no such commitment could ever be saved."""
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        saved = commitment_store.put_commitment(
            s,
            StandingCommitment.model_validate(
                {
                    "label": "Club walk",
                    "sport": "run",
                    "active_from": dt.date(2026, 1, 1),
                    "recurrence": {"days": ["sat"], "times_per_day": 1},
                    "expected": {"duration_minutes": 45.0},
                    "load_basis": "none",
                    "consumes_availability": True,
                    "match_rule": None,
                }
            ),
            today=dt.date(2026, 8, 9),
        )
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        row = s.execute(
            select(StandingCommitmentRow).where(StandingCommitmentRow.match_rule.is_(None))
        ).scalar_one()
        assert row.id == saved.id and row.load_basis == "none" and row.match_rule is None
        assert (
            s.execute(
                select(func.json_typeof(StandingCommitmentRow.match_rule)).where(
                    StandingCommitmentRow.id == saved.id
                )
            ).scalar_one()
            is None
        )
