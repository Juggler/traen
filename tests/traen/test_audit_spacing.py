"""Spacing section — the hard sessions of the week and the week seam."""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from tests.traen.audit_yaml import endurance_session, strength_session, week_yaml
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.spacing import build_spacing_section
from traen.coach import dose

_ISO = "2026-W28"
_PREV_ISO = "2026-W27"


def _hard_run(day, sid, minutes=45):
    return endurance_session(sport="run", day=day, minutes=minutes, workout_type="hills", sid=sid, percent=100.0)


def _hard_bike(day, sid, minutes=60):
    return endurance_session(sport="bike", day=day, minutes=minutes, workout_type="over_under", sid=sid, percent=100.0)


def _easy(sport, day, sid, minutes=60, workout_type=None):
    wt = workout_type or {"run": "easy", "bike": "endurance", "swim": "aerobic_endurance"}[sport]
    return endurance_session(sport=sport, day=day, minutes=minutes, workout_type=wt, sid=sid)


def _build(sessions, prev_sessions=()):
    week = parse_week_text(week_yaml(_ISO, sessions))
    return build_spacing_section(week=week, prev_week=parse_week_text(week_yaml(_PREV_ISO, list(prev_sessions))))


def test_hard_sessions_on_one_day_are_both_listed():
    section = _build([_hard_bike("wed", "s_stack00001"), _hard_run("wed", "s_stack00002")])
    assert {(h.session_id, h.date) for h in section.hard_sessions} == {
        ("s_stack00001", dt.date(2026, 7, 8)), ("s_stack00002", dt.date(2026, 7, 8)),
    }


def test_a_long_easy_run_and_leg_strength_are_not_hard_sessions():
    section = _build([
        _easy("run", "sat", "s_long000001", minutes=100, workout_type="long"),
        strength_session(day="wed", minutes=45, workout_type="lower", sid="s_str0000001"),
        _hard_run("sun", "s_long000002"),
    ])
    assert [h.session_id for h in section.hard_sessions] == ["s_long000002"]


def test_seam_consecutive_hard_across_weeks():
    section = _build(
        [_hard_bike("mon", "s_seam000001")],
        prev_sessions=[_hard_run("sun", "s_seam000002")],
    )
    assert section.seam_considered is True
    ref = next(r for r in section.hard_sessions if r.session_id == "s_seam000002")
    assert ref.from_previous_week is True
    assert [r.session_id for r in section.hard_sessions] == ["s_seam000002", "s_seam000001"]


def test_a_previous_week_with_no_stored_session_leaves_the_seam_unconsidered():
    """An empty previous week has nothing to judge the seam by (the ramp's BH-87 rule): the
    audit always hands one in, so `seam_considered` says whether it holds a session."""
    section = _build([_hard_run("mon", "s_clean00001"), _hard_bike("fri", "s_clean00002")])
    assert section.seam_considered is False
    assert section.notes == []
    assert _build([_hard_run("mon", "s_clean00001")], [_easy("run", "sun", "s_clean00003")]).seam_considered is True


# ── hard sessions, fewest days apart (seam included) (E-S22, WORKLOG D201) ───


@pytest.mark.parametrize("sessions, prev_sessions, apart", [
    # The previous week's Sunday to this Monday: 1 day apart, the seam counted.
    ([_hard_bike("mon", "s_apart00001")], [_hard_run("sun", "s_apart00002")], 1),
    # The previous week's own Saturday-Sunday pair is not counted; its Sunday to this Thursday is 4.
    ([_hard_bike("thu", "s_apart00003")], [_hard_run("sat", "s_apart00004"), _hard_bike("sun", "s_apart00005")], 4),
    # Two on one day: 0.
    ([_hard_bike("wed", "s_apart00006"), _hard_run("wed", "s_apart00007")], [], 0),
    # Tuesday to Thursday is 2, never "two days between".
    ([_hard_run("tue", "s_apart00008"), _hard_bike("thu", "s_apart00009")], [], 2),
])
def test_the_fewest_days_apart_counts_calendar_days_to_the_next_hard_session(sessions, prev_sessions, apart):
    assert _build(sessions, prev_sessions).min_hard_gap_days == apart


def test_one_hard_session_after_an_empty_week_has_no_pair_and_prints_none():
    section = _build([_hard_run("tue", "s_apart00010")])
    assert section.min_hard_gap_days is None
    assert dose._gap(SimpleNamespace(spacing=section)) == "none"
