"""DURATION_UNRESOLVED: structural, threshold-agnostic warning for steps whose
duration can never be derived — an open-mode step with no fixed time. Distance
steps (with or without a target) derive from the sport's speed reference and are
never flagged (MCP review 2026-07: a plain 2600 m endurance swim is conventional
authoring, not a fault)."""

from __future__ import annotations

from traen.plan.schema import PlannedSession, WeekFile
from traen.plan.validation import check_duration_unresolved


def _week(structure: list[dict]) -> WeekFile:
    ps = PlannedSession.model_validate({
        "id": "s_0000000001", "day": "mon", "sport": "run", "title": "T", "purpose": "p",
        "prescription": {
            "description": "d",
            "general_info": {"title": "T", "purpose": "p", "workout_type": "easy", "difficulty": 3},
            "session_structure": structure,
        },
    })
    return WeekFile(iso_week="2026-W28", sessions=[ps])


def test_open_step_flags():
    wk = _week([{"type": "segment", "name": "easy rest", "intent": "work",
                 "prescription": {"mode": "open", "open_instruction": "rest"}}])
    codes = [v.code for v in check_duration_unresolved([wk])]
    assert codes == ["DURATION_UNRESOLVED"]


def test_distance_work_without_target_does_not_flag():
    wk = _week([{"type": "segment", "name": "km", "intent": "work",
                 "prescription": {"mode": "distance", "distance_meters": 1000}}])
    assert check_duration_unresolved([wk]) == []


def test_distance_work_with_target_does_not_flag():
    wk = _week([{"type": "segment", "name": "km", "intent": "work",
                 "prescription": {"mode": "distance", "distance_meters": 1000},
                 "targets": {"intensity": {"zone": "threshold", "of": "threshold_pace"}}}])
    assert check_duration_unresolved([wk]) == []


def test_timed_step_does_not_flag():
    wk = _week([{"type": "segment", "name": "run", "intent": "work",
                 "prescription": {"mode": "time", "time_minutes": 40}}])
    assert check_duration_unresolved([wk]) == []


def test_nested_open_step_inside_repeat_flags():
    wk = _week([{"type": "repeat", "name": "main", "repeat": {"count": 3}, "children": [
        {"type": "segment", "name": "on", "intent": "work",
         "prescription": {"mode": "time", "time_minutes": 2}},
        {"type": "segment", "name": "float", "intent": "recovery",
         "prescription": {"mode": "open"}},
    ]}])
    assert [v.code for v in check_duration_unresolved([wk])] == ["DURATION_UNRESOLVED"]
