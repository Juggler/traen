"""The query snapshot's ``strength_sets``: one row per logged set, beside its planned set (WORKLOG D257).

A log of a planned strength session is joined to the plan as the session view joins it
(``strength_execution.build_strength_execution``): the prescription beside each set and the outcome; a set
logged as prescribed takes the plan's exact values and leaves a range NULL. A log with no planned session
keeps its own numbers and no outcome. A set's notes are never read. Made-up sessions and words only.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import time_machine

from tests.traen.plan_seed import seed_week
from traen.analytics.strength_progression import build_strength_progressions
from traen.analytics.training_query import snapshot
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.scoped import get_plan_session
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.schemas.manual_activity import ManualActivityLog
from traen.schemas.strength import StrengthCompletionLog, StrengthSetActual
from traen.sync.manual import log_manual_activity, materialize_completion

pytestmark = pytest.mark.fail_closed

SUBJECT = "query-strength@example.invalid"
#: Wednesday 14 October 2026, midday on the athlete's clock (ISO week 2026-W42).
NOW = dt.datetime(2026, 10, 14, 12, 0, tzinfo=ZoneInfo("Europe/Copenhagen"))
STRENGTH = "s_qstr000042"
REHAB = "s_qreh000042"
NOTE = "made-up words about a made-up set"


def _session(session_id: str, day: str, workout_type: str) -> str:
    return f"""\
  - id: {session_id}
    day: {day}
    sport: strength
    title: Lower strength
    purpose: keep force
    prescription:
      description: a lower-body dose
      general_info:
        title: Lower strength
        purpose: keep force
        workout_type: {workout_type}
        estimated_duration_minutes: 20.0
        equipment_needed: [barbell]
        difficulty: 5
      blocks:
        - block_type: main
          title: Main lift
          format: {{kind: straight_sets}}
          items:
            - type: exercise
              title: Back squat
              program_exercise_id: back-squat
              prescription_id: lower-a-squat
              priority: must_do
              dose: {{mode: reps, sets: 2, reps: {{min: 5, max: 5}}, side: bilateral}}
              load_prescription: {{mode: kg, min: 80, max: 80}}
            - type: exercise
              title: Calf raise
              program_exercise_id: calf-raise
              prescription_id: lower-a-calf
              priority: must_do
              dose: {{mode: reps, sets: 2, reps: {{min: 12, max: 15}}, side: each_side}}
              load_prescription: {{mode: kg, min: 20, max: 24}}
"""


WEEK = 'iso_week: "2026-W42"\nsessions:\n' + _session(STRENGTH, "mon", "lower") + _session(REHAB, "tue", "rehab")


def _set(item: int, index: int, status: str, **fields) -> dict:
    title, exercise, prescription, side = (("Back squat", "back-squat", "lower-a-squat", "bilateral") if item == 0
                                           else ("Calf raise", "calf-raise", "lower-a-calf", "each_side"))
    return StrengthSetActual(
        block_index=0, item_index=item, set_index=index, title=title, program_exercise_id=exercise,
        prescription_id=prescription, mode="reps", load_unit="kg", load_semantics="external", side=side,
        status=status, **fields,
    ).model_dump(mode="json")


@pytest.fixture(autouse=True)
def _midday_and_fresh_cache():
    snapshot.clear_cache()
    with time_machine.travel(NOW, tick=False), use_tool_caller("mcp"):
        yield
    snapshot.clear_cache()


@pytest.fixture
def athlete():
    athlete_id = provision_user(SUBJECT)
    with use_athlete(athlete_id), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
    with use_subject(SUBJECT):
        seed_week(WEEK, base_revision="new", reason="the strength week")
    return athlete_id


def _tick(athlete_id, session_id: str, *sets: dict) -> str:
    with use_athlete(athlete_id), open_session() as s:
        return materialize_completion(
            s, session_id, strength=StrengthCompletionLog(sets=list(sets), duration_minutes=20)).activity_key


def _ask(sql: str) -> list[list]:
    with use_subject(SUBJECT):
        return tools.query_training_data(sql, 200)["rows"]


COLUMNS = ("SELECT activity_key, date, item_index, set_index, exercise, exercise_id, status, outcome, reps, load, "
           "from_plan, target_reps_min, target_reps_max, target_load_min, target_load_max, effort, effort_scale "
           "FROM strength_sets ORDER BY date, item_index, set_index")


def test_each_logged_set_sits_beside_its_planned_set_and_as_prescribed_takes_the_plans_exact_values(athlete):
    key = _tick(athlete, STRENGTH,
                _set(0, 1, "as_prescribed"),
                _set(0, 2, "done", actual_reps=4, actual_load=80.0, actual_effort={"mode": "rir", "value": 1}),
                _set(1, 1, "as_prescribed", notes=NOTE),
                _set(1, 2, "skipped"))
    assert _ask(COLUMNS) == [
        [key, "2026-10-12", 0, 1, "Back squat", "program:back-squat", "as_prescribed", "on_target", 5, 80.0, 1,
         5, 5, 80.0, 80.0, None, None],
        [key, "2026-10-12", 0, 2, "Back squat", "program:back-squat", "done", "under", 4, 80.0, 0,
         5, 5, 80.0, 80.0, 1.0, "rir"],
        # a range is never collapsed: as prescribed against 12-15 reps at 20-24 kg leaves reps and load NULL
        [key, "2026-10-12", 1, 1, "Calf raise", "program:calf-raise", "as_prescribed", "on_target", None, None, 0,
         12, 15, 20.0, 24.0, None, None],
        [key, "2026-10-12", 1, 2, "Calf raise", "program:calf-raise", "skipped", "skipped", None, None, 0,
         12, 15, 20.0, 24.0, None, None],
    ]
    with use_athlete(athlete), open_session() as s:
        served = snapshot.current_snapshot(s).data
    assert NOTE.encode() not in served


def test_a_weight_left_to_the_plan_reaches_every_reader(athlete):
    """2026-12-25: ticked sets, and sets logged with the weight left empty, reached no reader but this table's
    ticked rows: the progression had no weight for them. The stored log, as ``activity_detail`` serves it, is
    what the athlete entered."""
    key = _tick(athlete, STRENGTH, _set(0, 1, "as_prescribed"), _set(0, 2, "done", actual_reps=4))
    assert _ask("SELECT set_index, reps, load, from_plan FROM strength_sets ORDER BY set_index") == [
        [1, 5, 80.0, 1], [2, 4, 80.0, 1]]
    with use_athlete(athlete), open_session() as s:
        log_manual_activity(s, ManualActivityLog(
            sport="strength", title="Gym", date=dt.date(2026, 10, 5), duration_minutes=30, source="mcp",
            strength_sets=[StrengthSetActual(**_set(0, 1, "done", actual_reps=5, actual_load=75.0))]))
    with use_athlete(athlete), open_session() as s:
        progression = build_strength_progressions(s, as_of=NOW.date())["program:back-squat"]
        assert [(p.top_load, p.top_reps, p.volume_load) for p in progression.points] == [(75, 5, 375), (80, 5, 720)]
    with use_subject(SUBJECT):
        sets = tools.activity_detail(key)["strength_sets"]
    assert [StrengthSetActual(**row).actual_load for row in sets] == [None, None]


def test_the_trend_reads_the_plan_as_the_other_reads_do(athlete):
    """A log made before its session was planned stores no link: the completion rule finds the session for the
    query table, and must for the trend. A stored week that no longer validates blanks its own sets alone."""
    for day in (5, 11):
        with use_athlete(athlete), open_session() as s:
            log_manual_activity(s, ManualActivityLog(
                sport="strength", title="Lower strength", date=dt.date(2026, 10, day), duration_minutes=30,
                source="mcp",
                strength_sets=[StrengthSetActual(**_set(0, 1, "done", actual_reps=5, actual_load=75.0))]))
    with use_athlete(athlete), open_session() as s:
        log_manual_activity(s, ManualActivityLog(
            sport="strength", title="Lower strength", date=dt.date(2026, 10, 14), duration_minutes=30, source="mcp",
            strength_sets=[StrengthSetActual(**_set(0, 1, "done", actual_reps=5))]))
    late = _session("s_qlate00042", "wed", "lower")
    with use_subject(SUBJECT):
        seed_week(WEEK + late, reason="planned after the log")

    def points() -> list[float]:
        with use_athlete(athlete), open_session() as s:
            return [p.top_load for p in build_strength_progressions(s, as_of=NOW.date())["program:back-squat"].points]

    assert points() == [75, 75, 80]
    with use_athlete(athlete), open_session() as s:
        get_plan_session(s, "s_qlate00042").prescription = {"description": "broken"}
    assert points() == [75, 75]


def test_a_rehab_session_is_found_through_its_planned_session(athlete):
    _tick(athlete, STRENGTH, _set(0, 1, "as_prescribed"))
    rehab = _tick(athlete, REHAB, _set(1, 1, "done", actual_reps=15, actual_load=22.0))
    rows = _ask("SELECT st.activity_key, p.intent, st.reps, st.load, st.outcome FROM strength_sets st "
                "JOIN activities a USING (activity_key) JOIN planned_sessions p ON p.session_id = a.planned_session_id "
                "WHERE p.intent IN ('rehab', 'mobility')")
    assert rows == [[rehab, "rehab", 15, 22.0, "on_target"]]


def test_a_set_not_in_the_plan_is_extra_with_no_targets(athlete):
    _tick(athlete, STRENGTH, _set(0, 1, "as_prescribed"), _set(0, 3, "done", actual_reps=5, actual_load=80.0))
    assert _ask("SELECT set_index, outcome, reps, target_reps_min, from_plan FROM strength_sets "
                "ORDER BY set_index") == [[1, "on_target", 5, 5, 1], [3, "extra", 5, None, 0]]


def test_a_log_with_no_planned_session_keeps_its_own_numbers_and_no_outcome(athlete):
    with use_athlete(athlete), open_session() as s:
        log_manual_activity(s, ManualActivityLog(
            sport="strength", title="Gym", date=dt.date(2026, 10, 11), duration_minutes=30, source="mcp",
            strength_sets=[StrengthSetActual(**_set(0, 1, "done", actual_reps=6, actual_load=70.0)),
                           StrengthSetActual(**_set(1, 1, "as_prescribed"))]))
    assert _ask("SELECT item_index, status, outcome, reps, load, from_plan, target_reps_min FROM strength_sets "
                "ORDER BY item_index") == [[0, "done", None, 6, 70.0, 0, None], [1, "as_prescribed", None, None,
                                                                                    None, 0, None]]


def _lift(day: dt.date, *sets: dict) -> None:
    with open_session() as s:
        log_manual_activity(s, ManualActivityLog(
            sport="strength", title="Gym", date=day, duration_minutes=30, source="mcp",
            strength_sets=[StrengthSetActual(**_set(0, n, "skipped") | {"status": "done"} | fields)
                           for n, fields in enumerate(sets, start=1)]))


def test_each_exercise_is_one_row_with_its_body_part_its_best_and_its_max(athlete):
    warm_up = {"title": "Back squat, warm-up", "program_exercise_id": "back-squat-warmup", "actual_reps": 5,
               "actual_load": 40.0, "item_index": 2}
    push_up = {"title": "Push-up", "program_exercise_id": None, "prescription_id": None, "actual_reps": 20,
               "load_unit": "bodyweight", "load_semantics": "bodyweight", "item_index": 3}
    two_left = {"mode": "rir", "value": 2}
    with use_athlete(athlete):
        _lift(dt.date(2026, 9, 28), {"actual_reps": 5, "actual_load": 80.0, "actual_effort": two_left}, warm_up)
        _lift(dt.date(2026, 10, 5), {"actual_reps": 1, "actual_load": 95.0, "actual_effort": two_left | {"value": 0}},
              push_up)
    assert _ask("SELECT exercise_id, exercise, body_part, movement, sessions, sets, first_date, last_date, load_unit, "
                "best_load, best_reps, best_date, est_from, est_last_date, tested_1rm, tested_date, testable "
                "FROM strength_exercises") == [
        ["program:back-squat", "Back squat", "lower", "squat", 2, 2, "2026-09-28", "2026-10-05", "kg",
         95.0, 1, "2026-10-05", "tested", "2026-10-05", 95.0, "2026-10-05", 1],
        [None, "Push-up", "upper", "push", 1, 1, "2026-10-05", "2026-10-05", None,
         None, None, None, None, None, None, None, 0],
    ]
    ((one, low, high, three),) = _ask("SELECT est_1rm, est_1rm_low, est_1rm_high, est_3rm FROM strength_exercises "
                                      "WHERE body_part = 'lower'")
    assert abs(one - 95) < 1.5 and low < 95 < high and three == pytest.approx(one * 0.956, abs=0.1)
    assert _ask("SELECT exercise, body_part, warm_up, reps_left, reps_left_from FROM strength_sets "
                "ORDER BY date, item_index") == [
        ["Back squat", "lower", 0, 2.0, "stated"], ["Back squat, warm-up", "lower", 1, None, None],
        ["Back squat", "lower", 0, 0.0, "stated"], ["Push-up", "upper", 0, None, None]]


def test_a_ticked_set_speaks_at_the_plans_effort_and_a_skipped_one_not_at_all(athlete):
    """RPE 7 to 8 is 2 to 3 reps left, read at its middle; nobody observed it, and the table says so."""
    load = "load_prescription: {mode: kg, min: 80, max: 80}"
    session = _session("s_qeff000042", "wed", "lower").replace(
        load, f"{load}\n              effort_target: {{mode: rpe, min: 7, max: 8}}")
    with use_subject(SUBJECT):
        seed_week(WEEK + session, reason="a planned effort")
    _tick(athlete, "s_qeff000042", _set(0, 1, "as_prescribed"), _set(0, 2, "skipped"))
    assert _ask("SELECT set_index, reps_left, reps_left_from FROM strength_sets ORDER BY set_index") == [
        [1, 2.5, "planned"], [2, None, None]]
    ((sets, one, basis, tested, testable),) = _ask(
        "SELECT sets, est_1rm, est_from, tested_1rm, testable FROM strength_exercises")
    assert (sets, basis, tested, testable) == (1, "planned", None, 1)
    # 7.5 reps to failure are done at 0.843 of the max.
    assert one == pytest.approx(80 / 0.843, abs=0.2)


def test_no_log_means_an_empty_table(athlete):
    assert _ask("SELECT count(*) FROM strength_sets") == [[0]]
