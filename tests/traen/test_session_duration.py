"""Tests for session_duration_minutes — the single derived-duration computation."""

from __future__ import annotations

from traen.analytics.forecast.estimator import session_duration_minutes
from traen.plan.schema import PlannedSession


def _run_session(structure: list[dict], *, est: float | None = 999.0) -> PlannedSession:
    gi = {
        "title": "T",
        "purpose": "p",
        "workout_type": "easy",
        "difficulty": 3,
    }
    if est is not None:
        gi["estimated_duration_minutes"] = est
    return PlannedSession.model_validate({
        "id": "s_0000000001",
        "day": "mon",
        "sport": "run",
        "title": "T",
        "purpose": "p",
        "prescription": {
            "description": "d",
            "general_info": gi,
            "session_structure": structure,
        },
    })


def _seg(name, minutes, intent="work"):
    return {"type": "segment", "name": name, "intent": intent,
            "prescription": {"mode": "time", "time_minutes": minutes}}


def test_fully_timed_sums_all_bouts_including_recovery():
    # 10 warmup + 3x(2 work / 1 recovery) + 5 cooldown = 10 + 3*3 + 5 = 24
    structure = [
        _seg("wu", 10, intent="warmup"),
        {"type": "repeat", "name": "main", "repeat": {"count": 3}, "children": [
            _seg("hard", 2, intent="work"),
            _seg("easy", 1, intent="recovery"),
        ]},
        _seg("cd", 5, intent="cooldown"),
    ]
    result = session_duration_minutes(_run_session(structure), profile={}, zone_sets={})
    assert result.resolved is True
    assert result.unresolved_steps == []
    assert round(result.minutes) == 24


def test_distance_bout_resolves_via_threshold_speed():
    # 1000 m at 100% of threshold pace (IF=1.0), threshold_speed 5 m/s
    # -> 200 s -> 3.333 min. percent is a whole-number percent (100 = 100%).
    structure = [{
        "type": "segment", "name": "km", "intent": "work",
        "prescription": {"mode": "distance", "distance_meters": 1000},
        "targets": {"intensity": {"percent": 100.0, "of": "threshold_pace"}},
    }]
    profile = {"threshold_speed": 5.0}
    result = session_duration_minutes(_run_session(structure), profile=profile, zone_sets={})
    assert result.resolved is True
    assert 3.0 < result.minutes < 3.7


def test_open_step_is_unresolved_but_partial_sum_returned():
    structure = [
        _seg("wu", 10, intent="warmup"),
        {"type": "segment", "name": "rest easy", "intent": "work",
         "prescription": {"mode": "open", "open_instruction": "easy for the rest"}},
    ]
    result = session_duration_minutes(_run_session(structure), profile={}, zone_sets={})
    assert result.resolved is False
    assert result.unresolved_steps == ["rest easy"]
    assert round(result.minutes) == 10  # partial sum of the resolvable bouts


def test_no_structure_returns_zero_unresolved():
    result = session_duration_minutes(_run_session([]), profile={}, zone_sets={})
    assert result.resolved is False
    assert result.minutes == 0.0
