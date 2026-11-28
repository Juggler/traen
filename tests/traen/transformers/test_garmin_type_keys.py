"""The Garmin type keys, as Garmin sends them (bug hunt WP2, BH-39).

``GARMIN_TYPE_MAP`` held display-name spellings (``gravel_unpaved_cycling``,
``virtual_running``) and lacked the keys Garmin's listing actually carries, so a gravel
ride or a Zwift run would have been ``other``: 15 TSS/h, no zones, no plan match. A key
the map does not hold now falls back on ``activityType.parentTypeId`` — Garmin's
running (1), cycling (2) and swimming (26) parents — and carries the
``unmapped_type_key`` anomaly, so a new key is seen. The indoor lists the transform and
the overview read are derived from one table in ``traen.schemas.conditions``.

The transform reads ``typeKey`` and ``parentTypeId`` only. The parent ids are Garmin's
(running 1, cycling 2, swimming 26, the catalogue root 17, as the simulator's catalogue
carries them); the type ids beside them are illustrative. No athlete payload.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from traen.analytics.overview import prepare
from traen.enums import LoadBasis, SportType
from traen.schemas import conditions
from traen.transformers.fit_parser import FitData, FitRecord, FitSession
from traen.transformers.garmin import GarminTransformer


def _listing(type_key: str, *, type_id: int, parent_type_id: int | None, **extra) -> dict:
    activity_type = {"typeId": type_id, "typeKey": type_key, "isHidden": False, "restricted": False,
                     "trimmable": True}
    if parent_type_id is not None:
        activity_type["parentTypeId"] = parent_type_id
    return {
        "activityId": 21_000_000_003,
        "activityName": "Session",
        "activityType": activity_type,
        "startTimeGMT": "2026-10-14 06:00:00",
        "duration": 3600.0,
        "distance": 30_000.0,
        "manualActivity": False,
        **extra,
    }


@pytest.mark.parametrize(
    ("type_key", "type_id", "parent_type_id", "sport"),
    [
        ("gravel_cycling", 143, 2, SportType.BIKE),
        ("cyclocross", 19, 2, SportType.BIKE),
        ("downhill_biking", 20, 2, SportType.BIKE),
        ("track_cycling", 21, 2, SportType.BIKE),
        ("recumbent_cycling", 22, 2, SportType.BIKE),
        ("bmx", 171, 2, SportType.BIKE),
        ("virtual_run", 153, 1, SportType.RUN),
        ("obstacle_run", 154, 1, SportType.RUN),
        ("ultra_run", 196, 1, SportType.RUN),
    ],
)
def test_the_keys_garmin_sends_map_to_their_sport(type_key, type_id, parent_type_id, sport):
    normalized = GarminTransformer().normalize(_listing(type_key, type_id=type_id, parent_type_id=parent_type_id))
    assert normalized["activity_type"] == sport
    assert "unmapped_type_key" not in GarminTransformer().flag(normalized, {})


def test_a_zwift_run_is_an_indoor_run():
    normalized = GarminTransformer().normalize(_listing("virtual_run", type_id=153, parent_type_id=1))
    assert normalized["activity_type"] == SportType.RUN
    assert normalized["conditions"] == {"indoor": True}


def test_a_gravel_ride_is_scored_on_its_power():
    """The same ride typed ``gravel_cycling`` used to score the 15 TSS/h OTHER constant."""
    ride = _listing("gravel_cycling", type_id=143, parent_type_id=2, averageHR=140.0, avgPower=200.0,
                    normPower=215.0)
    result = GarminTransformer().transform(ride, {"ftp": 250, "lthr_bike": 160, "resting_hr": 48})
    assert result.sport_type == SportType.BIKE
    assert result.load_basis == LoadBasis.POWER
    assert result.load_score == pytest.approx((215 / 250) ** 2 * 100, abs=0.1)


@pytest.mark.parametrize(
    ("parent_type_id", "sport"),
    [(1, SportType.RUN), (2, SportType.BIKE), (26, SportType.SWIM), (17, SportType.OTHER), (None, SportType.OTHER)],
)
def test_an_unknown_key_falls_back_on_its_parent_and_is_flagged(parent_type_id, sport):
    """A key Garmin adds later is placed by its parent type, and the row says the key was
    not in the map — a new key is seen rather than silently scored."""
    raw = _listing("a_future_profile", type_id=990, parent_type_id=parent_type_id)
    result = GarminTransformer().transform(raw, {})
    assert result.sport_type == sport
    assert "unmapped_type_key" in (result.anomalies or [])


@pytest.mark.parametrize(("type_key", "type_id"), [("e_bike_fitness", 175), ("e_bike_mountain", 176)])
def test_an_e_bike_stays_other_whatever_its_parent(type_key, type_id):
    """A motor's watts and heart rate are not the rider's FTP and LTHR: the e-bike keys
    stay ``other`` until the owner decides, and the cycling parent does not pull them in."""
    result = GarminTransformer().transform(_listing(type_key, type_id=type_id, parent_type_id=2), {})
    assert result.sport_type == SportType.OTHER
    assert "unmapped_type_key" not in (result.anomalies or [])


@pytest.mark.parametrize(
    ("type_key", "type_id", "parent_type_id"),
    [("yoga", 43, 29), ("walking", 9, 17), ("strength_training", 13, 29), ("other", 4, 17)],
)
def test_a_known_key_carries_no_unmapped_flag(type_key, type_id, parent_type_id):
    """The keys the census found are decided, whatever sport they map to."""
    result = GarminTransformer().transform(_listing(type_key, type_id=type_id, parent_type_id=parent_type_id), {})
    assert "unmapped_type_key" not in (result.anomalies or [])


#: Every type key the read-only census (2026-10) found on either athlete's Garmin rows.
CENSUS_TYPE_KEYS = (
    "assistance", "bouldering", "breathwork", "cycling", "elliptical", "fitness_equipment", "indoor_cycling",
    "indoor_running", "lap_swimming", "mobility", "open_water_swimming", "other", "pilates", "resort_skiing",
    "road_biking", "rowing_v2", "running", "stair_climbing", "stop_watch", "strength_training", "swimming",
    "track_running", "treadmill_running", "virtual_ride", "walking", "yoga",
)


@pytest.mark.parametrize("type_key", CENSUS_TYPE_KEYS)
def test_every_census_key_keeps_its_sport_and_carries_no_flag(type_key):
    """The parent fallback and the new anomaly are for keys traen has never seen: no row
    the archive holds changes sport or gains ``unmapped_type_key`` on a retransform,
    whatever parent id Garmin lists it under."""
    from traen.transformers.garmin import GARMIN_TYPE_MAP

    for parent_type_id in (1, 2, 26, 17, None):
        normalized = GarminTransformer().normalize(_listing(type_key, type_id=1, parent_type_id=parent_type_id))
        assert normalized["activity_type"] == GARMIN_TYPE_MAP.get(type_key, SportType.OTHER)
        assert not normalized["type_key_unmapped"]


# --- one indoor table -------------------------------------------------------------


def test_the_indoor_lists_derive_from_one_table():
    """``NOT_OUTDOOR_TYPE_KEYS`` and the overview's indoor and treadmill lists disagreed:
    the overview left out ``indoor_running`` and ``virtual_cycling``, and nothing held the
    Zwift-run key Garmin sends."""
    rides, runs = conditions.INDOOR_RIDE_TYPE_KEYS, conditions.INDOOR_RUN_TYPE_KEYS
    assert {"virtual_ride", "virtual_cycling", "indoor_cycling"} <= rides
    assert {"treadmill_running", "indoor_running", "virtual_run"} <= runs
    assert rides | runs <= conditions.NOT_OUTDOOR_TYPE_KEYS
    assert prepare.INDOOR_TYPES == rides | runs


def _overview_run(type_key: str):
    data = SimpleNamespace(source_types={"raw-1": type_key})
    activity = SimpleNamespace(raw_activity_id="raw-1", max_speed_ms=4.2, anomalies=None)
    return data, activity


@pytest.mark.parametrize("type_key", ["treadmill_running", "indoor_running", "virtual_run"])
def test_the_overview_reads_every_indoor_run_as_an_estimated_speed(type_key):
    """An indoor run's speed is the watch's or a foot pod's estimate; the overview's run
    EF and best 3 km used to take an ``indoor_running`` run as outdoor."""
    data, activity = _overview_run(type_key)
    assert prepare.indoor_run(data, activity)
    assert not prepare.credible_run(data, activity)


def test_an_outdoor_run_stays_credible():
    data, activity = _overview_run("running")
    assert not prepare.indoor_run(data, activity)
    assert prepare.credible_run(data, activity)


# --- BH-40: the multisport guard -----------------------------------------------------


def _two_session_fit(*, session_count: int) -> FitData:
    start = datetime(2026, 10, 14, 6, 0, tzinfo=timezone.utc)
    records = [FitRecord(timestamp=start + timedelta(seconds=s), hr=150, power=None, speed=3.2, cadence=170,
                         position=None, altitude=None) for s in range(1800)]
    return FitData(records=records, laps=[], session_count=session_count,
                   session=FitSession(sport="running", total_time_s=1800.0, total_distance_m=5760.0))


def test_a_multisport_fit_is_flagged():
    """A FIT with more than one session (a brick or a triathlon) would be transformed whole
    against one leg's summary. There is no leg cut yet (BH-40 is deferred, the archive holds
    no such file), so the row says so instead of scoring silently."""
    run = _listing("running", type_id=1, parent_type_id=17, distance=5760.0, duration=1800.0, averageHR=150.0)
    transformer = GarminTransformer()
    assert "multisport_fit" in transformer.transform(run, {}, _two_session_fit(session_count=3)).anomalies
    assert "multisport_fit" not in (transformer.transform(run, {}, _two_session_fit(session_count=1)).anomalies or [])


def test_a_multisport_leg_or_parent_listing_is_flagged():
    leg = _listing("running", type_id=1, parent_type_id=17, parentId=21_000_000_999)
    parent = _listing("multi_sport", type_id=89, parent_type_id=17)
    transformer = GarminTransformer()
    assert "multisport_fit" in transformer.transform(leg, {}).anomalies
    result = transformer.transform(parent, {})
    assert "multisport_fit" in result.anomalies
    assert result.sport_type == SportType.OTHER
    assert "unmapped_type_key" not in result.anomalies  # the guard names it; the key is decided
