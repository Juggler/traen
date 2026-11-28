"""Session stimulus W3b (decision D3): executed run load is pace-first, HR second.

Planned run load is pace-based IF² (the forecast); executed run load used to be HR-based
first and pace only as the fallback, so ``plan_compare``'s run load delta compared a
predicted external load with an observed internal one (problem P6b). Under D3 the run
branch takes grade-adjusted pace first (rTSS, the order TrainingPeaks applies: power,
then pace, then HR), trail runs included, and the HR-based figure is kept beside it as
``hr_load_score``, the session's internal load. Their gap is read by
``load_basis.run_load_gap``, never averaged away.
"""

from __future__ import annotations

import pytest

from tests.traen.transformers.fit_factory import make_bike_fit_data, make_run_fit_data
from traen.enums import LoadBasis, SportType
from traen.transformers.garmin import (
    TRAIL_RUN_TYPE_KEYS,
    GarminTransformer,
    _compute_hr_load_score,
    is_trail_run,
    summary_hr_load_score,
)
from traen.tss import DURATION_FALLBACK_TSS_PER_HOUR

METRICS = {"lthr_run": 170, "resting_hr": 50, "threshold_speed": 3.5}


@pytest.fixture
def transformer():
    return GarminTransformer()


def _run_raw(type_key: str = "running", **extra) -> dict:
    return {
        "activityType": {"typeKey": type_key},
        "startTimeGMT": "2026-03-19T06:00:00.0",
        "duration": 3600.0,
        "distance": 10000.0,
        **extra,
    }


def _summary_hr_load(avg_hr: float, duration_s: float = 3600.0) -> float:
    """The summary path's single-value HR load: the average HR held over the clock
    (today's LTHR variant: these metrics carry no observed HRmax)."""
    return summary_hr_load_score(avg_hr, 170, 50, duration_s)


# ── the stream path ──────────────────────────────────────────────────────────


def test_stream_run_with_hr_and_a_threshold_pace_scores_pace_first(transformer):
    """HR stream, LTHR and a threshold pace all present: the load is the pace figure,
    and the HR figure stands beside it as the internal load."""
    fit = make_run_fit_data(duration_s=3600, distance_m=10000.0, avg_hr=150)
    result = transformer.transform(_run_raw(), METRICS, fit_data=fit)

    assert result.load_basis == LoadBasis.PACE
    assert result.load_score == pytest.approx((2.78 / 3.5) ** 2 * 100, abs=0.2)  # the stream's mean speed
    assert result.hr_load_score == _compute_hr_load_score([r.hr for r in fit.records], 170, 50)
    assert result.hr_load_score != result.load_score


def test_stream_run_reads_grade_adjusted_speed_first(transformer):
    fit = make_run_fit_data(duration_s=3600, distance_m=10000.0, avg_hr=150)
    result = transformer.transform(_run_raw(avgGradeAdjustedSpeed=3.2), METRICS, fit_data=fit)

    assert result.load_basis == LoadBasis.PACE
    assert result.load_score == pytest.approx((3.2 / 3.5) ** 2 * 100, abs=0.1)


def test_stream_run_without_a_threshold_pace_falls_to_hr(transformer):
    """HR is second: with no threshold pace the HR figure scores the run, and it is
    also the internal load (one instrument, so there is no gap to read)."""
    fit = make_run_fit_data(duration_s=3600, distance_m=10000.0, avg_hr=150)
    result = transformer.transform(_run_raw(), {"lthr_run": 170, "resting_hr": 50}, fit_data=fit)

    assert result.load_basis == LoadBasis.HR
    assert result.load_score == result.hr_load_score
    assert result.load_score == _compute_hr_load_score([r.hr for r in fit.records], 170, 50)


def test_stream_run_with_neither_anchor_keeps_the_flat_fallback(transformer):
    fit = make_run_fit_data(duration_s=3600, distance_m=10000.0, avg_hr=150)
    result = transformer.transform(_run_raw(), {"resting_hr": 50}, fit_data=fit)

    assert result.load_basis == LoadBasis.DURATION
    assert result.load_score == pytest.approx(DURATION_FALLBACK_TSS_PER_HOUR[SportType.RUN], abs=0.1)
    assert result.hr_load_score is None


# ── the summary path ─────────────────────────────────────────────────────────


def test_summary_run_with_hr_and_a_threshold_pace_scores_pace_first(transformer):
    result = transformer.transform(_run_raw(averageHR=150.0), METRICS, fit_data=None)

    assert result.load_basis == LoadBasis.PACE
    assert result.load_score == pytest.approx((1000 / 360 / 3.5) ** 2 * 100, abs=0.2)  # 6:00/km
    assert result.hr_load_score == pytest.approx(_summary_hr_load(150.0), abs=0.1)


def test_summary_run_without_a_threshold_pace_falls_to_hr(transformer):
    result = transformer.transform(_run_raw(averageHR=150.0), {"lthr_run": 170, "resting_hr": 50}, fit_data=None)

    assert result.load_basis == LoadBasis.HR
    assert result.load_score == result.hr_load_score
    assert result.load_score == pytest.approx(_summary_hr_load(150.0), abs=0.1)


def test_summary_run_without_hr_has_no_internal_load(transformer):
    result = transformer.transform(_run_raw(), METRICS, fit_data=None)

    assert result.load_basis == LoadBasis.PACE
    assert result.hr_load_score is None


# ── trail runs ───────────────────────────────────────────────────────────────


def test_trail_runs_are_scored_by_grade_adjusted_pace_as_well(transformer):
    """D3: pace-first for every run. A trail run's load is inaccurate on any
    instrument, and the owner accepted that."""
    assert "trail_running" in TRAIL_RUN_TYPE_KEYS
    raw = _run_raw("trail_running", averageHR=160.0, avgGradeAdjustedSpeed=3.0)
    summary = transformer.transform(raw, METRICS, fit_data=None)
    stream = transformer.transform(raw, METRICS, fit_data=make_run_fit_data(avg_hr=160))

    for result in (summary, stream):
        assert result.sport_type == SportType.RUN
        assert result.load_basis == LoadBasis.PACE
        assert result.load_score == pytest.approx((3.0 / 3.5) ** 2 * 100, abs=0.1)
        assert result.hr_load_score is not None


@pytest.mark.parametrize(
    "type_key, trail",
    [("trail_running", True), ("running", False), ("treadmill_running", False), ("cycling", False)],
)
def test_is_trail_run_reads_the_garmin_type_key(type_key, trail):
    assert is_trail_run({"activityType": {"typeKey": type_key}}) is trail


def test_is_trail_run_is_false_for_a_payload_without_a_type():
    assert is_trail_run({}) is False
    assert is_trail_run(None) is False


# ── other sports are untouched ───────────────────────────────────────────────


def test_bike_keeps_its_ladder_and_carries_no_separate_internal_load(transformer):
    """W3b touches runs only: a ride without power is still scored on HR, and no ride
    carries a second figure."""
    raw = {
        "activityType": {"typeKey": "cycling"},
        "startTimeGMT": "2026-03-19T07:00:00.0",
        "duration": 3600.0,
        "distance": 30000.0,
        "averageHR": 140.0,
    }
    hr = transformer.transform(raw, {"lthr_bike": 165, "resting_hr": 50}, fit_data=None)
    power = transformer.transform(
        raw | {"avgPower": 200.0}, {"ftp": 250}, fit_data=make_bike_fit_data(avg_power=200, duration_s=3600)
    )
    assert hr.load_basis == LoadBasis.HR
    assert power.load_basis == LoadBasis.POWER
    assert hr.hr_load_score is None
    assert power.hr_load_score is None
