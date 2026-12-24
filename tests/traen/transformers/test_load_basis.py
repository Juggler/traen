"""``load_basis`` — every load branch names the model it took (audit §2.4), a swim
names ``duration`` on every path (its rule: ``tests/traen/test_swim_load.py``), and
the pace-based run branch reads grade-adjusted speed when Garmin sent one (§2.15).

The transformer paths are exercised directly: the stream path is the one every
FIT-bearing run and ride takes.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.transformers.fit_factory import make_bike_fit_data, make_run_fit_data
from traen.enums import LoadBasis, SportType
from traen.schemas.manual_activity import ManualActivityLog
from traen.schemas.swim_report import SwimReport, SwimSet
from traen.swim_load import SWIM_TSS_PER_HOUR
from traen.transformers.garmin import GarminTransformer
from traen.transformers.manual import DEFAULT_TSS_PER_HOUR, LOAD_BASIS_FOR_RUNG, ManualTransformer
from traen.tss import DURATION_FALLBACK_TSS_PER_HOUR


@pytest.fixture
def transformer():
    return GarminTransformer()


def _run_raw(**extra) -> dict:
    return {
        "activityType": {"typeKey": "running"},
        "startTimeGMT": "2026-03-19T06:00:00.0",
        "duration": 3600.0,
        "distance": 10000.0,
        **extra,
    }


# ── the swim is in neither fallback table ────────────────────────────────────


def test_no_fallback_table_holds_a_second_swim_rate():
    """A swim's one rate is ``swim_load.SWIM_TSS_PER_HOUR``; the land sports' fallbacks stand."""
    assert SportType.SWIM not in DURATION_FALLBACK_TSS_PER_HOUR
    assert SportType.SWIM not in DEFAULT_TSS_PER_HOUR
    assert DURATION_FALLBACK_TSS_PER_HOUR[SportType.RUN] == pytest.approx(51.8, abs=0.05)
    assert DURATION_FALLBACK_TSS_PER_HOUR[SportType.BIKE] == pytest.approx(42.25, abs=0.05)
    assert DEFAULT_TSS_PER_HOUR[SportType.RUN] == DEFAULT_TSS_PER_HOUR[SportType.BIKE] == 35.0


# ── §2.15 grade-adjusted speed on the pace-based run branch ──────────────────


def test_summary_run_pace_load_uses_grade_adjusted_speed_when_present(transformer):
    """No HR, a threshold pace, and Garmin's avgGradeAdjustedSpeed: the load reads
    the grade-adjusted figure (basis stays pace); the whole-session intensity
    ratio keeps reading raw average speed, as §2.7 defined it."""
    metrics = {"threshold_speed": 3.5}
    with_gas = transformer.transform(_run_raw(avgGradeAdjustedSpeed=3.2), metrics, fit_data=None)
    without = transformer.transform(_run_raw(), metrics, fit_data=None)

    assert with_gas.load_basis == LoadBasis.PACE
    assert with_gas.load_score == pytest.approx((3.2 / 3.5) ** 2 * 100, abs=0.1)  # 83.6
    assert without.load_basis == LoadBasis.PACE
    assert without.load_score == pytest.approx((1000 / 360 / 3.5) ** 2 * 100, abs=0.2)  # 63.0 off 6:00/km
    assert with_gas.load_score > without.load_score
    assert with_gas.intensity_ratio == without.intensity_ratio
    assert with_gas.avg_grade_adjusted_speed_ms == 3.2


def test_stream_run_pace_load_uses_grade_adjusted_speed_when_present(transformer):
    fit = make_run_fit_data(duration_s=3600, distance_m=10000.0, avg_hr=145)
    normalized = {
        "activity_type": SportType.RUN,
        "duration_minutes": 60,
        "avg_hr": None,
        "distance_km": 10.0,
        "avg_pace": "6:00",
        "avg_grade_adjusted_speed_ms": 3.2,
        "conditions": None,
    }
    computed = transformer.compute(normalized, {"threshold_speed": 3.5}, fit)  # no LTHR → pace branch

    assert computed["load_basis"] == LoadBasis.PACE
    assert computed["load_score"] == pytest.approx((3.2 / 3.5) ** 2 * 100, abs=0.1)
    assert computed["intensity_ratio"] == pytest.approx(2.78 / 3.5, abs=0.01)  # raw stream speed


def test_grade_adjusted_pace_scores_a_run_first_even_with_hr(transformer):
    """D3 (session stimulus W3b): pace first, HR second; the HR figure stays beside it."""
    result = transformer.transform(
        _run_raw(averageHR=150.0, avgGradeAdjustedSpeed=3.2),
        {"lthr_run": 172, "resting_hr": 48, "threshold_speed": 3.5},
        fit_data=None,
    )
    assert result.load_basis == LoadBasis.PACE
    assert result.load_score == pytest.approx((3.2 / 3.5) ** 2 * 100, abs=0.1)
    assert result.hr_load_score is not None


def test_grade_adjusted_speed_of_zero_is_not_a_speed(transformer):
    result = transformer.transform(_run_raw(avgGradeAdjustedSpeed=0.0), {"threshold_speed": 3.5}, fit_data=None)
    assert result.load_basis == LoadBasis.PACE
    assert result.load_score == pytest.approx((1000 / 360 / 3.5) ** 2 * 100, abs=0.2)


# ── the remaining Garmin branches name their basis ───────────────────────────


def test_bike_power_load_is_basis_power_on_both_paths(transformer):
    raw = {
        "activityType": {"typeKey": "cycling"},
        "startTimeGMT": "2026-03-19T07:00:00.0",
        "duration": 3600.0,
        "distance": 30000.0,
        "avgPower": 200.0,
    }
    summary = transformer.transform(raw, {"ftp": 250}, fit_data=None)
    stream = transformer.transform(raw, {"ftp": 250}, fit_data=make_bike_fit_data(avg_power=200, duration_s=3600))
    assert summary.load_basis == LoadBasis.POWER
    assert stream.load_basis == LoadBasis.POWER


def test_bike_without_ftp_falls_to_hr_then_duration(transformer):
    raw = {
        "activityType": {"typeKey": "cycling"},
        "startTimeGMT": "2026-03-19T07:00:00.0",
        "duration": 3600.0,
        "distance": 30000.0,
        "averageHR": 140.0,
    }
    hr = transformer.transform(raw, {"lthr_bike": 165, "resting_hr": 50}, fit_data=None)
    flat = transformer.transform(raw, {}, fit_data=None)
    assert hr.load_basis == LoadBasis.HR
    assert flat.load_basis == LoadBasis.DURATION


# ── the manual ladder maps onto the same vocabulary ──────────────────────────


def _log(**over) -> dict:
    base = dict(
        sport="other", title="Paddle match", date=dt.date(2026, 7, 9).isoformat(),
        duration_minutes=60, source="chat",
    )
    base.update(over)
    return ManualActivityLog.model_validate(base).model_dump(mode="json")


def test_every_manual_rung_has_a_column_basis():
    assert set(LOAD_BASIS_FOR_RUNG) == {
        "explicit", "swim_report", "swim_totals", "planned_session", "rpe", "sport_default",
    }


@pytest.mark.parametrize(
    "payload, basis",
    [
        (_log(), LoadBasis.DURATION),  # sport default: the flat per-hour constant
        (_log(rpe=5), LoadBasis.RPE),
        (_log(load_score=50.0), LoadBasis.EXPLICIT),
        (_log(load_score=40.0, load_basis="planned_session"), LoadBasis.PLANNED),
    ],
)
def test_manual_transformer_writes_the_mapped_basis(payload, basis):
    result = ManualTransformer().transform(payload)
    assert result.load_basis == basis
    assert result.data_tier == "manual"


def test_a_swims_stored_rung_names_still_validate_and_map_to_the_flat_basis():
    """Payloads written before the flat rule hold these names; they stay as they are."""
    for rung in ("swim_report", "swim_totals"):
        assert LOAD_BASIS_FOR_RUNG[rung] == LoadBasis.DURATION
        assert ManualActivityLog.model_validate(_log(sport="swim", load_score=30.0, load_basis=rung))


@pytest.mark.parametrize(
    "fields",
    [
        dict(),
        dict(rpe=5),
        dict(distance_km=3.0),
        dict(distance_km=3.0, rpe=8),
        dict(distance_km=3.0, load_score=20.0),
        dict(distance_km=3.0, load_score=20.0, load_basis="planned_session"),
    ],
)
def test_a_logged_swim_is_on_the_duration_basis_whatever_it_states(fields):
    result = ManualTransformer().transform(_log(sport="swim", title="Pool swim", **fields))
    assert (result.load_score, result.load_basis) == (SWIM_TSS_PER_HOUR, LoadBasis.DURATION)


def test_manual_swim_report_is_a_duration_basis():
    report = SwimReport(
        text="10x100 on 2:00 holding 1:30",
        pool_length_m=25,
        total_minutes=30,
        css_seconds_per_100m=100.0,
        sets=[
            SwimSet(
                order=1, label="10x100", intent="work", reps=10,
                rep_distance_m=100, rep_seconds=90, send_off_seconds=120,
                stated=["rep_distance_m", "rep_seconds", "send_off_seconds"],
            )
        ],
    )
    payload = _log(sport="swim", title="Main set", duration_minutes=30, swim_report=report.model_dump(mode="json"))
    result = ManualTransformer().transform(payload)
    assert (result.load_score, result.load_basis) == (round(0.5 * SWIM_TSS_PER_HOUR, 1), LoadBasis.DURATION)
    assert result.splits and result.interval_analysis  # the report still draws the laps and sets


# ── a past ride on its settled power curve (D311) ────────────────────────────


def _bike_raw(**extra) -> dict:
    return {"activityType": {"typeKey": "cycling"}, "startTimeGMT": "2026-03-19T08:00:00.0", "duration": 3600.0,
            "distance": 30000.0, "averageHR": 140, "avgPower": 200, "normPower": 200, **extra}


#: What the load alone may change.
_LOAD = {"load_score", "load_basis", "hr_load_model"}


@pytest.mark.parametrize("fit", [None, make_bike_fit_data(duration_s=3600, avg_power=200, power_variance=0)])
@pytest.mark.parametrize("known", [{}, {"ftp": 250}, {"lthr_bike": 165, "hr_max_bike": 185, "resting_hr": 50}])
def test_a_settled_ride_moves_its_load_and_nothing_else(transformer, fit, known):
    """One hour at the settled FTP is 100, whatever scored it before; the label, the zones and the ratio stay the
    day's own threshold's."""
    before = transformer.transform(_bike_raw(), known, fit_data=fit)
    settled = transformer.transform(_bike_raw(), known | {"curve_ftp": 200.0}, fit_data=fit)
    assert (settled.load_score, settled.load_basis, settled.hr_load_model) == (100.0, LoadBasis.POWER_CURVE, None)
    assert before.load_basis != LoadBasis.POWER_CURVE
    moved = {name for name, value in vars(before).items() if getattr(settled, name) != value}
    assert moved <= _LOAD


def test_average_power_a_spiked_reading_and_a_run_keep_the_load_they_had(transformer):
    curve = {"curve_ftp": 200.0}
    assert transformer.transform(_bike_raw(normPower=None), curve, fit_data=None).load_basis == LoadBasis.DURATION
    fit = make_bike_fit_data(duration_s=3600, avg_power=200, power_variance=0)
    fit.records[100].power = 2500
    spiked = transformer.transform(_bike_raw(), curve, fit_data=fit)
    assert spiked.load_basis == LoadBasis.DURATION and "power_spikes" in spiked.anomalies
    assert transformer.transform(_run_raw(normPower=200), curve, fit_data=None).load_basis == LoadBasis.DURATION


def test_a_runs_power_without_an_ftp_is_never_called_spiked(transformer):
    """A run is not costed on power, and the mark would shut its pace and heart rate out of every review."""
    fit = make_run_fit_data(duration_s=3600, distance_m=10000.0, avg_hr=145)
    fit.records[100].power = 2500
    assert "power_spikes" not in (transformer.transform(_run_raw(), {}, fit_data=fit).anomalies or [])
