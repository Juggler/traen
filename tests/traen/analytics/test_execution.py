"""Unit tests for the execution-report assembler helpers.

The full assembly path (the activities and the plan store → WeekExecutionReport) is covered
end-to-end by tests/traen/analytics/test_execution_report.py; these cover the pure helpers.
The status ladder has its own module, ``test_status_ladder.py``.
"""

from __future__ import annotations

import datetime

from traen.analytics.execution import (
    _bout_zone_label,
    _compose_scores,
    _duration_score,
    _executed_zone_minutes,
    _intensity_score_interval,
    _metric_delta,
    _pace_zone_minutes,
    _planned_intensity_label,
    _status_for,
    _steady_intensity_score,
    _structure_score,
    _zone_discipline_score,
)
from traen.db.models import ActivityResult
from traen.enums import SportType
from traen.plan.dates import iso_weeks_back
from traen.schemas.execution import BoutView, ExecutionStatus, SetView
from traen.schemas.interval_adherence import PlannedBout
from traen.transformers.histogram import compute_intensity_histogram
from traen.zone_defaults import RUN_HR_DEFAULTS, RUN_PACE_DEFAULTS


def _planned(*, percent: float | None, of: str | None, zone: str | None = None) -> PlannedBout:
    return PlannedBout(
        order=0, set_id=1, intent="work", name="rep", duration_seconds=300.0, distance_meters=None,
        intensity_zone=zone, intensity_percent=percent, intensity_of=of, rpe_min=None, rpe_max=None,
        cadence_min=None, cadence_max=None, recovery_seconds_after=None, recovery_style=None,
    )


def test_bout_zone_label_reads_the_zone_set_of_the_anchor_the_bout_names():
    """Audit 2.8, the plan_compare zone table. 85 % of ``lthr_run`` is Z2 of the
    run HR zones; it used to be resolved on the sport's primary threshold — 85 %
    of threshold speed — and then compared, as an absolute m/s, against zone
    bounds that are fractions, which landed every percent bout in the open-topped
    top zone."""
    zone_sets = {("run", "heart_rate"): RUN_HR_DEFAULTS, ("run", "pace"): RUN_PACE_DEFAULTS}
    metrics = {"lthr_run": 165.0, "threshold_speed": 4.0}
    assert _bout_zone_label(_planned(percent=85, of="lthr_run"), metrics, zone_sets) == "Z2"
    assert _bout_zone_label(_planned(percent=100, of="threshold_pace"), metrics, zone_sets) == "Z4"
    # An explicit zone is passed through untouched.
    assert _bout_zone_label(_planned(percent=None, of=None, zone="z3"), metrics, zone_sets) == "Z3"
    # The athlete lacks the named anchor: no label, never one off another anchor.
    assert _bout_zone_label(_planned(percent=85, of="lthr_run"), {"threshold_speed": 4.0}, zone_sets) is None
    # No zone set for the anchor: no label.
    assert _bout_zone_label(_planned(percent=85, of="lthr_run"), metrics, {}) is None


def test_iso_weeks_back_simple():
    assert iso_weeks_back("2026-W24", 3) == ["2026-W22", "2026-W23", "2026-W24"]


def test_iso_weeks_back_year_boundary():
    # 2026-W01 starts Mon 2025-12-29; the week before is 2025-W52.
    assert iso_weeks_back("2026-W01", 2) == ["2025-W52", "2026-W01"]


def test_metric_delta_both_sides():
    d = _metric_delta("duration_min", 55.0, 58.0)
    assert d.delta == 3.0
    assert d.delta_pct == 5.5


def test_metric_delta_one_sided():
    d = _metric_delta("load", None, 80.0)
    assert d.planned is None and d.actual == 80.0
    assert d.delta is None and d.delta_pct is None


def test_status_for():
    as_of = datetime.date(2026, 6, 10)
    assert _status_for(datetime.date(2026, 6, 8), True, as_of) is ExecutionStatus.COMPLETED
    assert _status_for(datetime.date(2026, 6, 8), False, as_of) is ExecutionStatus.MISSED
    assert _status_for(datetime.date(2026, 6, 10), False, as_of) is ExecutionStatus.TODAY
    assert _status_for(datetime.date(2026, 6, 12), False, as_of) is ExecutionStatus.PLANNED


def test_duration_score_ramp():
    assert _duration_score(60, 60) == 100.0
    assert _duration_score(60, 66) == 100.0  # +10% — inside tolerance
    assert _duration_score(60, 30) == 0.0  # −50% — floor
    assert _duration_score(60, 78) == 50.0  # +30% — midpoint of the 10→50 ramp
    assert _duration_score(None, 60) is None
    assert _duration_score(60, None) is None


def test_the_composite_reads_the_comparators_credit_model():
    """Intensity and structure take the comparator's own credits (``adherence``), on 0-100: one
    source, so the session's composite never drifts from the score its comparison states (A-10)."""
    import traen.analytics.adherence as adherence
    import traen.analytics.execution as execution

    for name in ("BOUT_CREDIT_ON_TARGET", "BOUT_CREDIT_DEVIATING", "EXTRA_REP_PENALTY", "EXTRA_REP_PENALTY_CAP"):
        assert getattr(execution, name) is getattr(adherence, name)
    bouts = [BoutView(order=1, outcome="on_target"), BoutView(order=2, outcome="over")]
    assert _intensity_score_interval(bouts) == 100 * (adherence.BOUT_CREDIT_ON_TARGET
                                                      + adherence.BOUT_CREDIT_DEVIATING) / 2
    sets = [SetView(planned_count=6, missed_count=1, extra_count=2)]
    assert _structure_score(sets) == round(100 * 5 / 6 - 2 * adherence.EXTRA_REP_PENALTY, 1)
    sets = [SetView(planned_count=6, extra_count=9)]
    assert _structure_score(sets) == 100 - adherence.EXTRA_REP_PENALTY_CAP


def test_compose_scores_renormalises_weights():
    s = _compose_scores(100.0, 80.0, None, {"duration": 0.3, "intensity": 0.5, "structure": 0.2})
    # structure unavailable → 0.3/0.5 renormalise to 0.375/0.625.
    assert s.weights == {"duration": 0.375, "intensity": 0.625}
    assert s.composite == 87.5
    assert _compose_scores(None, None, None, {"duration": 1.0}) is None


def test_zone_discipline_prefix_match():
    # Dominant planned zone Z5 covers a Z5a/Z5b HR split; a high target stays two-sided.
    planned = {"Z5": 20.0}
    actual = {"Z5A": 10.0, "Z5B": 5.0, "Z3": 5.0}
    assert _zone_discipline_score(planned, actual).score == 75.0
    assert _zone_discipline_score(planned, actual, ("run", "heart_rate")) == (75.0, 0.0, 5.0)
    assert _zone_discipline_score({}, actual) is None
    assert _zone_discipline_score(planned, {}) is None


def test_an_easy_target_is_scored_one_sided():
    """D246 (E-S240, Seiler 2007): a steady target in the low domain reads the share at or below the target
    zone's top, time below it no miss; the minutes above and below sit beside the score."""
    run_hr = ("run", "heart_rate")
    # All of a Z2 run in Z1 is on target.
    assert _zone_discipline_score({"Z2": 60.0}, {"Z1": 60.0}, run_hr) == (100.0, 0.0, 60.0)
    # 20 % above the Z2 top scores 80, those minutes named.
    assert _zone_discipline_score({"Z2": 50.0}, {"Z1": 10.0, "Z2": 30.0, "Z3": 8.0, "Z4": 2.0}, run_hr) == (
        80.0, 10.0, 10.0)
    # The swim's own low zone, by its names.
    assert _zone_discipline_score({"ENDURANCE": 30.0}, {"RECOVERY": 10.0, "ENDURANCE": 20.0},
                                  ("swim", "pace")).score == 100.0


def test_a_mid_target_stays_two_sided():
    """D246: a Z3 target is the share in Z3; time below it is a miss, as time above it is."""
    result = _zone_discipline_score({"Z3": 40.0}, {"Z2": 10.0, "Z3": 30.0, "Z4": 10.0}, ("run", "heart_rate"))
    assert result == (60.0, 10.0, 10.0)


def test_a_sub_zone_target_scores_as_its_zone():
    """VERIFICATION 5: a ``Z2-high`` target labelled ``Z2-HIGH`` never met the executed ``Z2`` and scored 0.0.
    It is labelled by its base zone, so the planned and executed rows meet and the run scores as a Z2 run."""
    bout = _planned(percent=None, of="lthr_run", zone="Z2-high")
    assert _bout_zone_label(bout, {}, {}) == "Z2"
    planned = {("run", "heart_rate", _bout_zone_label(bout, {}, {})): 45.0}
    actual = {("run", "heart_rate", "Z1"): 5.0, ("run", "heart_rate", "Z2"): 40.0}
    assert _steady_intensity_score(planned, actual) == (100.0, 0.0, 5.0)


def test_planned_intensity_label():
    assert _planned_intensity_label({"intensity_percent": 100.0, "intensity_of": "threshold_pace"}) == (
        "100% of threshold_pace"
    )
    assert _planned_intensity_label({"intensity_zone": "z4"}) == "z4"
    assert _planned_intensity_label({}) is None
    assert _planned_intensity_label(None) is None


def test_an_offset_bout_is_labelled_in_the_swim_pace_zones():
    """W3d: a swim offset resolves against CSS (1:40 + 5 s = 0.952 of CSS: the
    default swim set's Threshold band); without CSS it gets no label."""

    from traen.zone_defaults import SWIM_PACE_DEFAULTS

    bout = _planned(percent=None, of="css").model_copy(update={"intensity_offset": "+5s/100m"})
    zone_sets = {("swim", "pace"): SWIM_PACE_DEFAULTS}
    assert _bout_zone_label(bout, {"css": 1.0}, zone_sets) == "THRESHOLD"
    assert _bout_zone_label(bout, {"css": None}, zone_sets) is None


def test_planned_intensity_label_names_an_offset():
    assert _planned_intensity_label({"intensity_offset": "+5s/100m", "intensity_of": "css"}) == "+5s/100m of css"


def test_a_runs_speed_histogram_reads_in_its_pace_zones():
    """The transform's speed histogram, each bin at its midpoint, on the pace zones' fractions
    of a 4.0 m/s threshold speed: standing seconds (below the 1.0 m/s floor) are Z1, a sprint
    above the 6.5 m/s ceiling the top zone, and a bin no reader can place costs only itself."""
    histogram = compute_intensity_histogram([0.0] * 60 + [3.28] * 2700 + [7.0] * 30, metric="speed")
    assert set(histogram["bins"]) == {"<1.0", "3.2", ">6.5"}
    histogram["bins"]["not-a-speed"] = 600
    assert _pace_zone_minutes(histogram, 4.0, RUN_PACE_DEFAULTS) == {"Z1": 1.0, "Z2": 45.0, "Z5C": 0.5}
    assert _pace_zone_minutes(histogram, None, RUN_PACE_DEFAULTS) is None
    assert _pace_zone_minutes({"metric": "power", "bins": {"200": 60}}, 4.0, RUN_PACE_DEFAULTS) is None


def test_an_activity_is_read_only_in_a_zone_system_it_can_be_read_in():
    """BH-25: a ride's power zones, an activity's HR zones, a run's pace off its speed
    histogram; never another sport's system, and never a swim's pace."""
    ride = ActivityResult(sport_type=SportType.BIKE, zone_distribution={"Z2": 30.0},
                          power_zone_distribution={"Z3": 30.0})
    assert _executed_zone_minutes(ride, ("bike", "power"), {}, {}) == {"Z3": 30.0}
    assert _executed_zone_minutes(ride, ("bike", "heart_rate"), {}, {}) == {"Z2": 30.0}
    assert _executed_zone_minutes(ride, ("run", "heart_rate"), {}, {}) is None
    unpowered = ActivityResult(sport_type=SportType.BIKE, zone_distribution={"Z2": 30.0})
    assert _executed_zone_minutes(unpowered, ("bike", "power"), {}, {}) is None
    run = ActivityResult(sport_type=SportType.RUN, zone_distribution={"Z1": 45.0},
                         intensity_histogram=compute_intensity_histogram([3.28] * 2700, metric="speed"))
    zone_sets = {("run", "pace"): RUN_PACE_DEFAULTS}
    assert _executed_zone_minutes(run, ("run", "pace"), {"threshold_speed": 4.0}, zone_sets) == {"Z2": 45.0}
    assert _executed_zone_minutes(run, ("run", "pace"), {}, zone_sets) is None
    # Its strap measured 28 of 60 minutes (D309): 28 min in Z2 is no run cut short. 50 of them are the run's.
    strap = {"measured_s": 1680, "timer_s": 3600, "avg": 140, "max": 150, "speed_ratio": 1.0}
    part = ActivityResult(sport_type=SportType.RUN, zone_distribution={"Z2": 28.0}, strap_hr=strap)
    assert _executed_zone_minutes(part, ("run", "heart_rate"), {}, {}) is None
    most = ActivityResult(sport_type=SportType.RUN, zone_distribution={"Z2": 50.0}, avg_hr=140,
                          strap_hr=strap | {"measured_s": 3000})
    assert _executed_zone_minutes(most, ("run", "heart_rate"), {}, {}) == {"Z2": 50.0}
    swim = ActivityResult(sport_type=SportType.SWIM, zone_distribution={"Z1": 30.0})
    assert _executed_zone_minutes(swim, ("swim", "pace"), {"css": 1.25}, {}) is None
