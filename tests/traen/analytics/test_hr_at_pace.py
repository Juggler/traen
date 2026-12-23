"""The easy runs' heart rate at pace (WORKLOG D235, E-S219): each run's HR less k times its speed, k from the
pipeline's LTHR and threshold speed and the 28-night median resting HR, the newest 21 days' median of it against
the 56 days' before, each side's medians beside it, and no figure where a side is short or no k stands. The runs are
picked by speed ratio, minutes, place, terrain, sensor and flag; a reference run on a recorded ill day is left out.
The science post-review's tests (2026-12-10). Made-up data only.
"""

from __future__ import annotations

import datetime as dt
import statistics
import uuid

import pytest

from tests.traen.activity_fixtures import add_activity
from tests.traen.candidate_fixtures import add_candidate
from tests.traen.plan_items.seed import seed_item
from tests.traen.plan_items.test_illness_days import _illness
from tests.traen.wellness_fixtures import add_garmin_day
from traen.analytics.efficiency import EfficiencySummary
from traen.analytics.hr_at_pace import (
    CURRENT_DAYS,
    DEFINITION,
    MIN_MINUTES,
    NO_SLOPE,
    REFERENCE_DAYS,
    SPEED_BAND,
    STANDING_ABOVE_RESTING,
    EasyRunSide,
    HrAtPace,
    easy_ratio,
    hr_at_pace_from_rows,
    hr_at_pace_text,
    read_hr_at_pace,
    slope_k,
)
from traen.db.context import use_athlete
from traen.db.models import ATHLETE_FLAGGED, ActivityResult, AnchorId, AnchorSport
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.db.tenancy import provision_user
from traen.enums import HrSource, SportType
from traen.plan import items_read

AS_OF = dt.date(2026, 12, 9)
THRESHOLD = 4.0  # m/s: a ratio times 4 is a speed a float holds exactly at the band's ends
LTHR = 160.0
RESTING = 34.0  # the HR standing 60: k = (160 - 60) / 4 = 25 bpm per m/s
K = 25.0
SECONDS = 2500
OUTDOORS = ("garmin", "running", True)


def _run(ratio: float, hr: float, *, minutes: float = 40, sport: SportType = SportType.RUN, **kw) -> ActivityResult:
    """A run at ``ratio`` of :data:`THRESHOLD` over :data:`SECONDS` of moving time, its average HR ``hr``."""
    fields = dict(raw_activity_id=uuid.uuid4(), sport_type=sport, duration_minutes=minutes, avg_hr=hr,
                  moving_duration_s=SECONDS, distance_km=ratio * THRESHOLD * SECONDS / 1000, generated_by="test")
    return ActivityResult(**(fields | kw))


def _on_line(ratio: float, shift: float = 0.0, **kw) -> ActivityResult:
    """A run whose HR sits on the anchors' line, 60 + 25 bpm per m/s, ``shift`` above it."""
    return _run(ratio, 60 + K * ratio * THRESHOLD + shift, **kw)


def _reading(current, reference, *, provenance=None, reports=None, lthr=LTHR, resting=RESTING) -> HrAtPace:
    rows = [*current, *reference]
    return hr_at_pace_from_rows(
        current, reference, as_of=AS_OF, threshold_speed=THRESHOLD, lthr=lthr, resting_hr=resting,
        provenance=provenance if provenance is not None else {a.raw_activity_id: OUTDOORS for a in rows},
        reports=reports or {})


REFERENCE = [_on_line(r) for r in (0.725, 0.75, 0.8, 0.85, 0.875)]


# --- k and the figure ---------------------------------------------------------


def test_k_runs_from_the_hr_standing_to_the_lthr_over_the_threshold_speed():
    """k = (LTHR - (resting HR + 26)) / threshold speed: 25.3 bpm per m/s on an LTHR of 171, a 28-night median of
    46.5 and 3.9 m/s; the sources' k on their own terms (HRmax and peak speed) is the same function."""
    assert STANDING_ABOVE_RESTING == 26
    assert round(slope_k(171, 46.5, 3.9), 1) == 25.3
    assert slope_k(LTHR, RESTING, THRESHOLD) == K
    assert slope_k(190, 50, 5.0) == pytest.approx((190 - 76) / 5.0)


def test_the_figure_is_minus_k_times_the_published_index_change():
    """Vesterinen 2014's index, as Nuuttila 2021 gives it: S_avg - (HR_avg - HR_standing) / k, HR_standing the
    resting HR + 26. On the same k, each run's HR - k v is HR_standing - k x its index, so the figure is -k times
    the change in the median index: the index in bpm."""
    current = [_on_line(0.75, 3), _on_line(0.8, 5), _on_line(0.85, -1)]
    reference = [_on_line(0.725, 2), _on_line(0.8, -2), _on_line(0.875, 0), _on_line(0.75, 1)]
    standing = RESTING + STANDING_ABOVE_RESTING

    def index(a: ActivityResult) -> float:
        speed = a.distance_km * 1000 / a.moving_duration_s
        return speed - (a.avg_hr - standing) / K

    change = statistics.median(map(index, current)) - statistics.median(map(index, reference))
    reading = _reading(current, reference)
    assert reading.k == K
    assert reading.bpm == pytest.approx(-K * change)
    assert reading.bpm == pytest.approx(3 - 0.5)


def test_runs_four_bpm_above_the_anchors_line_print_plus_four():
    """The reference on 60 + 25 bpm per m/s, the newest three 4 bpm above it at their own speeds: +4, whatever their
    pace."""
    reading = _reading([_on_line(r, 4) for r in (0.75, 0.8, 0.85)], REFERENCE)
    assert reading.k == pytest.approx(K)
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

    assert ratio(current[0]) / ratio(REFERENCE[2]) == pytest.approx(0.954, abs=0.005)
    assert hr_at_pace_text(reading).startswith("easy runs HR at pace 0 bpm, 21d (3) vs 56d before (5)")
    assert "pace 0.72 vs 0.80" in hr_at_pace_text(reading)


def test_a_long_runs_drift_the_fitted_line_took_up_reads_zero_on_k():
    """The duration confound (the post-review's must 1): HR = the anchors' line + 0.1 bpm a minute of drift, the
    reference's slow runs its long ones (0.70 at 90 min to 0.85 at 30), the newest three at 0.85 for 60 min, the
    reference's median minutes. A line fitted to the reference took the drift for speed, 10 bpm per m/s too flat,
    and read +3; on k the figure is 0, and the minutes beside it are 60 against 60."""

    def drifting(ratio: float, minutes: float) -> ActivityResult:
        return _on_line(ratio, 0.1 * minutes, minutes=minutes)

    reference = [drifting(r, m) for r, m in ((0.70, 90), (0.75, 70), (0.80, 50), (0.85, 30))]
    current = [drifting(0.85, 60) for _ in range(3)]

    def fitted_figure() -> float:
        """The fitted slope's figure as built before the post-review: the median of the current runs' HR less a
        least-squares line of HR on speed through the reference."""
        points = [(a.distance_km * 1000 / SECONDS, a.avg_hr) for a in reference]
        mean_v, mean_hr = statistics.fmean(v for v, _ in points), statistics.fmean(hr for _, hr in points)
        slope = (sum((v - mean_v) * (hr - mean_hr) for v, hr in points)
                 / sum((v - mean_v) ** 2 for v, _ in points))
        assert slope == pytest.approx(K - 10)
        return statistics.median(a.avg_hr - (mean_hr + slope * (a.distance_km * 1000 / SECONDS - mean_v))
                                 for a in current)

    assert fitted_figure() == pytest.approx(3)
    reading = _reading(current, reference)
    assert reading.bpm == pytest.approx(0, abs=0.5)
    assert (reading.current.minutes, reading.reference.minutes) == (60, 60)


def test_the_figure_is_the_difference_of_the_medians_not_of_the_means():
    reading = _reading([_on_line(0.75, -3), _on_line(0.8, -3), _on_line(0.85, 30)],
                       [_on_line(0.75, 0), _on_line(0.8, 0), _on_line(0.85, -20)])
    assert reading.bpm == pytest.approx(-3)
    assert hr_at_pace_text(reading).startswith("easy runs HR at pace -3 bpm,")


# --- no figure ------------------------------------------------------------------


@pytest.mark.parametrize(("now", "before"), [(2, 5), (3, 2), (0, 0)])
def test_fewer_than_three_runs_a_side_print_no_figure(now, before):
    reading = _reading([_on_line(0.8, 4) for _ in range(now)], REFERENCE[:before])
    assert reading.bpm is None and reading.k == K
    assert hr_at_pace_text(reading) == f"easy runs HR at pace none, 21d ({now}) vs 56d before ({before})"


@pytest.mark.parametrize(("lthr", "resting", "why"), [
    (None, RESTING, "no LTHR"), (LTHR, None, "no resting HR"), (None, None, "no LTHR"),
], ids=["no-lthr", "no-resting-hr", "neither"])
def test_no_lthr_or_no_resting_hr_prints_no_figure_and_says_why(lthr, resting, why):
    """No k, no figure: the line says which anchor is missing, the runs beside it."""
    reading = _reading([_on_line(r, 4) for r in (0.75, 0.8, 0.85)], REFERENCE, lthr=lthr, resting=resting)
    assert (reading.k, reading.bpm, reading.missing) == (None, None, why)
    assert hr_at_pace_text(reading) == f"easy runs HR at pace none: {why}, 21d (3) vs 56d before (5)"


@pytest.mark.parametrize("lthr", [60.0, 52.0], ids=["k-zero", "k-below-zero"])
def test_an_lthr_at_or_below_the_hr_standing_is_no_k_and_says_why(lthr):
    """A low provisional LTHR beside a high resting HR: (60 - 60) / 4 = 0 and (52 - 60) / 4 = -2 bpm per m/s, on
    which the line would read HR falling with speed. No k, no figure, and the line says why (the code review's
    nit 7, 2026-12-10)."""
    reading = _reading([_on_line(r, 4) for r in (0.75, 0.8, 0.85)], REFERENCE, lthr=lthr)
    assert (reading.k, reading.bpm, reading.missing) == (None, None, NO_SLOPE)
    assert hr_at_pace_text(reading) == ("easy runs HR at pace none: LTHR <= resting HR + 26, 21d (3) vs 56d before "
                                        "(5)")
    assert NO_SLOPE in DEFINITION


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
    ("manual", None, False), None, ("garmin", "running", False), ("garmin", None, False),
], ids=["treadmill", "indoor", "virtual", "self-report", "unknown", "no-position-fix", "unknown-type-no-fix"])
def test_a_run_not_recorded_outdoors_is_out(provenance):
    assert easy_ratio(_run(0.8, 140), THRESHOLD, provenance) is None


def test_a_trail_run_is_not_an_easy_run_and_moves_no_figure():
    """Garmin's ``trail_running``: the ground, not the effort, sets its speed (Nuuttila 2021 left trail runs out).
    Three trail runs 15 bpm above the line among three on the road leave the figure at 0."""
    trail = ("garmin", "trail_running", True)
    assert easy_ratio(_run(0.8, 140), THRESHOLD, trail) is None
    road = [_on_line(r) for r in (0.75, 0.8, 0.85)]
    hills = [_on_line(r, 15) for r in (0.75, 0.8, 0.85)]
    provenance = {a.raw_activity_id: OUTDOORS for a in (*road, *REFERENCE)} | {a.raw_activity_id: trail for a in hills}
    reading = _reading([*road, *hills], REFERENCE, provenance=provenance)
    assert (reading.current.runs, reading.bpm) == (3, pytest.approx(0, abs=1e-9))


def test_a_run_without_a_position_fix_is_out_and_moves_no_figure():
    """A generic ``running`` run with GPS off, a treadmill run not typed so among them: its speed is the
    accelerometer's estimate, as an indoor run's is (the code review's finding 2, 2026-12-10). Three such runs 15
    bpm above the line among three located ones leave the figure at 0; a located run of an unknown type stays."""
    unlocated = ("garmin", "running", False)
    assert easy_ratio(_run(0.8, 140), THRESHOLD, ("garmin", None, True)) == pytest.approx(0.8)
    located = [_on_line(r) for r in (0.75, 0.8, 0.85)]
    belt = [_on_line(r, 15) for r in (0.75, 0.8, 0.85)]
    provenance = ({a.raw_activity_id: OUTDOORS for a in (*located, *REFERENCE)}
                  | {a.raw_activity_id: unlocated for a in belt})
    reading = _reading([*located, *belt], REFERENCE, provenance=provenance)
    assert (reading.current.runs, reading.bpm) == (3, pytest.approx(0, abs=1e-9))
    assert "outdoor with GPS" in DEFINITION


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


def _strap(measured_s: int = 2100, speed_ratio: float = 1.0) -> dict:
    return {"measured_s": measured_s, "timer_s": SECONDS, "avg": 140, "max": 150, "speed_ratio": speed_ratio}


def test_a_run_its_strap_measured_most_of_is_read_at_the_speed_of_those_seconds():
    """A slow start lost to a dry strap: the run's own speed is under the one its heart rate goes with (E-S287)."""
    run = _run(0.78, 60 + K * 0.8 * THRESHOLD, strap_hr=_strap(speed_ratio=0.8 / 0.78))
    reference = [_on_line(r, strap_hr=_strap()) for r in (0.75, 0.8, 0.85)]
    assert _reading([run] * 3, reference).bpm == pytest.approx(0, abs=0.01)


def test_runs_read_by_what_the_strap_measured_are_never_set_against_the_others():
    """The older runs count a dry strap's low start, 3 bpm down in their average: no change in the athlete."""
    now, before = ([_on_line(r, strap_hr=_strap()) for r in (0.75, 0.8, 0.85)] for _ in range(2))
    older = [_on_line(r, -3) for r in (0.725, 0.75, 0.8, 0.85, 0.875)]
    reading = _reading([*now, _on_line(0.8, -3)], [*before, *older])
    assert (reading.current.runs, reading.reference.runs, reading.bpm) == (3, 3, pytest.approx(0, abs=1e-9))
    assert _reading(now, older).bpm is None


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


# --- what the line says it is ------------------------------------------------------------


def test_both_definitions_say_a_block_not_absorbed_and_neither_says_fatigue():
    """HR at pace and EF move opposite ways (must 2): higher HR at a pace, or a lower EF, can be heat, illness, a
    break or a block not absorbed; the other way fitness, or overload in trained athletes. Neither says fatigue."""
    ef_definition = EfficiencySummary().agent_view()["definitions"]["efficiency_factor"]
    assert ("Higher can be heat, illness, a break or a block not absorbed; lower can be fitness, or overload in "
            "trained athletes") in DEFINITION
    assert "a block not absorbed" in ef_definition
    assert "fatigue" not in DEFINITION.lower() and "fatigue" not in ef_definition.lower()
    assert "the threshold_pace in force on the reading's last day, for both sides" in DEFINITION
    assert "slope not positive" not in DEFINITION


# --- the reading on the store --------------------------------------------------------


SUBJECT = "hr-at-pace@example.invalid"


@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


def _day(back: int) -> dt.date:
    return AS_OF - dt.timedelta(days=back)


def _store_run(s, back: int, ratio: float, shift: float = 0.0, **kw) -> None:
    """A run ``back`` days before :data:`AS_OF` whose HR is the anchors' line's at ``ratio``, ``shift`` above it
    (ratios whose line lands on a whole beat)."""
    add_activity(s, dt.datetime.combine(_day(back), dt.time(7), tzinfo=dt.UTC), minutes=40,
                 raw_data={"activityType": {"typeKey": "running"}, "startLatitude": 60.1},
                 moving_duration_s=SECONDS, distance_km=ratio * THRESHOLD * SECONDS / 1000,
                 avg_hr=round(60 + K * ratio * THRESHOLD + shift), **kw)


def _anchors(s, *, lthr: float | None = LTHR, nights=range(1, 63), resting=lambda back: RESTING) -> None:
    """The threshold speed and the LTHR as candidates the pipeline selects, and a resting HR on each of ``nights``
    (days back)."""
    add_candidate(s, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, THRESHOLD, "m/s", dt.date(2026, 9, 1))
    if lthr is not None:
        add_candidate(s, AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, lthr, "bpm", dt.date(2026, 9, 1))
    for back in nights:
        add_garmin_day(s, _day(back), resting_hr=resting(back))


def test_the_store_reads_21_days_against_the_56_before_on_the_pipelines_anchors(athlete):
    """The current side's first day is 20 days back, the reference's last 21 and its first 76; a run 77 days back
    is in neither. The LTHR and threshold speed are the transform's set's (candidates the pipeline selects), the
    resting HR the 28 nights' median: k = 25."""
    assert (CURRENT_DAYS, REFERENCE_DAYS) == (21, 56)
    with use_athlete(athlete), open_session() as s:
        _anchors(s)
        for back, ratio in ((76, 0.72), (60, 0.8), (40, 0.85), (21, 0.87)):
            _store_run(s, back, ratio)
        _store_run(s, 77, 0.8, 30)
        for back, ratio in ((20, 0.75), (10, 0.8), (0, 0.85)):
            _store_run(s, back, ratio, 3)
        _store_run(s, 5, 0.8, 3, sport=SportType.BIKE)
        s.commit()
    with use_athlete(athlete), open_session() as s:
        reading = read_hr_at_pace(s, as_of=AS_OF)
    assert (reading.current.runs, reading.reference.runs) == (3, 4)
    assert reading.k == pytest.approx(K)
    assert hr_at_pace_text(reading).startswith("easy runs HR at pace +3 bpm, 21d (3) vs 56d before (4)")


def test_k_on_the_store_is_25_3_from_an_lthr_of_171_and_a_median_of_46_5(athlete):
    """The wellness view's 28 nights before the day (``chronic_median``), 46 and 47 in turn: 46.5; the HR standing
    72.5; (171 - 72.5) / 3.9 = 25.3."""
    with use_athlete(athlete), open_session() as s:
        add_candidate(s, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 3.9, "m/s", dt.date(2026, 9, 1))
        add_candidate(s, AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, 171.0, "bpm", dt.date(2026, 9, 1))
        for back in range(1, 29):
            add_garmin_day(s, _day(back), resting_hr=46 + back % 2)
        add_garmin_day(s, AS_OF, resting_hr=80)  # the day itself is not in its 28 nights
        s.commit()
        reading = read_hr_at_pace(s, as_of=AS_OF)
    assert round(reading.k, 1) == 25.3 and reading.missing is None


@pytest.mark.parametrize(("lthr", "nights", "why"), [
    (None, range(1, 29), "no LTHR"), (LTHR, range(1, 14), "no resting HR"),
], ids=["no-lthr", "thirteen-nights"])
def test_the_store_says_which_anchor_is_missing(athlete, lthr, nights, why):
    """No LTHR in the transform's set, or fewer resting-HR nights than the view's band needs (14): no k."""
    with use_athlete(athlete), open_session() as s:
        _anchors(s, lthr=lthr, nights=nights)
        for back in (60, 40, 30, 20, 10, 1):
            _store_run(s, back, 0.8)
        s.commit()
        reading = read_hr_at_pace(s, as_of=AS_OF)
    assert hr_at_pace_text(reading) == f"easy runs HR at pace none: {why}, 21d (3) vs 56d before (3)"


def test_with_no_threshold_speed_the_store_reads_none(athlete):
    with use_athlete(athlete), open_session() as s:
        for back in (40, 30, 25, 10, 5, 1):
            _store_run(s, back, 0.8)
        s.commit()
        assert read_hr_at_pace(s, as_of=AS_OF) is None


# An illness from 30 days back to 10: the reference run 25 days back lies inside it, and 19 of the 28 nights before
# the day, their resting HR 50 against 34 outside it. Every run at 0.80, so k does not move the figure.
_ILL_FROM, _ILL_TO = 30, 10
_REFERENCE_SHIFTS = ((60, 0), (50, 2), (40, 4))
_CURRENT_SHIFTS = ((15, 5), (5, 5), (0, 5))


def _ill_store(athlete, *, ill_run: bool) -> None:
    with use_athlete(athlete), open_session() as s:
        _anchors(s, resting=lambda back: 50 if _ILL_TO <= back <= _ILL_FROM else RESTING)
        seed_item(s, "i_illhrpace001", _illness("resolved", _day(_ILL_FROM), _day(_ILL_TO)))
        for back, shift in (*_REFERENCE_SHIFTS, *_CURRENT_SHIFTS):
            _store_run(s, back, 0.8, shift)
        if ill_run:
            _store_run(s, 25, 0.8, 30)
        s.commit()


def _read(athlete) -> HrAtPace:
    with use_athlete(athlete), open_session() as s:
        return read_hr_at_pace(s, as_of=AS_OF)


def test_a_reference_run_on_a_recorded_ill_day_is_left_out_and_moves_no_figure(athlete):
    """The reference's median is 2 bpm above the line (0, 2, 4); the ill run 30 above would make it 3. Left out,
    the figure reads what it reads without that run, +3, and the resting-HR median reaches past the ill nights:
    k = 25."""
    _ill_store(athlete, ill_run=True)
    reading = _read(athlete)
    assert (reading.current.runs, reading.reference.runs) == (3, 3)
    assert reading.bpm == pytest.approx(3) and reading.k == pytest.approx(K)


def test_a_reference_without_the_ill_run_reads_the_same(athlete):
    _ill_store(athlete, ill_run=False)
    reading = _read(athlete)
    assert (reading.reference.runs, reading.bpm) == (3, pytest.approx(3))


def test_a_role_that_cannot_read_the_plan_store_keeps_every_run_and_night(athlete, monkeypatch):
    """The read-only role reads no illness (``items_readable``): the ill run stays in the reference, which moves its
    median to 3 and the figure to +2, and the median resting HR counts the ill nights, 50 of 19 of the 28: k =
    (160 - 76) / 4 = 21. Nothing else says so here; the tools that read illness say it was not read."""
    _ill_store(athlete, ill_run=True)
    monkeypatch.setattr(items_read, "items_readable", lambda session: False)
    reading = _read(athlete)
    assert (reading.reference.runs, reading.bpm) == (4, pytest.approx(2))
    assert reading.k == pytest.approx(21)


# --- the band's attribution ------------------------------------------------------------


def test_the_overview_reads_friels_z2_and_the_easy_runs_reach_traens_floor_below_it():
    """The overview's run EF reads Friel's run-pace Z2, 0.78-0.88, the EF trend's window (should 4, WORKLOG D235);
    the easy runs' band runs on below it to traen's 0.70, which k takes the pace mix out of."""
    from traen.analytics.efficiency import _AEROBIC_IR_WINDOW
    from traen.analytics.overview.prepare import _EF_RUN_BAND
    from traen.transformers.domain_classifier import RATIO_BASIS_SPEED
    from traen.zone_defaults import RUN_PACE_DEFAULTS

    z2 = next(z for z in RUN_PACE_DEFAULTS if z["name"] == "Z2")
    assert _EF_RUN_BAND == _AEROBIC_IR_WINDOW[RATIO_BASIS_SPEED] == (z2["lower"], z2["upper"]) == (0.78, 0.88)
    assert SPEED_BAND[1] == z2["upper"] and SPEED_BAND[0] < z2["lower"]
