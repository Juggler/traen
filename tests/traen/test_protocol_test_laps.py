"""A planned protocol test whose sport has no anchor of its own types its laps from its own
structure (E-S169): its watch steps (E-S122), else its pressed laps matched to the plan's steps
(E-S131), else nothing, and an auto-lapped test claims no structure (E-S123).

Every other activity with no anchor of its own types no lap at all (``interval_detector``), so
the test effort the threshold extraction and the reviews read as one work lap would never be
work on the first test of a sport. Numbers here are invented.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from tests.traen.activity_fixtures import add_activity
from traen.analytics.threshold_state.candidates import main_protocol_split
from traen.analytics.zones_view import TransformAnchor, transform_zone_sets
from traen.db.models import ActivityResult, ActivitySplit
from traen.db.session import session_scope
from traen.enums import SportType
from traen.sync.plan_match import StepSpan, protocol_test_lap_types, type_protocol_test_laps
from traen.sync.service import SyncService
from traen.transformers.plan_flattener import flatten_plan


def _timed(intent: str, minutes: float) -> dict:
    return {"type": "segment", "name": intent, "intent": intent,
            "prescription": {"mode": "time", "time_minutes": minutes}}


def _distance(intent: str, meters: float) -> dict:
    return {"type": "segment", "name": intent, "intent": intent,
            "prescription": {"mode": "distance", "distance_meters": meters}}


FTP_TEST = [_timed("warmup", 15), _timed("work", 20), _timed("cooldown", 10)]
LTHR_RUN_TEST = [_timed("warmup", 12), _timed("work", 30), _timed("cooldown", 8)]
CSS_TEST = [_distance("warmup", 300), _distance("work", 400), _timed("recovery", 7), _distance("work", 200),
            _distance("cooldown", 150)]


def _laps(specs, trigger: str = "manual") -> list[ActivitySplit]:
    """``specs``: (seconds, metres) per lap, laid end to end from second 0."""
    laps, clock = [], 0
    for order, (seconds, metres) in enumerate(specs):
        laps.append(ActivitySplit(split_order=order, duration_seconds=seconds, distance_meters=metres,
                                  stream_offset_s=clock, lap_trigger=trigger, split_type="unclassified"))
        clock += seconds
    return laps


def _steps(*spans: tuple[int, str]) -> list[StepSpan]:
    """Steps from (seconds, kind), laid end to end from second 0."""
    out, clock = [], 0
    for seconds, kind in spans:
        out.append(StepSpan(clock, clock + seconds, kind))
        clock += seconds
    return out


@pytest.mark.parametrize(("sport", "plan", "laps", "expected"), [
    (SportType.BIKE, FTP_TEST, [(901, None), (1201, None), (599, None)], ["warmup", "work", "cooldown"]),
    (SportType.RUN, LTHR_RUN_TEST, [(719, 2100.0), (1800, 7300.0), (481, 1400.0)], ["warmup", "work", "cooldown"]),
    (SportType.SWIM, CSS_TEST, [(310, 300.0), (370, 400.0), (420, 0.0), (180, 200.0), (200, 150.0)],
     ["warmup", "work", "recovery", "work", "cooldown"]),
], ids=["ftp_20min", "threshold_30min", "css_400_200"])
def test_pressed_laps_take_the_kind_of_the_plan_step_they_match(sport, plan, laps, expected):
    assert protocol_test_lap_types(_laps(laps), flatten_plan(sport, plan), []) == expected


def test_a_pressed_lap_off_its_step_by_more_than_the_tolerance_takes_no_kind():
    types = protocol_test_lap_types(_laps([(906, None), (1203, None), (600, None)]),
                                    flatten_plan(SportType.BIKE, FTP_TEST), [])
    assert types == ["unclassified", "unclassified", "cooldown"]


@pytest.mark.parametrize(("sport", "plan", "steps", "laps", "expected"), [
    (SportType.BIKE, FTP_TEST, _steps((900, "warmup"), (1200, "active"), (600, "cooldown")),
     [(450, None), (450, None), (600, None), (600, None), (600, None)],
     ["warmup", "warmup", "work", "work", "cooldown"]),
    (SportType.RUN, LTHR_RUN_TEST, _steps((720, "warmup"), (1800, "active"), (480, "cooldown")),
     [(720, 2000.0), (900, 3600.0), (900, 3600.0), (480, 1300.0)], ["warmup", "work", "work", "cooldown"]),
    (SportType.SWIM, CSS_TEST,
     _steps((310, "warmup"), (370, "active"), (420, "rest"), (180, "active"), (200, "cooldown")),
     [(310, 300.0), (370, 400.0), (420, 0.0), (180, 200.0), (200, 150.0)],
     ["warmup", "work", "recovery", "work", "cooldown"]),
], ids=["ftp_20min", "threshold_30min", "css_400_200"])
def test_with_watch_steps_an_active_step_is_work_and_the_others_their_own_kinds(sport, plan, steps, laps, expected):
    """Even an auto-lapped recording: the steps say which stretch was which."""
    assert protocol_test_lap_types(_laps(laps, trigger="distance"), flatten_plan(sport, plan), steps) == expected


def test_an_auto_lapped_test_with_no_steps_types_no_lap_and_yields_no_candidate():
    laps = _laps([(600, 5000.0)] * 5, trigger="distance")
    types = protocol_test_lap_types(laps, flatten_plan(SportType.BIKE, FTP_TEST), [])
    assert types == ["unclassified"] * 5
    for lap, split_type in zip(laps, types, strict=True):
        lap.split_type = split_type
    assert main_protocol_split(laps, target_duration_seconds=1200, duration_tolerance_seconds=30) is None


def test_the_pressed_test_effort_is_the_one_work_lap_the_extraction_reads():
    laps = _laps([(901, None), (1201, None), (599, None)])
    for lap, split_type in zip(laps, protocol_test_lap_types(laps, flatten_plan(SportType.BIKE, FTP_TEST), []),
                               strict=True):
        lap.split_type = split_type
    found = main_protocol_split(laps, target_duration_seconds=1200, duration_tolerance_seconds=30)
    assert found is not None and found[0].duration_seconds == 1201


# ── when it applies ─────────────────────────────────────────────────────────


def _matched(plan: list[dict], **general_info) -> dict:
    return {"id": "s_t", "generated_data": {"general_info": general_info, "session_structure": plan}}


def _ride(laps) -> ActivityResult:
    return ActivityResult(sport_type=SportType.BIKE, duration_minutes=45, splits=_laps(laps))


def test_a_test_ride_with_no_anchor_of_its_own_is_typed_from_its_structure():
    ride = _ride([(901, None), (1201, None), (599, None)])
    type_protocol_test_laps(ride, _matched(FTP_TEST, workout_type="test", test_protocol_id="ftp_20min"),
                            zone_sets=[], steps=[])
    assert [lap.split_type for lap in ride.splits] == ["warmup", "work", "cooldown"]


def test_a_provisional_lthr_is_no_anchor_of_its_own_here_either():
    zone_sets = transform_zone_sets({"lthr_bike": TransformAnchor(value=152.0, status="provisional_estimate")})
    ride = _ride([(901, None), (1201, None), (599, None)])
    type_protocol_test_laps(ride, _matched(FTP_TEST, workout_type="test"), zone_sets=zone_sets, steps=[])
    assert [lap.split_type for lap in ride.splits] == ["warmup", "work", "cooldown"]


@pytest.mark.parametrize(("general_info", "zone_sets"), [
    ({"workout_type": "endurance"}, []),
    ({"workout_type": "test", "test_protocol_id": "ftp_20min"},
     transform_zone_sets({"ftp": TransformAnchor(value=243.0, status="stale_admitted")})),
], ids=["not a test", "an anchor of its own"])
def test_any_other_ride_keeps_the_zone_rules_types(general_info, zone_sets):
    ride = _ride([(901, None), (1201, None), (599, None)])
    type_protocol_test_laps(ride, _matched(FTP_TEST, **general_info), zone_sets=zone_sets, steps=[])
    assert [lap.split_type for lap in ride.splits] == ["unclassified"] * 3


_TEST_WEEK = "2026-W15"
_TEST_WEEK_YAML = """\
iso_week: "2026-W15"
sessions:
  - id: s_w15ftptest
    day: thu
    sport: bike
    title: FTP test
    purpose: a first bike anchor
    prescription:
      description: A 20-minute test.
      general_info:
        title: FTP test
        purpose: a first bike anchor
        workout_type: test
        test_protocol_id: ftp_20min
        estimated_duration_minutes: 45.0
        difficulty: 9
      session_structure:
        - {type: segment, name: Warm-up, intent: warmup, activity: ride, prescription: {mode: time, time_minutes: 15.0}}
        - type: segment
          name: Test effort
          intent: work
          activity: ride
          prescription: {mode: time, time_minutes: 20.0}
          targets: {intensity: {percent: 100.0, of: ftp}}
        - type: segment
          name: Cool-down
          intent: cooldown
          activity: ride
          prescription: {mode: time, time_minutes: 10.0}
"""


def test_the_sync_types_a_matched_test_rides_pressed_laps(engine, seed_coach_db):
    """The sync's own path: matched to the planned test on its day, a ride with no bike anchor
    takes its laps' types from the plan, so its 20-minute lap is work."""
    seed_coach_db(weeks={_TEST_WEEK: _TEST_WEEK_YAML})
    with session_scope(engine) as session:
        ride = add_activity(session, datetime(2026, 4, 9, 6, 0, tzinfo=UTC), sport=SportType.BIKE, minutes=45,
                            key="first-ftp-test", processed=False, generated_by="test")
        for lap in _laps([(901, None), (1201, None), (599, None)]):
            lap.activity_result_id = ride.id
            session.add(lap)
        session.flush()
        SyncService(session, match_plan=True)._match_and_score_adherence(
            ride, athlete_metrics={}, zone_sets=[], fit_data=None,
        )
        assert ride.planned_session_id == "s_w15ftptest"
        assert [lap.split_type for lap in sorted(ride.splits, key=lambda lap: lap.split_order)] == [
            "warmup", "work", "cooldown",
        ]
