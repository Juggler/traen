"""Recovery-shape section — rest/easy days, the hard, quality and VO2max counts, monotony."""

from __future__ import annotations

import datetime as dt

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.recovery import build_recovery_section

_ISO = "2026-W28"  # Monday 2026-07-06
_MONDAY = dt.date(2026, 7, 6)


def _easy(sport, day, sid, minutes=60):
    wt = {"run": "easy", "bike": "endurance", "swim": "aerobic_endurance"}[sport]
    return endurance_session(sport=sport, day=day, minutes=minutes, workout_type=wt, sid=sid)


def _build(sessions, *, daily_tss=None):
    """The section over the sessions alone; the training days in a row are the dated audit's
    (``tests/traen/test_audit_training_days.py``)."""
    week = parse_week_text(week_yaml(_ISO, sessions))
    return build_recovery_section(week=week, daily_tss=daily_tss or {}, training_days=())


def test_rest_and_easy_day_counts():
    days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    sessions = [_easy("run", d, f"s_rest0000{i:02d}") for i, d in enumerate(days)]
    section = _build(sessions)
    assert section.rest_days == 0
    assert section.easy_days == 7

    section = _build(sessions[:4])  # mon-thu only
    assert section.rest_days == 3


def test_quality_counts():
    sessions = [
        endurance_session(sport="bike", day="tue", minutes=60, workout_type="over_under", sid="s_cap0000001"),
        endurance_session(sport="bike", day="thu", minutes=60, workout_type="anaerobic", sid="s_cap0000002"),
        endurance_session(sport="bike", day="sat", minutes=60, workout_type="sprint", sid="s_cap0000003"),
    ]
    section = _build(sessions)
    assert section.hard_count_by_sport["bike"] == 3
    # Every hard session is also a quality session; sub-threshold quality counts
    # too (issue #227, and see tests/traen/test_audit_quality_classification.py).
    assert section.quality_count_by_sport["bike"] == 3


def test_vo2_count_across_sports():
    sessions = [
        endurance_session(sport="bike", day="tue", minutes=60, workout_type="vo2max", sid="s_vo20000001"),
        endurance_session(sport="bike", day="thu", minutes=60, workout_type="vo2max", sid="s_vo20000002"),
        endurance_session(sport="swim", day="sat", minutes=45, workout_type="vo2_aerobic_power", sid="s_vo20000003"),
    ]
    section = _build(sessions)
    assert section.vo2_count_total == 3


def test_monotony_and_strain():
    sessions = [_easy("run", d, f"s_mono000{i:03d}") for i, d in enumerate(["mon", "tue", "wed", "thu", "fri", "sat"])]
    uniform = {_MONDAY + dt.timedelta(days=i): 50.0 for i in range(7)}
    section = _build(sessions, daily_tss=uniform)
    assert section.planned_monotony is None  # sd == 0

    near_uniform = dict(uniform)
    near_uniform[_MONDAY + dt.timedelta(days=6)] = 45.0
    section = _build(sessions, daily_tss=near_uniform)
    assert section.planned_monotony is not None and section.planned_monotony > 2.0
    assert section.planned_strain is not None
