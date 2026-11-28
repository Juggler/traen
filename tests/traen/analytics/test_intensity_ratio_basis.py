"""The whole-session intensity ratio's stored basis (round 2 item 29d; E-S161, E-S142).

The transformer stores ``session_intent.intensity_ratio_basis`` beside every ``intensity_ratio`` it
sets, on the stream and the summary path: ``np/ftp`` (a stream's NP or Garmin's normPower),
``avg_power/ftp`` (a summary ride with no normPower), ``avg_speed/threshold_speed``, or
``avg_hr/lthr_run`` / ``avg_hr/lthr_bike``. Friel's RPE table is read by Coggan's IF (NP over FTP),
so an expected RPE reads only an NP or speed ratio: average power reads the IF low (on the same
samples AP <= NP), and an HR ratio high. A row transformed before the key existed reads by its work
basis (E-S142) until the retransform. Every reader of the basis goes through
``efficiency.intensity_ratio_basis``: the expected RPE, the EF trend's window, the dashboard's
raw-data panel and the overview's implied references.

Before, the expected RPE was gated on ``work_intensity_basis``, the bout detector's metric, which
summary rows never carry: a summary ride with normPower lost its expected RPE, and a ratio whose
basis differed from the detector's was read on the detector's.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from traen.analytics.efficiency import (
    intensity_ratio_basis,
    served_session_intent,
    session_efficiency,
    steady_aerobic_session,
)
from traen.analytics.overview.sections_context import _implied_reference
from traen.db.models import ActivityResult
from traen.enums import LoadBasis, SportType
from traen.transformers.garmin import GarminTransformer


def _summary(type_key: str, metrics: dict, **listing) -> ActivityResult:
    """A summary-only Garmin row (no FIT) through the transformer, stored as the sync stores it,
    with the watch's RPE 6."""
    raw = {"activityType": {"typeKey": type_key}, "startTimeGMT": "2026-03-19T06:00:00.0", "duration": 3600.0,
           **listing}
    result = GarminTransformer().transform(raw, metrics)
    return ActivityResult(
        sport_type=result.sport_type, started_at=datetime(2026, 3, 19, 6, 0, tzinfo=UTC),
        duration_minutes=result.duration_minutes, generated_by="test", data_tier=result.data_tier,
        intensity_ratio=result.intensity_ratio, session_intent=result.session_intent, workout_rpe=60,
    )


_BIKE = {"ftp": 250, "lthr_bike": 165, "resting_hr": 50}
_RUN = {"threshold_speed": 4.0, "lthr_run": 172, "resting_hr": 50}


def test_a_summary_ride_with_normpower_reads_np_over_ftp_and_gets_its_expected_rpe():
    ride = _summary("road_biking", _BIKE, distance=30_000.0, averageHR=140.0, avgPower=180.0, normPower=200.0)
    assert ride.intensity_ratio == 0.8
    assert ride.session_intent["intensity_ratio_basis"] == "np/ftp"
    block = session_efficiency(ride)
    assert block.rpe_expected == 5.4 and block.rpe_delta == 0.6


def test_a_summary_ride_with_average_power_only_gets_none():
    ride = _summary("road_biking", _BIKE, distance=30_000.0, averageHR=140.0, avgPower=200.0)
    assert ride.intensity_ratio == 0.8
    assert ride.session_intent["intensity_ratio_basis"] == "avg_power/ftp"
    assert session_efficiency(ride).rpe_expected is None


def test_at_vi_1_10_np_reads_its_rpe_and_the_same_ride_on_average_power_reads_none():
    """On the same samples AP <= NP, so AP / FTP reads the IF low: at VI 1.10 (NP 154, AP 140, FTP
    200), 0.70 against 0.77, RPE 3.9 against 4.9, beyond the 0.75 band (E-S161)."""
    ftp_200 = {**_BIKE, "ftp": 200}
    on_np = _summary("road_biking", ftp_200, distance=30_000.0, averageHR=140.0, avgPower=140.0, normPower=154.0)
    assert (on_np.intensity_ratio, on_np.session_intent["intensity_ratio_basis"]) == (0.77, "np/ftp")
    assert session_efficiency(on_np).rpe_expected == 4.9
    on_ap = _summary("road_biking", ftp_200, distance=30_000.0, averageHR=140.0, avgPower=140.0)
    assert (on_ap.intensity_ratio, on_ap.session_intent["intensity_ratio_basis"]) == (0.7, "avg_power/ftp")
    assert session_efficiency(on_ap).rpe_expected is None


def test_garmins_normpower_below_its_average_still_reads_np_over_ftp():
    """Garmin's average can exclude zeros and sit above its NP (``garmin._stream_weighted_power``);
    its NP stands, and the row keeps its ``np_below_avg`` anomaly."""
    ride = _summary("road_biking", _BIKE, distance=30_000.0, averageHR=140.0, avgPower=210.0, normPower=200.0)
    assert (ride.intensity_ratio, ride.session_intent["intensity_ratio_basis"]) == (0.8, "np/ftp")
    assert session_efficiency(ride).rpe_expected == 5.4


def test_a_summary_run_stores_its_speed_basis_and_gets_no_expected_rpe():
    """12 km in 3600 s against a threshold speed of 4.0 m/s: the ratio and its basis are stored, and
    a run's speed ratio reads no expected RPE (E-S168)."""
    run = _summary("running", _RUN, distance=12_000.0, averageHR=150.0)
    assert run.intensity_ratio == 0.833
    assert run.session_intent["intensity_ratio_basis"] == "avg_speed/threshold_speed"
    assert session_efficiency(run).rpe_expected is None


@pytest.mark.parametrize(("type_key", "metrics", "basis"), [
    pytest.param("running", {"lthr_run": 172, "resting_hr": 50}, "avg_hr/lthr_run", id="run"),
    pytest.param("road_biking", {"lthr_bike": 165, "resting_hr": 50}, "avg_hr/lthr_bike", id="ride"),
])
def test_an_hr_basis_gets_none(type_key, metrics, basis):
    row = _summary(type_key, metrics, distance=12_000.0, averageHR=150.0, avgPower=200.0)
    assert row.session_intent["intensity_ratio_basis"] == basis
    assert session_efficiency(row).rpe_expected is None


def test_no_ratio_stores_no_basis():
    row = _summary("running", {}, distance=12_000.0, averageHR=150.0)
    assert row.intensity_ratio is None and "intensity_ratio_basis" not in row.session_intent
    swim = _summary("lap_swimming", {"css": 1.0}, distance=2_000.0)
    assert swim.intensity_ratio is None and "intensity_ratio_basis" not in swim.session_intent


def _stored(sport: SportType, intent: dict, ratio: float | None = 0.8) -> ActivityResult:
    return ActivityResult(
        sport_type=sport, started_at=datetime(2026, 3, 19, 6, 0, tzinfo=UTC), duration_minutes=60,
        generated_by="test", data_tier="full", intensity_ratio=ratio, session_intent=intent, workout_rpe=60,
    )


def _on(work_basis: str, ratio_basis: str | None = None) -> dict:
    """A stream row's intent: the detector's continuous verdict on ``work_basis``, and the ratio's own basis."""
    intent = {"structure": "continuous", "work_intensity_basis": work_basis}
    return intent if ratio_basis is None else {**intent, "intensity_ratio_basis": ratio_basis}


@pytest.mark.parametrize(("sport", "work_basis", "basis"), [
    pytest.param(SportType.BIKE, "avg_power/ftp", "np/ftp", id="power"),
    pytest.param(SportType.RUN, "avg_speed/threshold_speed", "avg_speed/threshold_speed", id="speed"),
    pytest.param(SportType.RUN, "avg_hr/lthr_run", "avg_hr/lthr_run", id="hr-run"),
    pytest.param(SportType.BIKE, "avg_hr/lthr", "avg_hr/lthr_bike", id="hr-unsuffixed"),
])
def test_a_stream_row_without_the_key_reads_as_e_s142(sport, work_basis, basis):
    """Every row transformed before item 29d, until the retransform: the work basis's metric is
    the ratio's (a stream ride's ratio was NP). Reading only the key would take the expected RPE
    off every one of them."""
    row = _stored(sport, _on(work_basis))
    assert intensity_ratio_basis(row) == basis
    assert (session_efficiency(row).rpe_expected is not None) is (basis == "np/ftp")


def test_the_stored_key_wins_over_the_work_basis():
    """The detector's metric and the ratio's need not agree; the ratio's own basis decides."""
    assert session_efficiency(_stored(SportType.BIKE, _on("avg_power/ftp", "avg_hr/lthr_bike"))).rpe_expected is None
    assert session_efficiency(_stored(SportType.BIKE, _on("avg_hr/lthr_bike", "np/ftp"))).rpe_expected == 5.4
    assert intensity_ratio_basis(_stored(SportType.BIKE, {"intensity_ratio_basis": "np/ftp"}, ratio=None)) is None


def test_the_ef_trend_window_is_the_ratios_own_basis():
    """Should 5: a steady ride the detector read on power whose ratio is HR / LTHR (0.85) is
    judged in the HR window (0.75-0.90), not the power one (Coggan Z2, 0.55-0.75)."""
    assert steady_aerobic_session(_stored(SportType.BIKE, _on("avg_power/ftp", "avg_hr/lthr_bike"), 0.85))
    assert not steady_aerobic_session(_stored(SportType.BIKE, _on("avg_power/ftp", "np/ftp"), 0.85))
    # An older row reads its work basis, as before: power, so 0.85 is out.
    assert not steady_aerobic_session(_stored(SportType.BIKE, _on("avg_power/ftp"), 0.85))
    assert steady_aerobic_session(_stored(SportType.BIKE, _on("avg_power/ftp"), 0.70))


def test_a_summary_row_with_a_basis_still_never_enters_the_ef_trend():
    """Its "continuous" is a placeholder, not the detector's verdict: a row the detector read
    carries the work portion it measured."""
    ride = _summary("road_biking", _BIKE, distance=30_000.0, averageHR=140.0, normPower=170.0)
    assert ride.session_intent["structure"] == "continuous" and ride.intensity_ratio == 0.68
    assert ride.session_intent["intensity_ratio_basis"] == "np/ftp"
    assert not steady_aerobic_session(ride)


def test_the_raw_panel_serves_the_basis_the_row_is_read_by():
    """As for ``decoupling_basis``: the dashboard's raw-data panel serves the reader's basis, so an
    older row shows the one its expected RPE was read by, and a row with no ratio shows none."""
    older = _stored(SportType.BIKE, _on("avg_power/ftp"))
    assert served_session_intent(older)["intensity_ratio_basis"] == "np/ftp"
    stored = _stored(SportType.BIKE, _on("avg_hr/lthr_bike", "np/ftp"))
    assert served_session_intent(stored)["intensity_ratio_basis"] == "np/ftp"
    no_ratio = _stored(SportType.BIKE, _on("avg_power/ftp", "np/ftp"), ratio=None)
    assert "intensity_ratio_basis" not in served_session_intent(no_ratio)


def test_the_overviews_implied_reference_reads_the_ratios_own_basis():
    """The overview's scoring history divides the measured value by the IF. On the ratio's own basis
    a summary ride's average power implies its FTP, and a run scored on pace whose ratio is HR (a
    treadmill without a speed channel) implies an LTHR, not a threshold pace. A row with no known
    ratio basis reads by its load basis, as before."""
    ap_ride = _summary("road_biking", _BIKE, distance=30_000.0, averageHR=140.0, avgPower=200.0)
    ap_ride.avg_power, ap_ride.load_basis = 200, LoadBasis.POWER
    assert _implied_reference(ap_ride) == ("ftp", 250.0)

    treadmill = _stored(SportType.RUN, _on("avg_hr/lthr_run"), ratio=0.9)
    treadmill.avg_hr, treadmill.distance_km, treadmill.load_basis = 153, 10.0, LoadBasis.PACE
    assert _implied_reference(treadmill) == ("lthr", pytest.approx(170.0))

    older_summary = _stored(SportType.BIKE, {"structure": "continuous"}, ratio=0.8)
    older_summary.weighted_power, older_summary.load_basis = 200, LoadBasis.POWER
    assert _implied_reference(older_summary) == ("ftp", 250.0)
