"""Coach-store foundation on Postgres: engine, migrate_to_head() bootstrap, ORM models.

The plan tables are the CANONICAL store (never rebuilt); their schema is
created by Alembic, in production and in tests alike.
"""

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from traen.db.coach import migrate_to_head, seed_athlete
from traen.db.coach_models import CoachMeta, PlanSession, PlanWeek
from traen.db.scoped import get_plan_session
from traen.db.session import get_engine, session_scope

EXPECTED_TABLES = {
    "coach_meta",
    "plan_macro",
    "plan_weeks",
    "plan_sessions",
    "plan_revisions",
}


def _fresh_engine():
    engine = get_engine()
    migrate_to_head(engine)
    return engine


def test_migrate_to_head_creates_full_schema(tmp_path):
    engine = _fresh_engine()
    tables = set(inspect(engine).get_table_names())
    assert EXPECTED_TABLES <= tables


def test_migrate_to_head_rerun_is_a_noop(tmp_path):
    engine = _fresh_engine()
    migrate_to_head(engine)
    assert EXPECTED_TABLES <= set(inspect(engine).get_table_names())


def test_coach_meta_seeded_with_a_zero_change_seq(tmp_path):
    engine = _fresh_engine()
    seed_athlete(engine)  # the default athlete + its coach_meta (conftest seeds it too)
    with session_scope(engine) as session:
        meta = session.execute(select(CoachMeta)).scalar_one()
        assert meta.change_seq == 0


def test_models_round_trip_a_session_row(tmp_path):
    engine = _fresh_engine()
    prescription = {
        "description": "easy run",
        "session_structure": [{"type": "segment", "name": "run", "prescription": {"mode": "time"}}],
    }
    with session_scope(engine) as session:
        session.add(PlanWeek(iso_week="2026-W28", notes="camp week 2", revision=1))
        session.add(
            PlanSession(
                id="s_ab12cd34ef",
                iso_week="2026-W28",
                ordinal=1,
                day="tue",
                sport="run",
                title="D07 PM — Cadence 5 km",
                purpose="quiet feet",
                export_to_garmin=True,
                export_zwo=False,
                prescription=prescription,
                revision=1,
            )
        )
    with session_scope(engine) as session:
        row = get_plan_session(session, "s_ab12cd34ef")
        assert row is not None
        assert row.iso_week == "2026-W28"
        assert row.prescription == prescription  # verbatim tree survives storage


def test_foreign_keys_are_enforced(tmp_path):
    engine = _fresh_engine()
    with pytest.raises(IntegrityError):
        with session_scope(engine) as session:
            session.add(
                PlanSession(
                    id="s_0000000000",
                    iso_week="2026-W99",  # no such week row
                    ordinal=1,
                    prescription={},
                    revision=1,
                )
            )
