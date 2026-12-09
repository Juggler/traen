"""The running spike by distance (WORKLOG D229, E-S210, the science pre-review's must 5 to 7 and 14).

Frandsen 2025 measured recorded distance; traen compares the farthest planned run's estimate
(``forecast.distance.estimate_distance``, unrounded) with the longest recorded distance of the 30
days before the week. The flag compares on :data:`constants.LONG_RUN_SPIKE_BASIS`, minutes until
``traen db spike-agreement`` measures otherwise; every message names its basis and prints the other
beside it, and the switch flips the flag in one line, so each test of the flag runs on both.
"""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from tests.traen.audit_yaml import endurance_session, week_before, week_yaml
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.baselines import DistanceReference, PlannedExposure, SportBaselines, compute_baselines
from traen.analytics.audit.common import session_minutes
from traen.analytics.audit.ramp import build_ramp_section
from traen.analytics.forecast.distance import DistanceEstimate
from traen.analytics.forecast.models import SessionEstimate
from traen.enums import SportType

#: The reference run of the 30 days: 100 min and 10.0 km, recorded on this day.
REF_DAY = dt.date(2026, 7, 1)
BASES = ("minutes", "distance")


def _week(*runs: tuple[str, float, str]):
    """Runs as (day, minutes, id) in 2026-W28 (Monday 2026-07-06)."""
    sessions = [endurance_session(sport="run", day=day, minutes=minutes, workout_type="long", sid=sid)
                for day, minutes, sid in runs]
    return parse_week_text(week_yaml("2026-W28", sessions))


def _base(*, km: float | None = 10.0, minutes: float | None = 100.0, **reference) -> dict[str, SportBaselines]:
    return {"run": SportBaselines(
        sport="run", weekly_avg_minutes_28d=240.0, weekly_avg_load_28d=240.0, longest_minutes_30d=minutes,
        weekly_minutes_52w=[],
        distance_30d=DistanceReference(km=km, day=REF_DAY if km is not None else None, **reference),
    )}


def _metres(km: float | None, *, missing: str | None = None) -> DistanceEstimate:
    if km is None:
        return DistanceEstimate(missing=missing)
    return DistanceEstimate(metres=km * 1000.0, rungs=("laps of its label",), window_days=90)


def _flags(week, distances: dict[str, DistanceEstimate | None], basis: str, base=None):
    estimates = [(s, SessionEstimate(sport=s.sport, title=s.title, tss=50.0)) for s in week.sessions]
    _, flags = build_ramp_section(
        week=week, prev_week=week_before(week), baselines=base if base is not None else _base(),
        estimates=estimates, run_distances=[(s, distances.get(s.id)) for s in week.sessions], spike_basis=basis,
    )
    return [f for f in flags if f.code == "LONG_RUN_SPIKE"]


def _one_run(minutes: float, km: float | None, basis: str, **kwargs):
    return _flags(_week(("sat", minutes, "s_dist000001")), {"s_dist000001": _metres(km, **kwargs)}, basis)


@pytest.mark.parametrize("basis", BASES)
def test_the_edges_on_the_flag_s_basis(basis):
    """1.10 is no flag, just past it the one warning tier up to and including 2.00, past 2.00 the very
    large one (E-S07): by distance against 10.0 km, unrounded (must 5: 11.001 km, shown as 11.0 km, flags
    and 11.00 does not), by minutes against 100 min; the other basis sits inside its band."""
    def flags(ratio: float):
        on_distance = basis == "distance"
        return _one_run(100.0 * (ratio if not on_distance else 1.0), 10.0 * (ratio if on_distance else 1.0), basis)

    assert flags(1.10) == []
    for ratio in (1.1001, 1.104, 2.00):
        (flag,) = flags(ratio)
        assert flag.severity == "warning" and "over 100 % above it" not in flag.message, ratio
    (severe,) = flags(2.0001)
    assert severe.severity == "warning" and "over 100 % above it" in severe.message


@pytest.mark.parametrize("basis", BASES)
def test_each_message_names_its_basis_and_prints_the_other_beside_it(basis):
    (flag,) = _one_run(150.0, 17.34, basis)
    if basis == "minutes":
        assert flag.message.startswith(
            "longest planned run 150 min (AUTHORED sessions only — a standing commitment is never the week's long "
            "run) is 1.50x the longest run in the last 30 days (100 min), by minutes; by distance, est. 17.3 km "
            "(2026-07-11, laps of its label) is 1.74x the 10.0 km recorded 2026-07-01, the longest of the 30 days "
            "to 2026-07-05. Frandsen 2025 measured recorded distance:")
        assert flag.message.endswith("Minutes are traen's proxy for it.")
    else:
        assert flag.message.startswith(
            "longest planned run by distance, est. 17.3 km on 2026-07-11 (laps of its label; AUTHORED sessions "
            "only — a standing commitment is never the week's long run), is 1.74x the longest run in the 30 days "
            "to 2026-07-05 (10.0 km, recorded 2026-07-01), by distance; by minutes, 150 against 100 min, 1.50x. "
            "Frandsen 2025 measured recorded distance:")
        assert flag.message.endswith("The planned distance is traen's estimate of it.")
    assert (flag.session_ids, flag.dates) == (["s_dist000001"], [dt.date(2026, 7, 11)])


@pytest.mark.parametrize("basis", BASES)
def test_the_farthest_estimate_is_read_when_the_longest_by_minutes_has_one(basis):
    """Must 6: the run with the longest estimate, not the run with the most minutes; one basis on both
    sides, so a faster, shorter run that goes farther is the one the distance reads."""
    week = _week(("thu", 120.0, "s_dist000001"), ("sat", 95.0, "s_dist000002"))
    (flag,) = _flags(week, {"s_dist000001": _metres(10.5), "s_dist000002": _metres(12.0)}, basis)
    if basis == "distance":
        assert "est. 12.0 km on 2026-07-11 (laps of its label;" in flag.message
        assert "is 1.20x the longest run in the 30 days to 2026-07-05 (10.0 km, recorded 2026-07-01)" in flag.message
        assert (flag.session_ids, flag.dates) == (["s_dist000002"], [dt.date(2026, 7, 11)])
    else:
        assert "(100 min), by minutes; by distance, est. 12.0 km (2026-07-11, laps of its label) is 1.20x " \
               "the 10.0 km recorded 2026-07-01, the longest of the 30 days to 2026-07-05." in flag.message
        assert (flag.session_ids, flag.dates) == (["s_dist000001"], [dt.date(2026, 7, 9)])


@pytest.mark.parametrize("longest_first", [True, False], ids=["longest first", "longest last"])
@pytest.mark.parametrize("estimated", ["longest", "shorter"])
def test_two_drafted_runs_on_one_date_each_keep_their_own_estimate(longest_first, estimated):
    """A drafted run has no id, so two on one date were told apart by (id, date) and one's estimate was read
    as the other's (the C1 code review's bug). Each estimate is matched to its own run: with the longest by
    minutes estimated, the distance reads it; with only the shorter estimated, it says which run has none."""
    runs = [("sat", 120.0, "s_dist000001"), ("sat", 40.0, "s_dist000002")]
    week = _week(*(runs if longest_first else runs[::-1]))
    week = week.model_copy(update={"sessions": [s.model_copy(update={"id": None}) for s in week.sessions]})
    has = 120.0 if estimated == "longest" else 40.0
    distances = [(s, _metres(9.0) if session_minutes(s) == has else _metres(None, missing="an open step"))
                 for s in week.sessions]
    ramp, _ = build_ramp_section(
        week=week, prev_week=week_before(week), baselines=_base(), run_distances=distances,
        estimates=[(s, SessionEstimate(sport=s.sport, title=s.title, tss=50.0)) for s in week.sessions],
    )
    spike = next(r for r in ramp.sports if r.sport == "run").spike_distance
    if estimated == "longest":
        assert (spike.planned.km, spike.planned.longest_by_minutes, spike.missing) == (9.0, True, None)
    else:
        assert (spike.planned, spike.missing) == (None, "no estimate for the 2026-07-11 run (an open step)")


@pytest.mark.parametrize("basis", BASES)
def test_no_estimate_for_the_longest_run_compares_minutes_and_says_why(basis):
    (flag,) = _one_run(150.0, None, basis, missing="too few laps")
    assert flag.message.startswith(
        "longest planned run 150 min (AUTHORED sessions only — a standing commitment is never the week's long "
        "run) is 1.50x the longest run in the last 30 days (100 min), by minutes")
    assert "by minutes; by distance, no estimate for the 2026-07-11 run (too few laps)." in flag.message
    assert flag.message.endswith("Minutes are traen's proxy for it.")


@pytest.mark.parametrize("basis", BASES)
def test_no_recorded_distance_in_the_30_days_compares_minutes(basis):
    week = _week(("sat", 150.0, "s_dist000001"))
    (flag,) = _flags(week, {"s_dist000001": _metres(15.0)}, basis, base=_base(km=None, without_distance=2))
    assert "by minutes; by distance, est. 15.0 km (2026-07-11, laps of its label); no run in the 30 days to " \
           "2026-07-05 recorded a distance (2 recordings with no distance)." in flag.message


@pytest.mark.parametrize("basis", BASES)
def test_no_estimate_and_no_recorded_distance_says_both(basis):
    (flag,) = _flags(_week(("sat", 150.0, "s_dist000001")), {"s_dist000001": _metres(None, missing="an open step")},
                     basis, base=_base(km=None))
    assert "by minutes; by distance, no estimate for the 2026-07-11 run (an open step); no run in the 30 days " \
           "to 2026-07-05 recorded a distance." in flag.message


def test_the_distance_message_names_its_window_and_counts_each_side_s_unread_sessions():
    """The science post-review's should 6: the reference window, and the window's recordings with no distance and
    planned runs with no estimate, each counted apart."""
    base = _base(without_distance=1, without_estimate=2)
    (flag,) = _flags(_week(("sat", 100.0, "s_dist000001")), {"s_dist000001": _metres(12.0)}, "distance", base=base)
    assert ("is 1.20x the longest run in the 30 days to 2026-07-05 (10.0 km, recorded 2026-07-01; 1 recording with "
            "no distance; 2 planned runs with no estimate), by distance") in flag.message
    (flag,) = _flags(_week(("sat", 150.0, "s_dist000001")), {"s_dist000001": _metres(12.0)}, "minutes", base=base)
    assert ("is 1.20x the 10.0 km recorded 2026-07-01, the longest of the 30 days to 2026-07-05 (1 recording with "
            "no distance, 2 planned runs with no estimate).") in flag.message


@pytest.mark.parametrize("basis", BASES)
def test_an_audit_handed_no_distances_compares_minutes_alone(basis):
    """A caller with no speed book reads no planned distance: the flag is by minutes on either basis, the
    same message, so the switch moves no message of such an audit."""
    week = _week(("sat", 150.0, "s_dist000001"))
    estimates = [(s, SessionEstimate(sport=s.sport, title=s.title, tss=50.0)) for s in week.sessions]
    _, flags = build_ramp_section(week=week, prev_week=week_before(week), baselines=_base(), estimates=estimates,
                                  spike_basis=basis)
    (flag,) = [f for f in flags if f.code == "LONG_RUN_SPIKE"]
    assert "is 1.50x the longest run in the last 30 days (100 min), by minutes. Frandsen" in flag.message


@pytest.mark.parametrize("basis", BASES)
def test_a_planned_reference_that_raises_the_run_is_said(basis):
    """E-S137 on distance: on a projected baseline the reference is a planned run's estimate; when the
    executed runs alone would flag and it does not, an info names the planned run the check depends on."""
    base = _base(km=16.0, minutes=160.0, planned=True, done_km=10.0, done_day=REF_DAY)
    base["run"] = base["run"].model_copy(update={
        "planned_days": 3, "longest_executed_minutes_30d": 100.0, "longest_planned_minutes_30d": 160.0,
        "longest_planned_day_30d": dt.date(2026, 7, 4)})
    week = _week(("sat", 150.0, "s_dist000001"))
    (flag,) = _flags(week, {"s_dist000001": _metres(15.0)}, basis, base=base)
    assert flag.severity == "info"
    if basis == "distance":
        assert flag.message == ("spike check depends on the planned 2026-07-01 run (est. 16.0 km) being done, by "
                                "distance.")
    else:
        assert flag.message == "spike check depends on the planned 2026-07-04 run (160 min) being done, by minutes."


def _run(day: dt.date, minutes: float, km: float | None):
    return SimpleNamespace(
        sport_type=SportType("run"), started_at=dt.datetime.combine(day, dt.time(8), tzinfo=dt.UTC),
        duration_minutes=minutes, load_score=float(minutes), distance_km=km, distance_meters=None,
    )


def test_the_reference_is_the_farthest_recorded_run_of_the_30_days():
    """One basis on each side (must 6): the farthest recording, not the run with the most minutes, as
    stored; a recording with no distance is counted; a run 31 days back is outside the window."""
    end = dt.date(2026, 7, 5)
    runs = [_run(end - dt.timedelta(days=30), 150, 20.0), _run(end - dt.timedelta(days=20), 100, 12.34),
            _run(end - dt.timedelta(days=10), 110, 11.0), _run(end - dt.timedelta(days=5), 60, None)]
    base = compute_baselines(runs, end_date=end, sports=["run"], zone=dt.UTC)["run"]
    day = end - dt.timedelta(days=20)
    assert base.longest_minutes_30d == 110
    assert base.distance_30d == DistanceReference(km=12.34, day=day, done_km=12.34, done_day=day, without_distance=1)


def test_a_projected_reference_holds_a_planned_run_s_estimate_with_the_recorded_one_beside_it():
    """E-S137 on distance: after today an authored run's estimate counts when farther, the executed
    longest kept beside it; a planned run with no estimate is counted on its own side, a commitment never
    read."""
    today, end = dt.date(2026, 7, 1), dt.date(2026, 7, 12)
    planned = [
        PlannedExposure(day=dt.date(2026, 7, 4), sport="run", minutes=90, load=90.0, authored=True, km=14.5),
        PlannedExposure(day=dt.date(2026, 7, 7), sport="run", minutes=40, load=40.0, authored=True),
        PlannedExposure(day=dt.date(2026, 7, 8), sport="run", minutes=200, load=99.0, authored=False, km=40.0),
    ]
    runs = [_run(dt.date(2026, 6, 20), 70, 11.0)]
    base = compute_baselines(runs, end_date=end, sports=["run"], zone=dt.UTC, today=today, planned=planned)["run"]
    assert base.distance_30d == DistanceReference(
        km=14.5, day=dt.date(2026, 7, 4), planned=True, done_km=11.0, done_day=dt.date(2026, 6, 20),
        without_estimate=1)
