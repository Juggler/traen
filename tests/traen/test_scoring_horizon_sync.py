"""History recalculates the same way: a test day is scored on the threshold before it (E-S185).

The sync transform scores an activity on athlete-local day D on thresholds from the activities started
before D (``scoring_horizon``). A first sync used to score a planned FTP test on the FTP before it (its own
row was not yet written) and a later retransform on the FTP it set itself, so a full retransform could move
a test day again. Now the test day is scored on the prior FTP and the next day on the test, first sync and
every retransform alike, and the live adherence a page reads equals the one the sync stored. Every test runs
the real transform over a real Postgres; only the FIT parse is stubbed. Keys, dates and numbers are invented.
"""

from __future__ import annotations

import datetime as dt
import json
from datetime import timedelta, timezone

import pytest
from sqlalchemy import select

from tests.traen.candidate_fixtures import add_candidate
from tests.traen.engines import create_db_engine
from tests.traen.test_activity_flag_rescore import _FTP_WEEK, FTP_DAY, FTP_TEST, _ftp_ride
from tests.traen.transformers.fit_factory import make_bike_fit_data
from traen.analytics import execution
from traen.commands.db import mark_unprocessed
from traen.db.models import ActivityResult, AnchorId, AnchorSport, RawActivity
from traen.db.session import session_scope
from traen.sync.service import SyncService
from traen.transformers.fit_parser import FitData, FitLap, FitRecord, FitSession

#: The FTP on file before the test: within 5 % of the 285 W the test sets, so the two agree.
PRIOR_FTP = 280.0
TEST_FTP = 285.0  # 0.95 x the 300 W twenty minutes
#: The same evening, after the test: two 8-minute reps at 95 % FTP, which the plan's adherence scores.
INTERVALS = "9300000003"
INTERVALS_START = dt.datetime(2026, 6, 10, 18, 30, tzinfo=timezone.utc)
INTERVALS_SESSION = "s_horizon2x8"
NEXT_RIDE = "9300000002"
NEXT_DAY = FTP_DAY + dt.timedelta(days=1)
#: Every figure the transform stores off a threshold: what a retransform must leave alone.
FIGURES = ("load_score", "hr_load_score", "hr_load_model", "load_basis", "intensity_ratio", "session_intent",
           "interval_analysis", "interval_adherence", "zone_distribution", "power_zone_distribution",
           "planned_session_id")

_INTERVALS_SESSION_YAML = f"""\
  - id: {INTERVALS_SESSION}
    day: wed
    sport: bike
    title: 2x8 min threshold
    purpose: threshold
    prescription:
      description: Two threshold reps with easy spins between.
      general_info:
        title: 2x8 min
        purpose: threshold
        workout_type: threshold
        estimated_duration_minutes: 44.0
        difficulty: 7
      session_structure:
        - type: segment
          name: Warm-up
          intent: warmup
          activity: easy_spin
          prescription:
            mode: time
            time_minutes: 10.0
        - type: repeat
          name: Main set
          repeat:
            count: 2
          children:
            - type: segment
              name: Threshold rep
              intent: work
              activity: ride
              prescription:
                mode: time
                time_minutes: 8.0
              targets:
                intensity:
                  percent: 95.0
                  of: ftp
            - type: segment
              name: Easy spin
              intent: recovery
              activity: easy_spin
              prescription:
                mode: time
                time_minutes: 4.0
              recovery:
                style: easy_spin
        - type: segment
          name: Cool-down
          intent: cooldown
          activity: easy_spin
          prescription:
            mode: time
            time_minutes: 10.0
"""


def _laps_ride(start: dt.datetime, parts: tuple[tuple[int, int, int], ...]) -> FitData:
    """A ride of ``(seconds, watts, hr)`` parts at constant power, each its own lap."""
    records, laps, t = [], [], 0
    for seconds, watts, hr in parts:
        lap_start = start + timedelta(seconds=t)
        records.extend(FitRecord(
            timestamp=lap_start + timedelta(seconds=i), hr=hr, power=watts, speed=9.0, cadence=90,
            position=None, altitude=None,
        ) for i in range(seconds))
        laps.append(FitLap(
            start=lap_start, duration_s=seconds, distance_m=9.0 * seconds, avg_hr=hr, max_hr=hr,
            avg_power=watts, avg_cadence=90, trigger="manual",
        ))
        t += seconds
    return FitData(records=records, laps=laps, session=FitSession(
        sport="cycling", total_time_s=t, total_distance_m=9.0 * t,
    ))


def _raw(key: str, start: dt.datetime, name: str, minutes: int, watts: float, **columns) -> RawActivity:
    return RawActivity(
        provider="garmin", provider_activity_id=key, fit_data=f"fit-{key}".encode(), generated_by="sync",
        raw_data={"activityId": int(key), "activityName": name, "startTimeGMT": start.strftime("%Y-%m-%d %H:%M:%S"),
                  "activityType": {"typeKey": "cycling"}, "duration": minutes * 60.0, "distance": 540.0 * minutes,
                  "averageHR": 140.0, "maxHR": 165.0, "averagePower": watts},
        **columns,
    )


@pytest.fixture
def engine(monkeypatch, seed_coach_db):
    fits = {
        f"fit-{FTP_TEST}".encode(): _ftp_ride(),
        f"fit-{INTERVALS}".encode(): _laps_ride(INTERVALS_START, (
            (600, 150, 120), (480, 266, 160), (240, 130, 130), (480, 266, 162), (840, 120, 115))),
        f"fit-{NEXT_RIDE}".encode(): make_bike_fit_data(duration_s=3600, avg_power=200, power_variance=0),
    }
    monkeypatch.setattr("traen.sync.transform.parse_fit", lambda blob: fits[blob])
    seed_coach_db(weeks={"2026-W24": _FTP_WEEK + _INTERVALS_SESSION_YAML})
    engine = create_db_engine()
    with session_scope(engine) as s:
        add_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, PRIOR_FTP, "W", FTP_DAY - dt.timedelta(days=14))
        s.add_all([
            _raw(FTP_TEST, dt.datetime(2026, 6, 10, 16, 0), "FTP test", 40, 218.0,
                 detail_data={"summaryDTO": {"directWorkoutRpe": 90}}),  # the watch's 9, x 10
            _raw(INTERVALS, INTERVALS_START, "2x8", 44, 175.0),
            _raw(NEXT_RIDE, dt.datetime.combine(NEXT_DAY, dt.time(7, 0)), "Endurance ride", 60, 200.0),
        ])
    yield engine
    engine.dispose()


def _sync(engine, *, again: bool) -> None:
    """A first sync (the raws not yet transformed), or ``again`` a full ``traen db retransform``."""
    with session_scope(engine) as s:
        if again:
            mark_unprocessed(s, None)
        assert SyncService(s, match_plan=True).retransform()["transform_failed"] == 0


def _stored(engine) -> dict[str, dict]:
    with session_scope(engine) as s:
        rows = s.execute(
            select(RawActivity.provider_activity_id, ActivityResult)
            .join(ActivityResult, ActivityResult.raw_activity_id == RawActivity.id)
        ).all()
        return {key: {name: getattr(row, name) for name in FIGURES} | {"weighted_power": row.weighted_power}
                for key, row in rows}


@pytest.mark.parametrize("retransformed", [False, True], ids=["first sync", "then a retransform"])
def test_the_test_day_is_scored_on_the_ftp_before_it_and_the_next_day_on_the_test(engine, retransformed):
    """The test day reads the 280 W on file (the test's own 285 is not before its day), the next day's ride
    the 285 W the test set, after a first sync and after a retransform alike: a retransform used to score
    the test on its own 285. Each intensity is its normalised power over that FTP."""
    _sync(engine, again=False)
    if retransformed:
        _sync(engine, again=True)
    stored = _stored(engine)
    test, evening, ride = stored[FTP_TEST], stored[INTERVALS], stored[NEXT_RIDE]
    assert (test["planned_session_id"], evening["planned_session_id"]) == ("s_wp34ftpte1", INTERVALS_SESSION)
    assert test["load_basis"].value == evening["load_basis"].value == ride["load_basis"].value == "power"
    assert test["intensity_ratio"] == pytest.approx(test["weighted_power"] / PRIOR_FTP, abs=0.005)
    assert evening["intensity_ratio"] == pytest.approx(evening["weighted_power"] / PRIOR_FTP, abs=0.005)
    assert ride["intensity_ratio"] == pytest.approx(ride["weighted_power"] / TEST_FTP, abs=0.005)


def test_a_retransform_after_a_first_sync_changes_nothing(engine):
    """A first sync, then two full retransforms: every stored figure of every activity (load, basis,
    intensity, intent labels, interval analysis and adherence, zone minutes) is the same after each. The
    first retransform is the one that moved a test day before: the test's own FTP appeared on its day."""
    _sync(engine, again=False)
    first = _stored(engine)
    _sync(engine, again=True)
    second = _stored(engine)
    _sync(engine, again=True)
    assert first == second == _stored(engine)
    assert first[INTERVALS]["interval_adherence"]["applicable"] is True


def test_the_stored_adherence_is_the_live_one_on_the_test_day(engine, monkeypatch):
    """The activity page recomputes the evening's adherence against the plan (``_live_adherence``) on the
    anchors its own day is scored on: the test day's, so what it reads equals what the first sync stored."""
    _sync(engine, again=False)
    live = []
    real = execution._live_adherence

    def spy(*args, **kwargs):
        result = real(*args, **kwargs)
        live.append(result)
        return result

    monkeypatch.setattr(execution, "_live_adherence", spy)
    with session_scope(engine) as s:
        activity = s.execute(
            select(ActivityResult).join(RawActivity, ActivityResult.raw_activity_id == RawActivity.id)
            .where(RawActivity.provider_activity_id == INTERVALS)
        ).scalar_one()
        stored = activity.interval_adherence
        assert execution.build_activity_execution_report(s, activity, as_of=NEXT_DAY + dt.timedelta(days=30))
    ((adherence, fallback),) = live
    assert fallback is False
    assert stored["applicable"] is True
    assert json.loads(json.dumps(adherence)) == stored
