"""Wellness rows in the sync's own shape, for the wellness reads' tests (bug hunt WP6).

The sync writes ELEVEN rows for every day it fetches, one per ``WellnessMetric``, observed
or not, and it writes them through ``traen.sync.wellness.extract_observations``. These
helpers build each day from synthetic Garmin payloads in the shapes the read-only
production census recorded, and run them through that same extractor, so a test's rows
carry the statuses, units, tiers and quality a synced day carries:

- a worn day: every endpoint answers, a weigh-in only on the days a test names (the scale
  is sparse: Garmin answers ``dateWeightList: []`` on the others, which the extractor
  stores as ``not_available_in_source``);
- a day off the wrist: ``includesWellnessData: false`` and empty sleep and HRV answers;
- the LEGACY stress row: ``averageStressLevel`` at Garmin's -1 "not measured" sentinel,
  stored as an observation before the extractor learned the sentinel (BH-36). The
  extractor refuses it today, so the helper writes the row the way the old one did.

Synthesized: no athlete's payload, key or date. Not a test module: it defines no
``test_*`` function (the ``test-discovery`` harness check reconciles that).
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from traen.db.models import WellnessMetric, WellnessObservation, WellnessStatus
from traen.sync.wellness import RawBundle, RawEndpointResult, extract_observations

#: A worn night and day, in the units Garmin sends them (the extractor converts).
WORN_DAY: dict[str, float] = {
    "overnight_hrv": 60.0,
    "hrv_weekly": 58.0,
    "resting_hr": 48.0,
    "sleep_min": 450.0,
    "sleep_score": 80.0,
    "stress": 30.0,
    "bb_high": 90.0,
    "bb_low": 22.0,
    "endurance": 6100.0,
    # Minutes awake inside the sleep window Garmin detects: the sleep efficiency the
    # extractor derives is sleep over sleep plus this (450 asleep, 30 awake: 0.9375).
    "awake_min": 30.0,
}


def _ok(payload: dict | None) -> RawEndpointResult:
    return RawEndpointResult(outcome="ok", payload=payload)


def _epoch_ms(instant: dt.datetime) -> int:
    return int(instant.timestamp() * 1000)


def garmin_bundle(
    day: dt.date,
    *,
    worn: bool = True,
    weight_kg: float | None = None,
    **values: float | None,
) -> RawBundle:
    """The five endpoints' answers for one day, as Garmin gives them.

    ``values`` overrides :data:`WORN_DAY` by name (``stress=16.0``, ``sleep_min=330.0``);
    a value of None leaves that field out of the answer, as Garmin does for a reading it
    does not have. ``weight_kg`` is the day's weigh-in, or None for no weigh-in.
    """
    unknown = set(values) - set(WORN_DAY)
    if unknown:
        raise ValueError(f"unknown wellness value(s) {sorted(unknown)}; known: {sorted(WORN_DAY)}")
    v = {**WORN_DAY, **values}
    if not worn:
        return RawBundle(
            user_summary=_ok({"includesWellnessData": False, "calendarDate": day.isoformat()}),
            sleep_data=_ok({"dailySleepDTO": {"calendarDate": day.isoformat(), "sleepTimeSeconds": None}}),
            hrv_data=_ok(None),
            body_composition=_ok({"dateWeightList": [], "totalAverage": {"weight": None}}),
            endurance_score=_ok({}),
        )
    woke = dt.datetime.combine(day, dt.time(5, 30), tzinfo=dt.UTC)
    sleep_s = None if v["sleep_min"] is None else v["sleep_min"] * 60.0
    in_bed_s = (sleep_s or 0.0) + v["awake_min"] * 60.0  # by default half an hour awake in bed
    summary = {
        "includesWellnessData": True,
        "calendarDate": day.isoformat(),
        "restingHeartRate": v["resting_hr"],
        "averageStressLevel": v["stress"],
        "bodyBatteryHighestValue": v["bb_high"],
        "bodyBatteryLowestValue": v["bb_low"],
        "lastSyncTimestampGMT": (woke + dt.timedelta(hours=4)).strftime("%Y-%m-%dT%H:%M:%S.0"),
    }
    sleep = {
        "dailySleepDTO": {
            "calendarDate": day.isoformat(),
            "sleepTimeSeconds": sleep_s,
            "sleepStartTimestampGMT": _epoch_ms(woke - dt.timedelta(seconds=in_bed_s)),
            "sleepEndTimestampGMT": _epoch_ms(woke),
            "sleepWindowConfirmed": True,
            "sleepFromDevice": True,
            "unmeasurableSleepSeconds": 0,
            "awakeCount": 1,
            "sleepScores": {"overall": {"value": v["sleep_score"], "qualifierKey": "GOOD"}},
        }
    }
    hrv = {
        "hrvSummary": {
            "calendarDate": day.isoformat(),
            "lastNightAvg": v["overnight_hrv"],
            "weeklyAvg": v["hrv_weekly"],
            "status": "BALANCED",
            "createTimeStamp": woke.strftime("%Y-%m-%dT%H:%M:%S.0"),
        },
        "hrvReadings": [{"hrvValue": v["overnight_hrv"]}] * 60,
    }
    grams = None if weight_kg is None else weight_kg * 1000.0
    body = {
        "dateWeightList": [] if grams is None else [{"calendarDate": day.isoformat(), "weight": grams}],
        "totalAverage": {"weight": grams},
    }
    endurance = {} if v["endurance"] is None else {"overallScore": v["endurance"], "classification": 3}
    return RawBundle(
        user_summary=_ok(summary),
        sleep_data=_ok(sleep),
        hrv_data=_ok(hrv),
        body_composition=_ok(body),
        endurance_score=_ok(endurance),
    )


def add_garmin_day(
    session: Session,
    day: dt.date,
    *,
    worn: bool = True,
    weight_kg: float | None = None,
    legacy_stress: float | None = None,
    **values: float | None,
) -> list[WellnessObservation]:
    """Write one synced day: the eleven rows ``extract_observations`` makes of
    :func:`garmin_bundle`'s answers. ``legacy_stress`` stores the day's stress the way the
    sync did before it knew Garmin's sentinel: observed, at that (negative) value."""
    rows = extract_observations(day, garmin_bundle(day, worn=worn, weight_kg=weight_kg, **values))
    if legacy_stress is not None:
        (stress,) = [row for row in rows if row.metric is WellnessMetric.STRESS_SCORE]
        stress.value = legacy_stress
        stress.status = WellnessStatus.OBSERVED
        stress.quality = {"confidence": "high", "includes_wellness_data": True}
    session.add_all(rows)
    return rows
