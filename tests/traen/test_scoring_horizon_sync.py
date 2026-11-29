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
import time_machine
from sqlalchemy import select

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.candidate_fixtures import add_candidate
from tests.traen.engines import create_db_engine
from tests.traen.plan_seed import seed_session
from tests.traen.test_activity_flag_rescore import _FTP_WEEK, FTP_DAY, FTP_TEST, _ftp_ride
from tests.traen.transformers.fit_factory import make_bike_fit_data
from traen.analytics import execution
from traen.analytics.overview.collect import collect
from traen.analytics.overview.fixed_load import yardstick
from traen.analytics.prediction.models import PredictionRecord
from traen.analytics.prediction.scoring import anchors_changed
from traen.analytics.zones_view import anchor_reader, anchor_snapshot, build_threshold_dict, scoring_horizon
from traen.coach.write.revisions import latest_revision_prediction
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
    the test on its own 285. Each intensity is its normalised power over that FTP, and each load the source
    formula on it (TSS = hours x IF^2 x 100, Friel 2009): the 40-min test on 280, the hour's ride on 285."""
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
    assert test["load_score"] == pytest.approx(2400 / 3600 * (test["weighted_power"] / PRIOR_FTP) ** 2 * 100, abs=0.5)
    assert ride["load_score"] == pytest.approx(3600 / 3600 * (ride["weighted_power"] / TEST_FTP) ** 2 * 100, abs=0.5)


def test_an_ftp_declared_on_the_test_day_scores_that_day(engine):
    """The stated asymmetry: an FTP the athlete declares on the test day, naming the test's recording, is a
    stored candidate dated that day, so it scores the test and the evening's session itself (its 285 W),
    where the test's own extraction only reaches the next day. Without it both read the 280 W (above)."""
    from traen.analytics.threshold_state.declare import declare_threshold_value

    _sync(engine, again=False)
    with time_machine.travel(EVENING, tick=False):
        with session_scope(engine) as s:
            declare_threshold_value(s, sport="bike", anchor="ftp", value=TEST_FTP, protocol="ftp_20min",
                                    activity_key=FTP_TEST, via="test")
        _sync(engine, again=True)
    stored = _stored(engine)
    for key in (FTP_TEST, INTERVALS):
        assert stored[key]["intensity_ratio"] == pytest.approx(stored[key]["weighted_power"] / TEST_FTP, abs=0.005)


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


#: The evening of the test day, when the plan is written: after the 16:00 test.
EVENING = dt.datetime(2026, 6, 10, 20, 0, tzinfo=timezone.utc)
_TICKED_RUN = (
    "        - type: segment\n"
    "          intent: work\n"
    "          name: main\n"
    "          prescription: {mode: distance, distance_meters: 8000}\n"
    "          targets: {intensity: {percent: 90, of: threshold_pace}}\n"
)


def test_a_tick_on_a_run_test_day_times_its_distance_on_the_pace_before_the_day(seed_coach_db):
    """A threshold-pace test at 07:00 sets 4.1 m/s over the 4.0 on file; the evening's planned 8 km at
    90 % is ticked done. Its frozen load times the 8 km on the 4.0 m/s from before the day, as the transform
    scores the completion: 8000 / 3.6 m/s is 2222 s, 0.617 h x 0.9^2 x 100 = 50.0 (on 4.1 it would be 48.8).
    The threshold now is the test's, which the next day is scored on."""
    from tests.traen.analytics.threshold_state.evidence_fixtures import protocol_activity
    from traen.enums import SportType
    from traen.sync.manual import materialize_completion

    seed_coach_db(weeks={"2026-W24": week_yaml("2026-W24", [endurance_session(
        sport="run", day="wed", minutes=None, workout_type="threshold", sid="s_horizonrun",
        title="8 km at 90 %", structure_yaml=_TICKED_RUN)])})
    engine = create_db_engine()
    with session_scope(engine) as s:
        add_candidate(s, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.0, "m/s", FTP_DAY - dt.timedelta(days=14))
        protocol_activity(s, sport=SportType.RUN, protocol_id="threshold_pace_30min", main_duration_seconds=1800,
                          channel="speed", main_value=4.1, started_at=dt.datetime(2026, 6, 10, 7, 0))
    with time_machine.travel(EVENING, tick=False), session_scope(engine) as s:
        assert build_threshold_dict(s)["threshold_speed"] == pytest.approx(4.1)
        key = materialize_completion(s, "s_horizonrun").activity_key
        load = s.execute(
            select(ActivityResult.load_score).join(RawActivity, ActivityResult.raw_activity_id == RawActivity.id)
            .where(RawActivity.provider_activity_id == key)
        ).scalar_one()
    engine.dispose()
    assert load == pytest.approx(8000 / 3.6 / 3600 * 0.81 * 100, abs=0.1)


def test_the_overview_on_the_test_day_reads_the_test_everywhere(engine):
    """The evening of the test, the overview's fixed yardstick, its status table and its zone tables all
    read the 285 W the test set: the threshold now, which every later session is scored on. The test's
    own stored load, scored on the 280 W before its day, does not move what the page calls the FTP."""
    _sync(engine, again=False)
    with time_machine.travel(EVENING, tick=False), session_scope(engine) as s:
        data = collect(s, curves=False)
    (served,) = [system for system in data.served_zones if system.of == "ftp"]
    assert yardstick(data).ftp_w == data.anchor_status[AnchorId.FTP].anchor.value == served.threshold == TEST_FTP
_HR_RIDE = (
    "        - type: segment\n"
    "          intent: work\n"
    "          name: main\n"
    "          prescription: {mode: time, time_minutes: 60}\n"
    "          targets: {intensity: {percent: 80.0, of: lthr_bike}}\n"
)


@pytest.fixture
def first_test(monkeypatch, seed_coach_db):
    """An athlete with no FTP on file whose first FTP test (285 W) is synced on its day."""
    fits = {f"fit-{FTP_TEST}".encode(): _ftp_ride()}
    monkeypatch.setattr("traen.sync.transform.parse_fit", lambda blob: fits[blob])
    seed_coach_db(weeks={"2026-W24": _FTP_WEEK})
    engine = create_db_engine()
    with session_scope(engine) as s:
        s.add(_raw(FTP_TEST, dt.datetime(2026, 6, 10, 16, 0), "FTP test", 40, 218.0,
                   detail_data={"summaryDTO": {"directWorkoutRpe": 90}}))
    _sync(engine, again=False)
    yield engine
    engine.dispose()


def test_a_plan_written_after_a_first_ftp_test_forecasts_tomorrows_hr_ride_on_power(first_test):
    """The evening of a first FTP test, a plan write reads one snapshot: tomorrow's HR-targeted ride is
    forecast on power at the 285 W the test set (the sync will score it so), and a ride written for tonight
    on HR, as tonight's activity is scored on the day's own horizon, with no FTP before it. Neither record
    later reads an "anchors changed since" note: each was read on the anchors its day is scored on."""
    with time_machine.travel(EVENING, tick=False):
        with session_scope(first_test) as s:
            snapshot = anchor_snapshot(s, as_of=FTP_DAY)
        assert (snapshot.instrument.bike, snapshot.anchors["ftp"].value) == ("power", TEST_FTP)
        assert snapshot.for_day(NEXT_DAY) is snapshot
        assert snapshot.for_day(FTP_DAY - dt.timedelta(days=1)) is snapshot  # a past session: the threshold now
        tonight = snapshot.for_day(FTP_DAY)
        assert tonight.instrument.bike == "hr" and "ftp" not in tonight.anchors
        for sid, day in (("s_horizonthu", "thu"), ("s_horizonwed", "wed")):
            seed_session(endurance_session(sport="bike", day=day, minutes=60, workout_type="endurance", sid=sid,
                                           title=f"HR ride {day}", structure_yaml=_HR_RIDE),
                         week="2026-W24", read_anchors=anchor_reader(first_test))
    with session_scope(first_test) as s:
        ride = PredictionRecord.model_validate(latest_revision_prediction(s, "s_horizonthu"))
        evening = PredictionRecord.model_validate(latest_revision_prediction(s, "s_horizonwed"))
        assert (ride.inputs.instrument, ride.inputs.anchors["ftp"].value) == ("power", TEST_FTP)
        assert "hr_mapped_to_power" in ride.load.basis
        assert evening.inputs.instrument == "hr" and "ftp" not in evening.inputs.anchors
        assert "hr_mapped_to_power" not in evening.load.basis
        for record, day in ((ride, NEXT_DAY), (evening, FTP_DAY)):
            assert anchors_changed(record, "bike", build_threshold_dict(s, as_of=scoring_horizon(day))) is None


#: A day with no activity, and its first FTP test at the protocol lookback's edge: the window that ends at
#: the day's scoring horizon starts a day earlier than the one that ends now (``candidates._window``).
EDGE_DAY = dt.date(2026, 7, 1)
EDGE_TEST = dt.datetime(2026, 4, 1, 17, 0)


def test_a_ride_written_for_tonight_is_stored_on_its_own_set_at_the_lookback_edge(seed_coach_db):
    """No activity today, and a first FTP test 91 days ago: the threshold now no longer holds it, while the
    set tonight's ride is scored on still does, at its age's aging band. A ride written for tonight is stored
    on that set, power and the test's 285 W, because a write reads the read day's own set always; a reader
    that skips it when nothing started today costs the ride on the threshold now, which is accepted for
    display (``zones_view.anchor_snapshot``)."""
    from tests.traen.analytics.threshold_state.evidence_fixtures import protocol_activity
    from traen.analytics.threshold_state.config import PROTOCOL_LOOKBACK_DAYS
    from traen.enums import SportType

    assert (EDGE_DAY - EDGE_TEST.date()).days == PROTOCOL_LOOKBACK_DAYS + 1
    seed_coach_db(weeks={})
    engine = create_db_engine()
    with session_scope(engine) as s:
        protocol_activity(s, sport=SportType.BIKE, protocol_id="ftp_20min", main_duration_seconds=1200,
                          channel="power", main_value=300.0, started_at=EDGE_TEST)
    with time_machine.travel(dt.datetime.combine(EDGE_DAY, dt.time(12, 0), tzinfo=timezone.utc), tick=False):
        with session_scope(engine) as s:
            assert build_threshold_dict(s).get("ftp") is None
            assert build_threshold_dict(s, as_of=scoring_horizon(EDGE_DAY))["ftp"] == TEST_FTP
        seed_session(endurance_session(sport="bike", day="wed", minutes=60, workout_type="endurance",
                                       sid="s_horizonedg", title="HR ride tonight", structure_yaml=_HR_RIDE),
                     week="2026-W27", read_anchors=anchor_reader(engine))
    with session_scope(engine) as s:
        record = PredictionRecord.model_validate(latest_revision_prediction(s, "s_horizonedg"))
        assert (record.inputs.instrument, record.inputs.anchors["ftp"].value) == ("power", TEST_FTP)
        assert anchors_changed(record, "bike", build_threshold_dict(s, as_of=scoring_horizon(EDGE_DAY))) is None
    engine.dispose()
