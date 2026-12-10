"""The easy runs' heart rate at pace (WORKLOG D235, E-S219): a line of average HR on average speed fitted over the
56 days before the newest 21, the newest runs' median HR above or below it in bpm, each side's medians beside it,
and no figure where a side is short or the slope is not positive. The runs are picked by speed ratio, minutes,
place, sensor and flag; the threshold speed is the pipeline's. Made-up data only.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest

from tests.traen.activity_fixtures import add_activity
from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.hr_at_pace import (
    CURRENT_DAYS,
    MIN_MINUTES,
    REFERENCE_DAYS,
    SPEED_BAND,
    EasyRunSide,
    HrAtPace,
    easy_ratio,
    hr_at_pace_from_rows,
    hr_at_pace_text,
    read_hr_at_pace,
)
from traen.db.context import use_athlete
from traen.db.models import ATHLETE_FLAGGED, ActivityResult, AnchorId, AnchorSport
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.db.tenancy import provision_user
from traen.enums import HrSource, SportType

AS_OF = dt.date(2026, 12, 9)
THRESHOLD = 4.0  # m/s: a ratio times 4 is a speed a float holds exactly at the band's ends
SECONDS = 2500
OUTDOORS = ("garmin", "running", True)


def _run(ratio: float, hr: float, *, minutes: float = 40, sport: SportType = SportType.RUN, **kw) -> ActivityResult:
    """A run at ``ratio`` of :data:`THRESHOLD` over :data:`SECONDS` of moving time, its average HR ``hr``."""
    fields = dict(raw_activity_id=uuid.uuid4(), sport_type=sport, duration_minutes=minutes, avg_hr=hr,
                  moving_duration_s=SECONDS, distance_km=ratio * THRESHOLD * SECONDS / 1000, generated_by="test")
    return ActivityResult(**(fields | kw))


def _on_line(ratio: float, shift: float = 0.0, **kw) -> ActivityResult:
    """A run whose HR sits on 60 + 20 bpm per m/s, ``shift`` above it."""
    return _run(ratio, 60 + 20 * ratio * THRESHOLD + shift, **kw)


def _reading(current, reference, *, provenance=None, reports=None) -> HrAtPace:
    rows = [*current, *reference]
    return hr_at_pace_from_rows(
        current, reference, as_of=AS_OF, threshold_speed=THRESHOLD,
        provenance=provenance if provenance is not None else {a.raw_activity_id: OUTDOORS for a in rows},
        reports=reports or {})


REFERENCE = [_on_line(r) for r in (0.725, 0.75, 0.8, 0.85, 0.875)]


# --- the fit and the figure ---------------------------------------------------


def test_runs_four_bpm_above_a_known_line_print_plus_four():
    """The reference on 60 + 20 bpm per m/s, the newest three 4 bpm above it at their own speeds: the line's
    slope, and +4, whatever their pace."""
    reading = _reading([_on_line(r, 4) for r in (0.75, 0.8, 0.85)], REFERENCE)
    assert reading.slope == pytest.approx(20)
    assert reading.bpm == pytest.approx(4)
    assert hr_at_pace_text(reading) == (
        "easy runs HR at pace +4 bpm, 21d (3) vs 56d before (5); RPE/feel -/- vs -/-; pace 0.80 vs 0.80; 40 vs 40 min")


def test_a_slower_mix_on_the_same_line_reads_zero_where_the_speed_hr_ratio_falls():
    """Fitness unchanged on the linear model, the newest runs all at 0.72 where the reference spread to 0.875:
    their speed/HR ratio is 5 % below the reference's median run's, the pace mix and no fitness; the figure reads 0
    and the pace medians say what moved (E-S219)."""
    current = [_on_line(0.72) for _ in range(3)]
    reading = _reading(current, REFERENCE)
    assert reading.bpm == pytest.approx(0, abs=1e-9)

    def ratio(a):
        return a.distance_km * 1000 / SECONDS / a.avg_hr

    assert ratio(current[0]) / ratio(REFERENCE[2]) == pytest.approx(0.95, abs=0.005)
    assert hr_at_pace_text(reading).startswith("easy runs HR at pace 0 bpm, 21d (3) vs 56d before (5)")
    assert "pace 0.72 vs 0.80" in hr_at_pace_text(reading)


def test_the_figure_is_the_median_of_the_residuals_not_their_mean():
    reading = _reading([_on_line(0.75, -3), _on_line(0.8, -3), _on_line(0.85, 30)], REFERENCE)
    assert reading.bpm == pytest.approx(-3)
    assert hr_at_pace_text(reading).startswith("easy runs HR at pace -3 bpm,")


# --- no figure ------------------------------------------------------------------


@pytest.mark.parametrize(("now", "before"), [(2, 5), (3, 2), (0, 0)])
def test_fewer_than_three_runs_a_side_print_no_figure(now, before):
    reading = _reading([_on_line(0.8, 4) for _ in range(now)], REFERENCE[:before])
    assert reading.bpm is None
    assert hr_at_pace_text(reading) == f"easy runs HR at pace none, 21d ({now}) vs 56d before ({before})"


@pytest.mark.parametrize("hr_per_mps", [-10, 0], ids=["falling", "flat"])
def test_a_slope_not_positive_prints_no_figure_and_says_so(hr_per_mps):
    reference = [_run(r, 140 + hr_per_mps * r * THRESHOLD) for r in (0.725, 0.8, 0.875)]
    reading = _reading([_on_line(0.8) for _ in range(3)], reference)
    assert reading.slope == pytest.approx(hr_per_mps)
    assert reading.bpm is None
    assert hr_at_pace_text(reading) == "easy runs HR at pace none (slope not positive), 21d (3) vs 56d before (3)"


def test_reference_runs_all_at_one_speed_fit_no_line():
    """Three runs at one speed, their HR apart: no line, where a float mean a rounding off their speed fitted one
    to the rounding."""
    reading = _reading([_on_line(0.8) for _ in range(3)], [_on_line(0.8, shift) for shift in (-2, 0, 2)])
    assert (reading.slope, reading.bpm) == (None, None)
    assert "(slope not positive)" in hr_at_pace_text(reading)


def test_no_threshold_speed_says_so():
    assert hr_at_pace_text(None) == "easy runs HR at pace none: no threshold pace"


# --- which runs ------------------------------------------------------------------


@pytest.mark.parametrize(("ratio", "easy"), [(0.70, True), (0.88, True), (0.69, False), (0.89, False)])
def test_the_speed_band_holds_both_its_ends(ratio, easy):
    assert SPEED_BAND == (0.70, 0.88)
    got = easy_ratio(_run(ratio, 140), THRESHOLD, OUTDOORS)
    assert (got == pytest.approx(ratio)) if easy else got is None


@pytest.mark.parametrize(("minutes", "easy"), [(MIN_MINUTES - 1, False), (MIN_MINUTES, True)])
def test_a_run_shorter_than_thirty_minutes_is_out(minutes, easy):
    assert (easy_ratio(_run(0.8, 140, minutes=minutes), THRESHOLD, OUTDOORS) is not None) is easy


@pytest.mark.parametrize("provenance", [
    ("garmin", "treadmill_running", False), ("garmin", "indoor_running", False), ("garmin", "virtual_run", True),
    ("manual", None, False), None,
], ids=["treadmill", "indoor", "virtual", "self-report", "unknown"])
def test_a_run_not_recorded_outdoors_is_out(provenance):
    assert easy_ratio(_run(0.8, 140), THRESHOLD, provenance) is None


def test_a_run_outdoors_without_a_position_fix_stays():
    assert easy_ratio(_run(0.8, 140), THRESHOLD, ("garmin", "running", False)) == pytest.approx(0.8)


@pytest.mark.parametrize("source", [HrSource.PAIRED_SENSOR, HrSource.UNKNOWN, None])
def test_a_paired_or_unknown_sensor_stays(source):
    assert easy_ratio(_run(0.8, 140, hr_source=source), THRESHOLD, OUTDOORS) == pytest.approx(0.8)


def test_a_run_on_the_wrist_sensor_is_out_and_moves_no_figure():
    """Its error in activity is about 10 bpm and leans high (E-S62): three such runs 12 bpm high among three on a
    strap leave the figure at 0."""
    strap = [_on_line(r) for r in (0.75, 0.8, 0.85)]
    wrist = [_on_line(r, 12, hr_source=HrSource.WRIST_OPTICAL) for r in (0.75, 0.8, 0.85)]
    assert easy_ratio(wrist[0], THRESHOLD, OUTDOORS) is None
    reading = _reading([*strap, *wrist], REFERENCE)
    assert (reading.current.runs, reading.bpm) == (3, pytest.approx(0, abs=1e-9))


@pytest.mark.parametrize("change", [
    {"anomalies": [ATHLETE_FLAGGED]}, {"avg_hr": None}, {"distance_km": None}, {"sport": SportType.BIKE},
], ids=["flagged", "no-hr", "no-distance", "a-ride"])
def test_a_flagged_run_one_without_hr_or_speed_and_a_ride_are_out(change):
    assert easy_ratio(_run(0.8, 140, **change), THRESHOLD, OUTDOORS) is None


# --- the medians beside it ---------------------------------------------------------


def test_each_side_carries_its_runs_rpe_feel_pace_and_minutes():
    """The RPE and feel resolve as everywhere (``resolve_effort``): the record over the watch, the feel back on 1-5;
    a run with neither is in the count and the pace and minutes, not in the ratings."""
    current = [_on_line(0.75, 2, minutes=36, workout_rpe=30, feel=100),
               _on_line(0.8, 2, minutes=32, workout_rpe=30, feel=75),
               _on_line(0.85, 2, minutes=45)]
    reports = {current[0].raw_activity_id: SessionReport(session_rpe=6, feel=1)}
    reading = _reading(current, REFERENCE, reports=reports)
    assert reading.current == EasyRunSide(runs=3, rpe=4.5, feel=2.5, ratio=pytest.approx(0.8), minutes=36)
    assert reading.reference == EasyRunSide(runs=5, rpe=None, feel=None, ratio=pytest.approx(0.8), minutes=40)
    assert hr_at_pace_text(reading) == (
        "easy runs HR at pace +2 bpm, 21d (3) vs 56d before (5); RPE/feel 4.5/2.5 vs -/-; pace 0.80 vs 0.80; "
        "36 vs 40 min")


def test_a_median_between_two_ratings_prints_its_tenth():
    current = [_on_line(r, 1, workout_rpe=rpe, feel=feel) for r, rpe, feel in ((0.75, 20, 25), (0.8, 30, 50))]
    reading = _reading([*current, _on_line(0.85, 1)], REFERENCE)
    assert "RPE/feel 2.5/2.5 vs -/-" in hr_at_pace_text(reading)


# --- the reading on the store --------------------------------------------------------


SUBJECT = "hr-at-pace@example.invalid"


@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


def _store_run(s, back: int, ratio: float, shift: float = 0.0, **kw) -> None:
    day = AS_OF - dt.timedelta(days=back)
    add_activity(s, dt.datetime.combine(day, dt.time(7), tzinfo=dt.UTC), minutes=40,
                 raw_data={"activityType": {"typeKey": "running"}, "startLatitude": 60.1},
                 moving_duration_s=SECONDS, distance_km=ratio * THRESHOLD * SECONDS / 1000,
                 avg_hr=round(60 + 20 * ratio * THRESHOLD + shift), **kw)


def test_the_store_reads_21_days_against_the_56_before_on_the_pipelines_threshold(athlete):
    """The current side's first day is 20 days back, the reference's last 21 and its first 76; a run 77 days back
    is in neither. The threshold speed is the transform's set's (a candidate the pipeline selects)."""
    assert (CURRENT_DAYS, REFERENCE_DAYS) == (21, 56)
    with use_athlete(athlete), open_session() as s:
        add_candidate(s, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, THRESHOLD, "m/s", dt.date(2026, 9, 1))
        for back, ratio in ((76, 0.725), (60, 0.8), (40, 0.85), (21, 0.875)):
            _store_run(s, back, ratio)
        _store_run(s, 77, 0.8, 30)
        for back, ratio in ((20, 0.75), (10, 0.8), (0, 0.85)):
            _store_run(s, back, ratio, 3)
        _store_run(s, 5, 0.8, 3, sport=SportType.BIKE)
        s.commit()
    with use_athlete(athlete), open_session() as s:
        reading = read_hr_at_pace(s, as_of=AS_OF)
    assert (reading.current.runs, reading.reference.runs) == (3, 4)
    assert reading.slope == pytest.approx(20, abs=0.5)
    assert hr_at_pace_text(reading).startswith("easy runs HR at pace +3 bpm, 21d (3) vs 56d before (4)")


def test_with_no_threshold_speed_the_store_reads_none(athlete):
    with use_athlete(athlete), open_session() as s:
        for back in (40, 30, 25, 10, 5, 1):
            _store_run(s, back, 0.8)
        s.commit()
        assert read_hr_at_pace(s, as_of=AS_OF) is None


# --- the band's attribution ------------------------------------------------------------


def test_the_band_is_friels_z2_above_and_traens_own_floor_below_and_the_overview_reads_it():
    """The overview's run EF used to call 0.70-0.88 Friel's easy zones (WORKLOG D235): Friel's run-pace Z2 is its
    upper part, 0.78-0.88, which the EF trend reads; 0.70 is traen's floor. One band, defined once."""
    from traen.analytics.efficiency import _AEROBIC_IR_WINDOW
    from traen.analytics.overview.prepare import _EF_RUN_BAND
    from traen.transformers.domain_classifier import RATIO_BASIS_SPEED
    from traen.zone_defaults import RUN_PACE_DEFAULTS

    z2 = next(z for z in RUN_PACE_DEFAULTS if z["name"] == "Z2")
    assert _EF_RUN_BAND is SPEED_BAND
    assert SPEED_BAND[1] == z2["upper"] and SPEED_BAND[0] < z2["lower"]
    assert _AEROBIC_IR_WINDOW[RATIO_BASIS_SPEED] == (z2["lower"], z2["upper"])
