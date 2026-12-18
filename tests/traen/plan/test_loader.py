"""traen/plan/loader.py — plan-store rows → models (the store boundary).

The loader must return the IDENTICAL Pydantic objects the file parse produces (it reads weeks and
sessions only: the season row's reader left in plan-store package 5),
honour the None-vs-empty-week polarity two dashboard builders depend on, and
surface bad rows as PlanLoadError naming the entity + field path.
"""

from __future__ import annotations

import pytest

from tests.traen.plan_rows import parse_week_text
from traen.db.session import open_session
from traen.plan.loader import PlanLoadError, load_all_weeks, load_week_file
from traen.plan.schema import WeekFile

WEEK_YAML = """\
iso_week: "2026-W28"
notes: week notes
sessions:
  - id: s_aaaaaaaaaa
    day: tue
    sport: run
    title: "Easy Run"
    purpose: easy aerobic run
    export_to_garmin: true
    export_zwo: false
    prescription:
      description: easy run
      general_info:
        title: "Easy Run"
        purpose: easy aerobic run
        workout_type: easy
        estimated_duration_minutes: 40.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Easy run
          intent: work
          activity: run
          prescription:
            mode: time
            time_minutes: 32.0
"""

EMPTY_WEEK_YAML = 'iso_week: "2026-W30"\nnotes: planned but empty\n'


def _week(iso_week: str):
    with open_session() as s:
        return load_week_file(s, iso_week)


def _weeks():
    with open_session() as s:
        return load_all_weeks(s)


def test_load_week_file_equals_file_parse(seed_coach_db):
    seed_coach_db(weeks={"2026-W28": WEEK_YAML})
    loaded = _week("2026-W28")
    assert isinstance(loaded, WeekFile)
    assert loaded == parse_week_text(WEEK_YAML)


def test_week_polarity_none_for_missing_week_row(seed_coach_db):
    """volume.py keys on `is None` — a week with NO row must be None."""
    seed_coach_db(weeks={"2026-W28": WEEK_YAML})
    assert _week("2026-W99") is None


def test_week_polarity_weekfile_for_existing_empty_week(seed_coach_db):
    """compliance.py keys on `is not None` — an existing week row with zero
    sessions must be a WeekFile, never None."""
    seed_coach_db(weeks={"2026-W30": EMPTY_WEEK_YAML})
    loaded = _week("2026-W30")
    assert isinstance(loaded, WeekFile)
    assert loaded.sessions == []


def test_load_all_weeks_sorted(seed_coach_db):
    seed_coach_db(weeks={"2026-W30": EMPTY_WEEK_YAML, "2026-W28": WEEK_YAML})
    assert [w.iso_week for w in _weeks()] == ["2026-W28", "2026-W30"]


def test_load_all_weeks_empty_on_empty_store(seed_coach_db):
    seed_coach_db()
    assert _weeks() == []


def test_bad_stored_row_raises_planloaderror_naming_entity(seed_coach_db):
    seed_coach_db(weeks={"2026-W28": WEEK_YAML})
    # Corrupt the stored prescription: drop required fields.
    from traen.db.scoped import get_plan_session
    from traen.db.session import get_engine, session_scope

    engine = get_engine()
    try:
        with session_scope(engine) as s:
            get_plan_session(s, "s_aaaaaaaaaa").prescription = {"description": "broken"}
    finally:
        engine.dispose()

    with pytest.raises(PlanLoadError) as exc_info:
        _week("2026-W28")
    msg = str(exc_info.value)
    assert "plan load error [plan week 2026-W28]" in msg
    assert "prescription" in msg or "general_info" in msg
    assert "Traceback" not in msg


def test_loader_error_message_shape_is_agent_readable():
    err_msg = (
        "plan load error [plan week 2026-W28]:\n"
        "  sessions[0].priority: Input should be 'A', 'B' or 'C'"
    )
    exc = PlanLoadError(err_msg)
    assert "plan load error [" in str(exc)
    assert "priority" in str(exc)
