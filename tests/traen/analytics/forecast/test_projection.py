"""Unit tests for assemble_forecast (pure, no DB).

The projection runs from the day after the anchor to its horizon — by default the last
planned session after the anchor (the MCP pivot, WP3b) — with one row per ISO week, and
no season plan: blocks and races decorate nothing.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from traen.analytics.forecast.projection import assemble_forecast
from traen.plan.schema import PlannedSession

PROFILE = {"threshold_speed": 4.0}
ZONE_SETS = {("run", "pace"): [{"name": "Z2", "lower": 0.5, "upper": 0.75}]}
ANCHOR = date(2026, 6, 15)  # Monday of 2026-W25


def _run(day: date, minutes: float, percent: float) -> tuple[date, PlannedSession]:
    session = PlannedSession.model_validate({
        "day": day.isoformat(), "sport": "run", "title": "Run", "purpose": "p",
        "prescription": {
            "general_info": {
                "title": "Run", "workout_type": "easy", "estimated_duration_minutes": minutes,
                "purpose": "aerobic", "difficulty": 3,
            },
            "description": "test run",
            "session_structure": [{
                "type": "segment", "intent": "work", "name": "s",
                "prescription": {"mode": "time", "time_minutes": minutes},
                "targets": {"intensity": {"percent": percent, "of": "threshold_pace"}},
            }],
        },
    })
    return day, session


def _forecast(sessions, **kw):
    return assemble_forecast(
        anchor_date=ANCHOR, seed_ctl=kw.pop("seed_ctl", 50.0), seed_atl=kw.pop("seed_atl", 50.0),
        profile=PROFILE, zone_sets=ZONE_SETS, sessions=sessions, **kw,
    )


def test_assemble_projects_the_planned_sessions_week_by_week():
    result = _forecast([_run(date(2026, 6, 16), 60, 100.0), _run(date(2026, 6, 23), 60, 100.0)])
    assert [w.iso_week for w in result.weeks] == ["2026-W25", "2026-W26"]
    assert result.weeks[0].planned_tss == pytest.approx(100.0, abs=1.0)
    assert result.seed.anchored is True


def test_the_horizon_is_the_last_planned_session():
    result = _forecast([_run(date(2026, 6, 16), 60, 100.0), _run(date(2026, 7, 1), 45, 80.0)])
    # Every ISO week from the anchor's to the horizon's, an empty one included.
    assert [w.iso_week for w in result.weeks] == ["2026-W25", "2026-W26", "2026-W27"]
    assert result.weeks[1].planned_tss == 0.0 and result.weeks[1].end_ctl is not None
    assert result.coverage == "projected 2026-W25 - 2026-W27, to 2026-07-01"
    # The last week's state is the horizon's day: a later horizon decays it further.
    later = _forecast([_run(date(2026, 6, 16), 60, 100.0), _run(date(2026, 7, 1), 45, 80.0)],
                      horizon=date(2026, 7, 5))
    assert later.weeks[-1].end_ctl < result.weeks[-1].end_ctl
    assert later.coverage.endswith("to 2026-07-05")


def test_a_session_on_or_before_the_anchor_is_not_projected():
    """The anchor day's real load is already in the seed: a stored session dated on or before
    the anchor is never projected from ``sessions``. One still due today comes in through
    ``due_today``, after the caller's matcher has said it has no activity (BH-27)."""
    result = _forecast([_run(ANCHOR, 60, 100.0), _run(ANCHOR + timedelta(days=1), 30, 70.0)])
    assert result.weeks[0].session_tss < 50.0  # only the 30-minute easy run


def test_nothing_after_the_anchor_projects_nothing():
    result = _forecast([_run(ANCHOR - timedelta(days=3), 60, 100.0)])
    assert result.weeks == []
    assert result.coverage == "nothing planned after 2026-06-15"
    assert result.notes == ["Nothing to project: no session is planned after the anchor date."]


def test_assemble_unanchored_when_no_seed():
    result = _forecast([_run(date(2026, 6, 16), 60, 100.0)], seed_ctl=0.0, seed_atl=0.0)
    assert result.seed.anchored is False
    assert any("unanchored" in n.lower() for n in result.notes)


def test_a_steep_ramp_is_a_number_and_never_a_flag():
    """D4's principle, applied to the forecast by the owner (the MCP pivot, WP3b review):
    the week-over-week ramp stays, and the 10 % threshold that turned it into
    `LOAD_RAMP_STEEP` is gone — as are ACWR and TSB bands, which were never flags."""
    # The anchor is a Monday: W25 is part-lived, so W26 ramps against the whole of it — its
    # executed Monday (nothing) and its planned rest (BH-26).
    result = _forecast([_run(date(2026, 6, 16), 30, 70.0), _run(date(2026, 6, 23), 90, 100.0)],
                       executed_this_week=0.0)
    first, second = result.weeks
    assert first.ramp_pct is None  # no week before it in the projection
    assert second.ramp_pct is not None and second.ramp_pct > 100.0
    assert second.acwr is not None and second.end_tsb is not None
    payload = result.model_dump(mode="json")
    assert "flags" not in payload
    assert all("flag_codes" not in week for week in payload["weeks"])


def test_a_projected_week_carries_no_block_decoration():
    """The season plan is not read (the MCP pivot, WP3b): a week is a load row only."""
    from traen.analytics.forecast.models import WeekProjection

    assert {"block", "block_focus", "flag_codes"}.isdisjoint(WeekProjection.model_fields)


# ── BH-27: today's planned session that has not happened yet ─────────────────
# The seed holds today's EXECUTED load. A session planned today and not yet done was in
# neither the seed nor the projection, which began tomorrow, so every projected CTL, ATL
# and TSB was low by its load. The caller's matcher names today's sessions with no activity
# (``due_today``); they are projected on today.

SATURDAY = date(2026, 6, 20)  # 2026-W25
SUNDAY = date(2026, 6, 21)


def _tss(dated: tuple[date, PlannedSession]) -> float:
    from traen.analytics.forecast.estimator import estimate_session_tss

    return estimate_session_tss(dated[1], PROFILE, ZONE_SETS).tss


def test_todays_session_with_no_activity_yet_is_projected_on_today():
    from traen.analytics.load import ALPHA_CTL

    long_run, recovery = _run(SATURDAY, 150, 75.0), _run(SUNDAY, 30, 70.0)
    kw = {"seed_ctl": 50.0, "seed_atl": 50.0, "profile": PROFILE, "zone_sets": ZONE_SETS}
    without = assemble_forecast(anchor_date=SATURDAY, sessions=[recovery], **kw)
    due = assemble_forecast(anchor_date=SATURDAY, sessions=[recovery], due_today=[long_run[1]], **kw)
    week = due.weeks[0]
    assert week.iso_week == "2026-W25"
    assert week.session_tss == pytest.approx(_tss(long_run) + _tss(recovery), abs=0.1)
    # The long run's load enters on Saturday and decays one day to Sunday's state (each
    # end_ctl is rounded to 0.1, so their difference is good to 0.1).
    assert week.end_ctl == pytest.approx(
        without.weeks[0].end_ctl + _tss(long_run) * ALPHA_CTL * (1 - ALPHA_CTL), abs=0.15
    )
    assert any("Run" in note and SATURDAY.isoformat() in note for note in due.notes)


def test_a_session_due_on_a_sunday_anchor_projects_the_anchors_own_week():
    """A Sunday anchor has no day of its week left after it, but today's session is one."""
    long_run = _run(SUNDAY, 150, 75.0)
    result = assemble_forecast(anchor_date=SUNDAY, seed_ctl=50.0, seed_atl=50.0, profile=PROFILE,
                               zone_sets=ZONE_SETS, sessions=[], due_today=[long_run[1]])
    assert [w.iso_week for w in result.weeks] == ["2026-W25"]
    assert result.weeks[0].session_tss == pytest.approx(_tss(long_run), abs=0.1)
    assert result.weeks[0].end_ctl is not None
    assert result.coverage == "projected 2026-W25 - 2026-W25, to 2026-06-21"


# ── BH-26: a part-lived week is not a week to ramp against ───────────────────
# The anchor's own week is projected only from the day after the anchor (or from the anchor
# day, for a session still due), so its planned load is a remainder. The week after it
# compared a whole week with that remainder: a spurious jump on every read after Monday.


def test_the_week_after_ramps_against_the_whole_of_the_part_lived_week():
    """Read on a Wednesday for an athlete who trains the same hour every day: done Monday
    to Wednesday, planned from Thursday. Next week is the same load, so a ramp of 0; against
    the remainder alone it read +75 %."""
    wednesday = date(2026, 6, 17)
    sessions = [_run(wednesday + timedelta(days=i), 60, 75.0) for i in range(1, 12)]  # Thu W25 .. Sun W26
    daily = _tss(sessions[0])
    result = assemble_forecast(anchor_date=wednesday, seed_ctl=50.0, seed_atl=50.0, profile=PROFILE,
                               zone_sets=ZONE_SETS, sessions=sessions, executed_this_week=3 * daily)
    part, whole = result.weeks
    assert part.executed_through == wednesday
    assert part.executed_tss == pytest.approx(3 * daily, abs=0.1)
    assert part.planned_tss == pytest.approx(4 * daily, abs=0.1)
    assert whole.ramp_pct == pytest.approx(0.0, abs=0.1)
    assert whole.executed_through is None and whole.executed_tss is None
    assert any("2026-W25" in note and "executed" in note for note in result.notes)


def test_without_the_executed_load_the_week_after_a_part_lived_week_has_no_ramp():
    result = _forecast([_run(date(2026, 6, 16), 30, 70.0), _run(date(2026, 6, 23), 90, 100.0)])
    part, after = result.weeks
    assert part.executed_through == ANCHOR and part.executed_tss is None
    assert after.ramp_pct is None
    assert any("2026-W26" in note and "ramp_pct" in note for note in result.notes)


def test_a_sunday_anchor_projects_whole_weeks_and_marks_none_part_lived():
    """With nothing due, a Sunday anchor's week has no row: every projected week is whole."""
    result = assemble_forecast(anchor_date=SUNDAY, seed_ctl=50.0, seed_atl=50.0, profile=PROFILE,
                               zone_sets=ZONE_SETS, sessions=[_run(SUNDAY + timedelta(days=1), 60, 75.0)],
                               executed_this_week=300.0)
    assert [w.iso_week for w in result.weeks] == ["2026-W26"]
    assert result.weeks[0].executed_through is None and result.weeks[0].ramp_pct is None


# ── ``days``: every projected day, for the dashboard, and in no published output ────────


def _end_of_week_state(point) -> tuple[float | None, float | None, float | None]:
    return point.ctl, point.atl, point.tsb


def test_days_is_every_projected_day_and_each_sunday_is_its_weeks_end_state():
    horizon = date(2026, 7, 5)  # the Sunday of 2026-W27
    result = _forecast([_run(date(2026, 6, 16), 60, 100.0), _run(date(2026, 6, 28), 90, 80.0)], horizon=horizon)
    assert [p.date for p in result.days] == [ANCHOR + timedelta(days=i) for i in range(1, 21)]
    by_day = {p.date: p for p in result.days}
    for week in result.weeks:
        sunday = date.fromisocalendar(int(week.iso_week[:4]), int(week.iso_week[6:]), 7)
        assert _end_of_week_state(by_day[sunday]) == (week.end_ctl, week.end_atl, week.end_tsb), week.iso_week


def test_the_last_week_ends_on_the_horizon_in_days_too():
    result = _forecast([_run(date(2026, 6, 16), 60, 100.0), _run(date(2026, 7, 1), 45, 80.0)])  # a Wednesday
    assert result.days[-1].date == date(2026, 7, 1)
    assert _end_of_week_state(result.days[-1]) == (
        result.weeks[-1].end_ctl, result.weeks[-1].end_atl, result.weeks[-1].end_tsb,
    )


def test_a_session_due_today_puts_today_first_in_days():
    """The anchor's own day is a projected day only when a session is still due on it."""
    long_run = _run(SATURDAY, 150, 75.0)
    kw = {"seed_ctl": 50.0, "seed_atl": 50.0, "profile": PROFILE, "zone_sets": ZONE_SETS}
    due = assemble_forecast(anchor_date=SATURDAY, sessions=[_run(SUNDAY, 30, 70.0)], due_today=[long_run[1]], **kw)
    assert [p.date for p in due.days] == [SATURDAY, SUNDAY]
    nothing_due = assemble_forecast(anchor_date=SATURDAY, sessions=[_run(SUNDAY, 30, 70.0)], **kw)
    assert [p.date for p in nothing_due.days] == [SUNDAY]
    on_sunday = assemble_forecast(anchor_date=SUNDAY, sessions=[], due_today=[long_run[1]], **kw)
    assert [p.date for p in on_sunday.days] == [SUNDAY]
    assert on_sunday.days[0].ctl == on_sunday.weeks[0].end_ctl


def test_nothing_to_project_has_no_days():
    assert _forecast([_run(ANCHOR - timedelta(days=3), 60, 100.0)]).days == []


def test_days_is_in_no_published_output():
    """``training_forecast`` publishes ``model_dump(mode="json", exclude_none=True)`` and ``plan
    forecast --json`` publishes ``model_dump_json``: with ``days`` set, both are byte for byte what
    they were before it existed."""
    result = _forecast([_run(date(2026, 6, 16), 60, 100.0)], horizon=date(2026, 6, 21))
    assert result.days
    without = result.model_copy(update={"days": []})
    assert result.model_dump(mode="json", exclude_none=True) == without.model_dump(mode="json", exclude_none=True)
    assert result.model_dump_json(indent=2) == without.model_dump_json(indent=2)
    assert "days" not in result.model_dump() and '"days"' not in result.model_dump_json()
