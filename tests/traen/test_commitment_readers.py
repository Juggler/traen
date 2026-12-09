"""Commitments merged into the load readers — gap 22 §3, and its §3.1 trap.

The centrepiece is the double-count boundary. Past days already carry the real
`ActivityResult.load_score` through the seed, so commitment load may be added to
FUTURE days only — and "today" is the off-by-one that produces a plausible number
rather than an obvious crash, which is why it is asserted from both sides here
rather than left to the shared predicate.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.audit_yaml import endurance_session, week_before, week_yaml
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.ramp import build_ramp_section
from traen.analytics.forecast.projection import assemble_forecast
from traen.plan.commitments import StandingCommitment, briefing_line, expand_occurrences
from traen.plan.dates import session_date
from traen.swim_load import swim_load

# 2026-08-10 is a Monday; ISO week 2026-W33.
_MON = dt.date(2026, 8, 10)
_WEEK = "2026-W33"


def _commitment(**kw) -> StandingCommitment:
    base = {
        "id": "c_00000000aa",
        "label": "Bike commute",
        "sport": "bike",
        "active_from": dt.date(2026, 1, 1),
        "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 2},
        "expected": {"duration_minutes": 30.0, "distance_km": 13.0, "estimated_load": 17.0},
        "load_basis": "device",
        "consumes_availability": False,
        "match_rule": {"duration_minutes_min": 20, "duration_minutes_max": 45},
    }
    base.update(kw)
    return StandingCommitment.model_validate(base)


def _occurrences(commitment=None, start=_MON, end=_MON + dt.timedelta(days=6), unavailable=None):
    return expand_occurrences(
        [commitment or _commitment()], start=start, end=end,
        unavailable_sports_by_day=unavailable or {},
    )


# Built with the shared audit-yaml helper: the prescription union resolves the
# sport by SHAPE, so a hand-rolled minimal payload silently picks the wrong arm.
_WEEK_YAML = week_yaml(
    _WEEK,
    [endurance_session(sport="bike", day="wed", minutes=90,
                       workout_type="endurance", sid="s_commit0001",
                       title="Threshold intervals")],
)

# ── the forecast: the double-count boundary (§3.1) ──────────────────────────


def _forecast(anchor: dt.date, occurrences):
    """Projected to the week's Sunday, so every weekday's commute is inside the horizon:
    the boundary these tests are about is the anchor's, not the horizon's."""
    week = parse_week_text(_WEEK_YAML)
    return assemble_forecast(
        anchor_date=anchor, seed_ctl=50.0, seed_atl=50.0, profile={}, zone_sets={},
        sessions=[(session_date(week.iso_week, s.day), s) for s in week.sessions],
        occurrences=occurrences, horizon=_MON + dt.timedelta(days=6),
    )


def test_commitment_load_reaches_the_projection_and_is_reported_separately():
    anchor = _MON - dt.timedelta(days=1)  # the Sunday before: the whole week is future
    got = _forecast(anchor, _occurrences())
    week = got.weeks[0]
    assert week.commitment_tss == pytest.approx(10 * 17.0)
    assert week.session_tss > 0
    assert week.planned_tss == pytest.approx(week.session_tss + week.commitment_tss)


def test_without_commitments_the_projection_is_exactly_what_it_was():
    anchor = _MON - dt.timedelta(days=1)
    bare, merged = _forecast(anchor, []), _forecast(anchor, _occurrences())
    assert bare.weeks[0].commitment_tss == 0.0
    assert bare.weeks[0].planned_tss == bare.weeks[0].session_tss
    assert merged.weeks[0].planned_tss > bare.weeks[0].planned_tss


@pytest.mark.parametrize(
    ("anchor", "expected_days"),
    [
        (_MON - dt.timedelta(days=1), 5),  # anchored Sunday: all five weekdays are future
        (_MON, 4),                          # anchored ON Monday: Monday is PAST, four remain
        (_MON + dt.timedelta(days=2), 2),   # anchored Wednesday: Thu + Fri remain
    ],
)
def test_the_boundary_day_belongs_to_the_executed_arm_not_the_projected_one(anchor, expected_days):
    """`d <= anchor_date` is the session loop's own predicate and the commitment
    loop must use the SAME one. The anchor day's real activity is already in the
    seed; adding its expected load again would count one commute twice, on a day
    that looks entirely plausible either way."""
    got = _forecast(anchor, _occurrences())
    assert got.weeks[0].commitment_tss == pytest.approx(expected_days * 2 * 17.0)


def test_a_none_basis_commitment_adds_nothing_to_the_projection():
    none_basis = _commitment(
        load_basis="none", match_rule=None, expected={"duration_minutes": 720.0}
    )
    got = _forecast(_MON - dt.timedelta(days=1), _occurrences(none_basis))
    assert got.weeks[0].commitment_tss == 0.0


def test_the_projected_total_stays_finite():
    import math

    got = _forecast(_MON - dt.timedelta(days=1), _occurrences())
    assert all(math.isfinite(w.planned_tss) for w in got.weeks)


# ── the ramp: both sides of the comparison, or neither ─────────────────────


def test_planned_volume_includes_commitments_because_the_baseline_already_does():
    """The chronic ratio holds planned minutes against a 28-day EXECUTED baseline,
    and the executed side already contains every commute ride. Counting them on
    one side only made every week read as a volume drop."""
    week = parse_week_text(_WEEK_YAML)
    bare, _ = build_ramp_section(
        week=week, prev_week=week_before(week), baselines={}, estimates=[],
    )
    merged, _ = build_ramp_section(
        week=week, prev_week=week_before(week), baselines={}, estimates=[],
        occurrences=_occurrences(),
    )
    bare_bike = next((s for s in bare.sports if s.sport == "bike"), None)
    merged_bike = next(s for s in merged.sports if s.sport == "bike")
    assert merged_bike.planned_minutes == (bare_bike.planned_minutes if bare_bike else 0.0) + 300.0


def test_the_longest_session_rule_does_not_see_a_commitment():
    """A commitment is never the week's long run. Letting a 30-minute commute into
    a spike ratio would compare a fixed daily exposure against a progression."""
    run_commute = _commitment(
        sport="run", label="Run commute",
        expected={"duration_minutes": 25.0, "distance_km": 4.0, "estimated_load": 20.0},
    )
    week = parse_week_text(_WEEK_YAML)
    merged, _ = build_ramp_section(
        week=week, prev_week=week_before(week), baselines={}, estimates=[], occurrences=_occurrences(run_commute),
    )
    run = next(s for s in merged.sports if s.sport == "run")
    assert run.planned_minutes == 250.0
    assert run.longest_planned_minutes in (None, 0.0)


def test_the_previous_week_gets_the_same_treatment(monkeypatch):
    """Otherwise the week-over-week band reports a step change on whichever week
    the commitment happened to be declared in."""
    week = parse_week_text(_WEEK_YAML)
    prev = parse_week_text(_WEEK_YAML.replace(_WEEK, "2026-W32"))
    both, _ = build_ramp_section(
        week=week, prev_week=prev, baselines={}, estimates=[],
        occurrences=_occurrences(), prev_occurrences=_occurrences(),
    )
    bike = next(s for s in both.sports if s.sport == "bike")
    assert bike.planned_minutes == pytest.approx(bike.prev_week_minutes)


# ── a swim commitment is on the flat rate (WORKLOG D146) ─────────────────────


def _pool(**expected):
    return _commitment(
        label="Pool with the club", sport="swim",
        recurrence={"days": ["tue", "thu"], "times_per_day": 1},
        expected={"duration_minutes": 45.0, **expected},
    )


@pytest.mark.parametrize("expected", [{"estimated_load": 17.0}, {"estimated_load": 0.0}, {}])
def test_a_swim_occurrence_projects_the_flat_rate_and_keeps_what_was_authored(expected):
    commitment = _pool(**expected)
    occurrences = _occurrences(commitment)
    assert [o.estimated_load for o in occurrences] == [swim_load(45 * 60.0)] * 2
    assert commitment.expected.estimated_load == expected.get("estimated_load")  # stored as authored
    forecast = _forecast(_MON, occurrences)
    assert forecast.weeks[0].commitment_tss == pytest.approx(2 * swim_load(45 * 60.0), abs=0.05)


def test_a_swim_commitment_with_no_file_still_contributes_zero():
    silent = _commitment(
        label="Swim with the kids", sport="swim", load_basis="none", match_rule=None,
        expected={"duration_minutes": 45.0},
    )
    assert {o.estimated_load for o in _occurrences(silent)} == {None}


def test_another_sports_commitment_keeps_the_authored_estimate():
    assert {o.estimated_load for o in _occurrences()} == {17.0}


def test_a_swim_commitments_line_shows_the_load_it_projects():
    assert f"~{swim_load(45 * 60.0):g} TSS/day" in briefing_line(_pool(estimated_load=17.0))
