"""The Garmin summary fields, in the key names and shapes production sends (bug hunt WP2).

- BH-45: a summary-only row keeps Garmin's own HR-zone table in ``garmin_hr_zones``
  only; its ``zone_distribution`` and intent read traen's zones.
- BH-65 (the Garmin sites): pace strings round the total seconds, then split them, and
  the summary-path run load reads its speed from distance over duration.
- BH-71: average and maximum HR round.
- BH-72: payload strings fit the columns they are stored in.
- BH-73: a cadence of 0 is no reading; a swim's stroke rate and a walk's step cadence
  are stored.
- BH-74: moving time and place fall back to the detail payload.

Every listing and detail dict is synthesized with the real key names the read-only
census found (``maxAvgPower_1200`` and ``powerTimeInZone_1`` among them, which no other
test carries); no athlete payload, key or date.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from traen.db.models import ActivityResult
from traen.enums import LoadBasis, SportType
from traen.transformers.fit_parser import FitData, FitLap, FitLength, FitRecord, FitSession
from traen.transformers.garmin import GarminTransformer
from traen.zone_defaults import RUN_HR_DEFAULTS

T0 = datetime(2026, 10, 14, 6, 0, tzinfo=timezone.utc)

_TYPES = {
    "running": (1, 17),
    "road_biking": (10, 2),
    "virtual_ride": (152, 2),
    "lap_swimming": (27, 26),
    "walking": (9, 17),
}


def _listing(type_key: str, *, duration_s: float, distance_m: float | None = None, **extra) -> dict:
    type_id, parent_type_id = _TYPES[type_key]
    row = {
        "activityId": 21_000_000_002,
        "activityName": "Session",
        "activityType": {"typeId": type_id, "typeKey": type_key, "parentTypeId": parent_type_id,
                         "isHidden": False, "restricted": False, "trimmable": True},
        "eventType": {"typeId": 9, "typeKey": "uncategorized", "sortOrder": 10},
        "startTimeGMT": T0.strftime("%Y-%m-%d %H:%M:%S"),
        "startTimeLocal": (T0 + timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S"),
        "endTimeGMT": (T0 + timedelta(seconds=duration_s)).strftime("%Y-%m-%d %H:%M:%S"),
        "duration": duration_s,
        "elapsedDuration": duration_s,
        "distance": distance_m,
        "manualActivity": False,
        "parent": False,
        "lapCount": 1,
        "deviceId": 3_400_000_002,
        "manufacturer": "GARMIN",
        "sportTypeId": 1,
        **extra,
    }
    return {key: value for key, value in row.items() if value is not None}


# --- BH-45: Garmin's zone table is not traen's ------------------------------------

GARMIN_TIME_IN_ZONE = {"hrTimeInZone_1": 300.0, "hrTimeInZone_2": 1500.0, "hrTimeInZone_3": 1200.0,
                       "hrTimeInZone_4": 480.0, "hrTimeInZone_5": 120.0}


def test_a_summary_only_run_zones_on_traens_lthr_not_garmins_table():
    """A row with no FIT used to store the watch's own five zones (by default % of HRmax)
    under traen's zone names, so ``zone_distribution`` summed two systems and dropped
    Garmin's Z5, and the intent read an easy run off Garmin's table as threshold."""
    metrics = {"lthr_run": 172, "resting_hr": 48}
    run = _listing("running", duration_s=3600.0, distance_m=10_000.0, averageHR=150.0, maxHR=163.0,
                   movingDuration=3590.0)
    with_table = GarminTransformer().transform({**run, **GARMIN_TIME_IN_ZONE}, metrics)
    without_table = GarminTransformer().transform(run, metrics)

    traen_names = {zone["name"] for zone in RUN_HR_DEFAULTS}
    assert with_table.data_tier == "partial"
    assert set(with_table.zone_distribution) <= traen_names
    assert with_table.zone_distribution == {"Z2": 60.0}  # 150 bpm is 87 % of LTHR: the run's Z2
    assert with_table.zone_distribution == without_table.zone_distribution
    assert with_table.session_intent["primary"] == without_table.session_intent["primary"]
    # Garmin's own table is still stored, in its own column.
    assert with_table.garmin_hr_zones == {"Z1": 5.0, "Z2": 25.0, "Z3": 20.0, "Z4": 8.0, "Z5": 2.0}


def test_garmins_table_alone_still_marks_the_row_partial():
    """HR time in zone with no average HR is still HR data: the row is ``partial``, but
    nothing of Garmin's table reaches traen's zones."""
    run = _listing("running", duration_s=3600.0, distance_m=10_000.0, **GARMIN_TIME_IN_ZONE)
    result = GarminTransformer().transform(run, {"lthr_run": 172, "resting_hr": 48})
    assert result.data_tier == "partial"
    assert result.zone_distribution is None


# --- BH-65: pace strings round, and the summary load reads distance over duration ---


def test_a_summary_pace_rounds_and_the_run_load_reads_distance_over_duration():
    """10 km in 49:59 is 299.9 s/km: "5:00", never "4:59" — and the load used to read
    its speed back from the truncated string, a second per km fast."""
    run = _listing("running", duration_s=2999.0, distance_m=10_000.0)
    result = GarminTransformer().transform(run, {"threshold_speed": 4.0})
    assert result.avg_pace == "5:00"
    assert result.load_basis == LoadBasis.PACE
    assert result.load_score == pytest.approx(2999.0 / 3600 * (10_000.0 / 2999.0 / 4.0) ** 2 * 100, abs=0.05)


def _records(seconds: int, speed: float) -> list[FitRecord]:
    return [FitRecord(timestamp=T0 + timedelta(seconds=s), hr=150, power=None, speed=speed, cadence=170,
                      position=None, altitude=None) for s in range(seconds)]


def test_lap_length_and_fallback_split_paces_round():
    """Every pace string the transformer writes rounds its seconds: a lap of 998 m in
    299 s (299.6 s/km), a 25 yd pool length in 28 s (1224.8 s/km), a fallback split of
    1001.5 m in 312 s (311.5 s/km)."""
    lap = FitLap(start=T0, duration_s=299, distance_m=998.0, avg_hr=150, max_hr=160, avg_power=None,
                 avg_cadence=170, trigger="manual")
    run_with_lap = FitData(records=_records(299, 998.0 / 299), laps=[lap],
                           session=FitSession(sport="running", total_time_s=299.0, total_distance_m=998.0))
    lap_split = GarminTransformer().transform(
        _listing("running", duration_s=299.0, distance_m=998.0), {}, run_with_lap
    ).splits[0]
    assert lap_split.avg_pace == "5:00"

    length = FitLength(start=T0, duration_s=28.0, length_type="active", swim_stroke="freestyle", stroke_count=14)
    pool = FitData(records=_records(28, 0.8), laps=[], lengths=[length],
                   session=FitSession(sport="swimming", total_time_s=28.0, total_distance_m=22.86,
                                      pool_length_m=22.86))
    length_split = GarminTransformer().transform(
        _listing("lap_swimming", duration_s=28.0, distance_m=22.86), {}, pool
    ).splits[-1]
    assert length_split.split_type == "length"
    assert length_split.avg_pace == "20:25"

    lapless = FitData(records=_records(312, 3.21), laps=[],
                      session=FitSession(sport="running", total_time_s=312.0, total_distance_m=1001.52))
    fallback_split = GarminTransformer().transform(
        _listing("running", duration_s=312.0, distance_m=1001.52), {}, lapless
    ).splits[0]
    assert fallback_split.avg_pace == "5:12"


# --- BH-71: HR rounds --------------------------------------------------------------


def test_average_and_max_hr_round_instead_of_truncating():
    run = _listing("running", duration_s=3600.0, distance_m=10_000.0, averageHR=145.7, maxHR=171.6)
    normalized = GarminTransformer().normalize(run)
    assert normalized["avg_hr"] == 146
    assert normalized["max_hr"] == 172


# --- BH-72: strings fit their columns ------------------------------------------------


def _bound(column: str) -> int:
    return ActivityResult.__table__.c[column].type.length


def test_long_payload_strings_fit_their_columns():
    """Postgres refuses a value longer than its column, and one long string used to fail
    the whole activity's transform (it stayed out of every read). A 200-character place
    name, and a training-effect label and message past their bounds, are cut to fit."""
    run = _listing(
        "running", duration_s=3600.0, distance_m=10_000.0, averageHR=150.0,
        locationName="Riverside " * 20,
        trainingEffectLabel="AEROBIC_BASE_" * 5,
        aerobicTrainingEffectMessage="IMPROVING_AEROBIC_BASE_" * 5,
        anaerobicTrainingEffectMessage="NO_ANAEROBIC_BENEFIT_" * 5,
    )
    result = GarminTransformer().transform(run, {"lthr_run": 172, "resting_hr": 48})
    assert result.location_name == ("Riverside " * 20)[: _bound("location_name")].strip()
    assert len(result.location_name) <= _bound("location_name")
    assert len(result.te_label) <= _bound("te_label")
    assert len(result.aerobic_te_message) <= _bound("aerobic_te_message")
    assert len(result.anaerobic_te_message) <= _bound("anaerobic_te_message")


# --- BH-73: cadence ------------------------------------------------------------------


def test_a_cadence_of_zero_is_no_reading():
    """Zwift without a cadence sensor reports 0.0; that is no reading, not a cadence."""
    ride = _listing(
        "virtual_ride", duration_s=3600.0, distance_m=30_000.0, manufacturer="ZWIFT",
        averageSpeed=8.33, maxSpeed=12.1, avgPower=180.0, maxPower=520.0, normPower=195.0,
        averageBikingCadenceInRevPerMinute=0.0, maxBikingCadenceInRevPerMinute=0.0,
        maxAvgPower_5=480.0, maxAvgPower_60=330.0, maxAvgPower_300=245.0, maxAvgPower_1200=214.0,
        powerTimeInZone_1=600.0, powerTimeInZone_2=1500.0, powerTimeInZone_3=900.0, powerTimeInZone_4=420.0,
        powerTimeInZone_5=120.0, powerTimeInZone_6=45.0, powerTimeInZone_7=15.0,
    )
    result = GarminTransformer().transform(ride, {"ftp": 250})
    assert result.avg_cadence is None
    assert result.max_cadence is None
    # The rest of the ride's summary still reads (keys no other test carries).
    assert result.peak_power_20min == 214
    assert result.garmin_power_zones == {"Z1": 10.0, "Z2": 25.0, "Z3": 15.0, "Z4": 7.0, "Z5": 2.0,
                                         "Z6": 0.8, "Z7": 0.2}


def test_a_pool_swim_stores_its_stroke_rate():
    swim = _listing(
        "lap_swimming", duration_s=2400.0, distance_m=2000.0, poolLength=2500.0, activeLengths=80,
        strokes=1440.0, averageSwolf=42.0, averageSwimCadenceInStrokesPerMinute=28.0,
    )
    result = GarminTransformer().transform(swim, {"css": 1.0})
    assert result.sport_type == SportType.SWIM
    assert result.avg_cadence == 28.0


def test_a_walk_stores_its_step_cadence():
    walk = _listing(
        "walking", duration_s=3000.0, distance_m=4200.0, averageHR=105.0, maxHR=121.0, steps=5300,
        averageRunningCadenceInStepsPerMinute=106.0, maxRunningCadenceInStepsPerMinute=118.0,
    )
    result = GarminTransformer().transform(walk, {})
    assert result.sport_type == SportType.OTHER
    assert result.avg_cadence == 106.0
    assert result.max_cadence == 118.0


# --- BH-74: moving time and place fall back to the detail payload ------------------


def _detail(**summary) -> dict:
    return {
        "activityId": 21_000_000_002,
        "isMultiSportParent": False,
        "locationName": "Riverside",
        "summaryDTO": {"duration": 2700.0, "elapsedDuration": 2760.0, "directWorkoutRpe": 30,
                       "directWorkoutFeel": 50, **summary},
    }


def test_moving_time_and_place_fall_back_to_the_detail_payload():
    run = _listing("running", duration_s=2700.0, distance_m=8000.0, averageHR=148.0)
    result = GarminTransformer().transform(run, {"lthr_run": 172, "resting_hr": 48},
                                           detail_data=_detail(movingDuration=2662.0))
    assert result.moving_duration_s == 2662.0
    assert result.location_name == "Riverside"
    assert result.workout_rpe == 30  # the detail's own fields still arrive


def test_the_listings_own_moving_time_and_place_come_first():
    run = _listing("running", duration_s=2700.0, distance_m=8000.0, averageHR=148.0, movingDuration=2650.0,
                   locationName="Harbour")
    result = GarminTransformer().transform(run, {"lthr_run": 172, "resting_hr": 48},
                                           detail_data=_detail(movingDuration=2662.0))
    assert result.moving_duration_s == 2650.0
    assert result.location_name == "Harbour"
