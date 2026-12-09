"""The run calibration (WORKLOG D230, E-S211; the science pre-review's must 9): recorded ÷ planned load over the
runs an activity matched, printed from five pairs, the pairs only runs done inside rule 0's minutes band on a
measured or stated recorded load, both sides' bases counted. Made-up runs."""

from __future__ import annotations

import datetime as dt

from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_seed import seed_week
from traen.analytics.load_calibration import MIN_PAIRS, RunCalibration, calibration_of, run_load_calibration
from traen.coach.dose import calibration_text
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.session import open_session
from traen.enums import LoadBasis, SportType

TODAY = dt.date(2026, 12, 9)


def test_below_five_pairs_nothing_is_printed():
    assert MIN_PAIRS == 5
    assert calibration_of([(40.0, 50.0, "hr", "rpe")] * 4) is None


def test_the_median_its_quartiles_and_both_sides_bases():
    pairs = [(40.0, 50.0, "hr", "rpe"), (43.5, 50.0, "hr", "rpe"), (47.5, 50.0, "pace", "rpe"),
             (45.0, 50.0, "pace", "pace"), (41.0, 50.0, "hr", "rpe")]
    calibration = calibration_of(pairs)
    assert calibration == RunCalibration(n=5, median=0.87, q1=0.82, q3=0.9, recorded_bases={"hr": 3, "pace": 2},
                                         planned_bases={"rpe": 4, "pace": 1})
    # Recorded ÷ planned: under 1 is a recording below its forecast.
    assert calibration_text(calibration) == (
        "recorded run load median 0.87 of planned over 60 days (n 5, IQR 0.82-0.90; recorded on hr 3, pace 2; "
        "planned on rpe 4, pace 1)")


def _seed(valid: int) -> None:
    """``valid`` 50-minute runs done as planned on heart rate in the 60 days, and beside them a run cut to
    35 minutes (outside rule 0's band), one on the duration fallback, one on the frozen plan estimate and
    one before the 60 days: none of those four pairs."""
    days = [TODAY - dt.timedelta(days=n) for n in range(2, 2 + valid)]
    others = {TODAY - dt.timedelta(days=back): (minutes, basis) for back, minutes, basis in (
        (20, 35, LoadBasis.HR), (21, 50, LoadBasis.DURATION), (22, 50, LoadBasis.PLANNED), (70, 50, LoadBasis.HR))}
    runs = {day: (50, LoadBasis.HR) for day in days} | others
    weeks: dict[str, list] = {}
    for day in runs:
        iso = f"{day.isocalendar().year}-W{day.isocalendar().week:02d}"
        weeks.setdefault(iso, []).append(endurance_session(
            sport="run", day=day.strftime("%a").lower(), minutes=50, workout_type="easy",
            sid=f"s_cal{day.strftime('%m%d')}000"))
    for iso, sessions in weeks.items():
        seed_week(week_yaml(iso, sessions))
    with open_session() as s:
        for day, (minutes, basis) in runs.items():
            add_activity(s, dt.datetime.combine(day, dt.time(7), tzinfo=dt.UTC), sport=SportType.RUN, minutes=minutes,
                         key=f"cal-{day.isoformat()}", load_basis=basis, load_score=40.0,
                         planned_session_id=f"s_cal{day.strftime('%m%d')}000")


def test_only_runs_done_as_planned_on_a_measured_load_pair():
    with use_athlete(DEFAULT_ATHLETE_ID):
        _seed(5)
        with open_session() as s:
            calibration = run_load_calibration(s, today=TODAY)
    assert calibration is not None
    assert (calibration.n, calibration.recorded_bases) == (5, {"hr": 5})
    assert sum(calibration.planned_bases.values()) == 5


def test_four_measured_pairs_print_nothing_whatever_else_was_run():
    with use_athlete(DEFAULT_ATHLETE_ID):
        _seed(4)
        with open_session() as s:
            assert run_load_calibration(s, today=TODAY) is None
