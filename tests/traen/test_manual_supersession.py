"""A device sync supersedes a self-report only when it is the same session (the bug hunt's WP8).

A self-report with no start time used to be superseded by ANY same-sport device activity
on its athlete day (BH-04): a 90-minute trainer ride vanished behind a 20-minute watch
commute, which then wore the ride's RPE, notes, fuelling and plan link. The rule now asks
for corroboration (``traen/sync/supersession.py``): a session the athlete named must be
the one the matcher linked the recording to, a time-less report's duration must agree, an
``other`` report must name the recording's kind, and a report two recordings could both be
is kept. Whatever is kept stays beside the recording, which carries the
``manual_overlap_kept`` anomaly.

The rest of the file is what supersession hands on (BH-11, BH-12, BH-84): the athlete's
record moves onto the recording and is the only rating it carries, a write on the retired
``man_`` key lands there too, and the retired key cannot be deleted from under it.

Fixtures follow the read-only census: Garmin listing rows with their real keys (``road_biking``
commutes of 15–25 minutes with no power, a ``walking`` and a ``yoga`` row under ``other``), the
dashboard tick's manual raw (no ``start_time``, a ``completion_claim``, a ``planned_session_id``)
and ``log_activity``'s, with and without a start time. The clock is Copenhagen midday.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import time_machine
from sqlalchemy import select, update

from tests.traen.activity_fixtures import add_raw, garmin_listing, sync_listing
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType
from traen.interactions.session_report_write import put_session_report
from traen.schemas.manual_activity import ManualActivityLog
from traen.schemas.session_report import SessionReportPatch
from traen.swim_load import swim_load
from traen.sync import session_reports
from traen.sync.manual import ManualLogError, log_manual_activity, materialize_completion
from traen.sync.service import SyncService
from traen.sync.supersession import (
    NAMED_DURATION_RATIO,
    durations_agree,
    plausibly_the_session,
    titles_comparable,
)
from traen.timezone import use_athlete_zone
from traen.transformers.matching import SHIFTED_DURATION_RATIO

SUBJECT = "wp8-supersession@example.invalid"
CPH = ZoneInfo("Europe/Copenhagen")
#: Wednesday 14 October 2026, midday on the athlete's clock (ISO week 2026-W42).
NOW = dt.datetime(2026, 10, 14, 12, 0, tzinfo=CPH)
KEPT = "manual_overlap_kept"

#: The week the ticked ride is planned in: a 90-minute Z2 ride on Wednesday the 14th.
_WEEK = """\
iso_week: "2026-W42"
sessions:
  - id: s_bike000042
    day: wed
    sport: bike
    title: Z2 Endurance Ride
    purpose: aerobic base
    prescription:
      description: Long aerobic ride.
      general_info:
        title: Z2 Ride
        purpose: aerobic base
        workout_type: endurance
        estimated_duration_minutes: 90.0
        difficulty: 4
      session_structure:
        - type: segment
          name: Steady Z2
          intent: work
          activity: ride
          prescription:
            mode: time
            time_minutes: 80.0
          targets:
            intensity:
              percent: 65.0
              of: ftp
"""


@pytest.fixture(autouse=True)
def _copenhagen_midday():
    with time_machine.travel(NOW, tick=False), use_athlete_zone("Europe/Copenhagen"), use_tool_caller("chat"):
        yield


@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


def _commute(activity_id: int, start_gmt: str, seconds: float = 1214.0) -> dict:
    """A watch-recorded bike commute: road_biking, no power meter, 15–25 minutes."""
    return garmin_listing(activity_id, start_gmt, type_key="road_biking", seconds=seconds, name="Copenhagen Cycling",
                          distance_m=seconds * 5.0, avg_hr=118.0)


def _run(activity_id: int, start_gmt: str, seconds: float) -> dict:
    return garmin_listing(activity_id, start_gmt, type_key="running", seconds=seconds, name="Copenhagen Running",
                          distance_m=seconds * 2.9, avg_hr=146.0)


def _swim(activity_id: int, start_gmt: str, *, timer: float, elapsed: float | None) -> dict:
    row = garmin_listing(activity_id, start_gmt, type_key="lap_swimming", seconds=timer * 60.0, name="Pool Swim",
                         distance_m=2000.0)
    if elapsed is None:
        del row["elapsedDuration"]
    else:
        row["elapsedDuration"] = elapsed * 60.0
    return row


def _retransform(athlete_id, key: str) -> None:
    with use_athlete(athlete_id), open_session() as s:
        raw = s.execute(select(RawActivity).where(RawActivity.provider_activity_id == key)).scalar_one()
        raw.processed = False
        SyncService(s, match_plan=True).transform_one(raw)


def _results(athlete_id) -> dict[str, ActivityResult]:
    """Every live result, keyed by its raw's provider key."""
    with use_athlete(athlete_id), open_session() as s:
        rows = s.execute(
            select(ActivityResult, RawActivity.provider_activity_id)
            .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        ).all()
        for a, _ in rows:
            s.expunge(a)
        return {key: a for a, key in rows}


def _superseded_by(athlete_id, key: str) -> str | None:
    with use_athlete(athlete_id), open_session() as s:
        return s.execute(
            select(RawActivity.superseded_by).where(RawActivity.provider_activity_id == key)
        ).scalar_one()


def _record_on(athlete_id) -> list[str]:
    """The provider key of the raw each stored record is attached to."""
    with use_athlete(athlete_id), open_session() as s:
        return sorted(s.execute(
            select(RawActivity.provider_activity_id)
            .join(SessionReport, SessionReport.raw_activity_id == RawActivity.id)
        ).scalars())


def _rows(payload: dict) -> list[dict]:
    lines = payload["activities"].splitlines()
    header = lines[0].split("\t")
    return [dict(zip(header, line.split("\t"), strict=True)) for line in lines[1:]]


# ── BH-04: corroboration, or both stand ─────────────────────────────────────


def test_a_timeless_trainer_ride_and_a_same_day_watch_commute_both_stand(athlete):
    """The hunt's P5, inverted: the 90-minute trainer ride keeps its load, RPE and record;
    the 20-minute commute keeps only what it measured, and says a self-report was kept."""
    with use_subject(SUBJECT):
        logged = tools.log_activity("bike", "Trainer intervals", "2026-10-13", 90, rpe=7, notes="hard intervals")
        tools.record_session_report(logged["activity_key"], {"carbs_g": 60})
    ride_load = _results(athlete)[logged["activity_key"]].load_score

    commute = sync_listing(athlete, _commute(21500000101, "2026-10-13 15:00:00"))

    assert _superseded_by(athlete, logged["activity_key"]) is None
    results = _results(athlete)
    assert set(results) == {logged["activity_key"], commute}
    ride, device = results[logged["activity_key"]], results[commute]
    assert (ride.duration_minutes, ride.load_score) == (90, ride_load)
    assert (ride.rpe, ride.athlete_notes) == (7, "hard intervals")
    assert (device.duration_minutes, device.rpe, device.feel, device.athlete_notes) == (20, None, None, None)
    assert device.planned_session_id is None  # no plan, and nothing carried one onto it
    assert KEPT in (device.anomalies or [])
    assert _record_on(athlete) == [logged["activity_key"]]  # the record stayed with its ride

    with use_subject(SUBJECT):
        listed = _rows(tools.recent_activities())
        detail = tools.activity_detail(commute)
    assert sorted(int(r["duration_min"]) for r in listed) == [20, 90]
    assert "session_report" not in detail and "athlete_notes" not in detail
    assert KEPT in detail["anomalies"]


def test_a_ticked_ride_is_kept_beside_a_commute_and_superseded_by_the_ride_itself(seed_coach_db):
    """The hunt's P5b, inverted. The tick names its planned session; a commute the matcher
    linked to that session on the calendar alone is not it; an 85-minute ride is."""
    seed_coach_db(weeks={"2026-W42": _WEEK})
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        tick = materialize_completion(s, "s_bike000042")
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        raw = s.execute(select(RawActivity).where(RawActivity.provider_activity_id == tick.activity_key)).scalar_one()
        claim, payload = raw.completion_claim, raw.raw_data
    # The tick's census shape: no start time, a claim, the plan link in the payload.
    assert claim and payload.get("start_time") is None and payload["planned_session_id"] == claim

    commute = sync_listing(DEFAULT_ATHLETE_ID, _commute(21500000102, "2026-10-14 06:30:00"))
    assert _superseded_by(DEFAULT_ATHLETE_ID, tick.activity_key) is None
    results = _results(DEFAULT_ATHLETE_ID)
    assert set(results) == {tick.activity_key, commute}
    assert results[tick.activity_key].duration_minutes == 90
    assert KEPT in (results[commute].anomalies or [])

    ride = sync_listing(DEFAULT_ATHLETE_ID, garmin_listing(21500000103, "2026-10-14 15:00:00", type_key="road_biking",
                                                      seconds=5100.0, name="Z2 Endurance", distance_m=45000.0,
                                                      avg_hr=131.0))
    assert _superseded_by(DEFAULT_ATHLETE_ID, tick.activity_key) == ride
    results = _results(DEFAULT_ATHLETE_ID)
    assert set(results) == {commute, ride}
    assert results[ride].planned_session_id == claim
    assert KEPT not in (results[ride].anomalies or [])


@pytest.mark.parametrize("minutes, superseded", [
    (55, True),    # cut short: 0.61 of the 90 planned — ±35 % kept it and counted the ride twice
    (145, True),   # run long: 1.61 of the plan
    (50, False),   # 0.56: below the matcher's band, the commute's side of it — both stand, flagged
    (155, False),  # 1.72: above it
])
def test_a_ticked_session_is_judged_by_the_matchers_band(seed_coach_db, minutes, superseded):
    """The review's decision (WP8; ``wiki/data-pipeline.md``,
    "The manual path"): a tick's minutes are the PLAN's, so the
    recording the matcher linked to the ticked session is that session when the matcher would
    take it for it — within 0.6x-1.67x of the planned minutes — not only within ±35 % of them."""
    seed_coach_db(weeks={"2026-W42": _WEEK})
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        tick = materialize_completion(s, "s_bike000042")
    ride = sync_listing(DEFAULT_ATHLETE_ID, garmin_listing(21500000120 + minutes, "2026-10-14 05:00:00",
                                                           type_key="road_biking", seconds=minutes * 60.0,
                                                           name="Z2 Endurance", distance_m=minutes * 500.0,
                                                           avg_hr=131.0))
    results = _results(DEFAULT_ATHLETE_ID)
    assert results[ride].planned_session_id is not None  # the matcher linked it to the ticked session
    if superseded:
        assert _superseded_by(DEFAULT_ATHLETE_ID, tick.activity_key) == ride
        assert set(results) == {ride} and KEPT not in (results[ride].anomalies or [])
    else:
        assert _superseded_by(DEFAULT_ATHLETE_ID, tick.activity_key) is None
        assert set(results) == {tick.activity_key, ride} and KEPT in (results[ride].anomalies or [])


def test_an_other_paddle_match_survives_a_watch_walk(athlete):
    """The hunt's P5c, inverted: `other` is a catch-all on both sides, so a 15-minute walk is
    not the paddle match, and neither is a walk as long as it."""
    with use_subject(SUBJECT):
        paddle = tools.log_activity("other", "Paddle match", "2026-10-13", 60, rpe=6, notes="tough match")
    short_walk = sync_listing(athlete, garmin_listing(21500000104, "2026-10-13 16:00:00", type_key="walking",
                                                      seconds=900.0, name="Copenhagen Walking", distance_m=1200.0,
                                                      avg_hr=95.0))
    long_walk = sync_listing(athlete, garmin_listing(21500000105, "2026-10-13 06:00:00", type_key="walking",
                                                     seconds=3480.0, name="Copenhagen Walking", distance_m=4600.0,
                                                     avg_hr=97.0))

    assert _superseded_by(athlete, paddle["activity_key"]) is None
    results = _results(athlete)
    assert set(results) == {paddle["activity_key"], short_walk, long_walk}
    for walk in (short_walk, long_walk):
        assert (results[walk].rpe, results[walk].athlete_notes) == (None, None)
        assert KEPT in (results[walk].anomalies or [])


def test_an_other_report_that_names_the_recordings_kind_is_superseded(athlete):
    """The `other` rule refuses a cross-kind match; it does not refuse the same session."""
    with use_subject(SUBJECT):
        yoga = tools.log_activity("other", "Yoga class", "2026-10-12", 60, rpe=3)
    device = sync_listing(athlete, garmin_listing(21500000106, "2026-10-12 16:00:00", type_key="yoga", seconds=3420.0,
                                                  name="Yoga", avg_hr=88.0))
    assert _superseded_by(athlete, yoga["activity_key"]) == device
    assert set(_results(athlete)) == {device}


def test_a_timeless_report_two_watch_runs_could_both_be_is_kept_beside_both(athlete):
    """One report, two recordings of a plausible length on its day: nothing says which one
    it was, so neither retires it."""
    morning = sync_listing(athlete, _run(21500000107, "2026-10-13 05:00:00", seconds=3300.0))
    with use_athlete(athlete), open_session() as s:
        # Past the duplicate guard, not confirmed distinct: the dashboard tick's shape.
        report = log_manual_activity(s, ManualActivityLog(
            sport="run", title="Easy run", date=dt.date(2026, 10, 13), duration_minutes=60, rpe=4,
            source="dashboard",
        ), allow_duplicate=True)
    evening = sync_listing(athlete, _run(21500000108, "2026-10-13 16:00:00", seconds=3720.0))

    assert _superseded_by(athlete, report.activity_key) is None
    assert set(_results(athlete)) == {morning, evening, report.activity_key}
    assert KEPT in (_results(athlete)[evening].anomalies or [])


def _pull(athlete_id, *listings: dict) -> list[str]:
    """One pull as the sync runs it: every listing row stored, then one transform pass over them all."""
    with use_athlete(athlete_id), open_session() as s:
        for listing in listings:
            add_raw(s, key=str(listing["activityId"]), raw_data=listing, processed=False)
        SyncService(s, match_plan=True).retransform()
    return [str(listing["activityId"]) for listing in listings]


def test_a_timeless_report_two_runs_in_one_pull_could_both_be_is_retired_by_neither(athlete):
    """The two runs above, arriving in one pull. The pass transforms the morning one first, while
    the evening one has no result yet, and the morning one alone used to look like the report's
    session: it retired the report and took the athlete's record."""
    with use_subject(SUBJECT):
        report = tools.log_activity("run", "Easy run", "2026-10-13", 60, rpe=4)["activity_key"]
    morning, evening = _pull(
        athlete,
        _run(21500000117, "2026-10-13 05:00:00", seconds=3300.0),
        _run(21500000118, "2026-10-13 16:00:00", seconds=3720.0),
    )

    assert _superseded_by(athlete, report) is None
    results = _results(athlete)
    assert set(results) == {morning, evening, report}
    assert KEPT in (results[morning].anomalies or []) and KEPT in (results[evening].anomalies or [])
    assert _record_on(athlete) == [report]


def test_the_one_run_in_a_pull_that_fits_a_timeless_report_still_retires_it(athlete):
    """The same pull with a 20-minute evening run, which is not the hour the report states: the
    morning run is the report's session once the pass has seen both, and the record moves onto it."""
    with use_subject(SUBJECT):
        report = tools.log_activity("run", "Easy run", "2026-10-13", 60, rpe=4)["activity_key"]
    morning, evening = _pull(
        athlete,
        _run(21500000119, "2026-10-13 05:00:00", seconds=3300.0),
        _run(21500000120, "2026-10-13 16:00:00", seconds=1200.0),
    )

    assert _superseded_by(athlete, report) == morning
    assert set(_results(athlete)) == {morning, evening}
    assert _record_on(athlete) == [morning]


def _short_evening_pull() -> tuple[dict, dict]:
    """The pull above, its listing rows only: an hour's morning run and a 20-minute evening run."""
    return (
        _run(21500000121, "2026-10-13 05:00:00", seconds=3300.0),
        _run(21500000122, "2026-10-13 16:00:00", seconds=1200.0),
    )


class _Died(BaseException):
    """The process dying between a pass's last batch commit and its verdicts after the pass."""


def test_a_pass_that_dies_before_its_verdict_leaves_the_waiting_recording_to_the_next(athlete, monkeypatch):
    """The morning run's verdict waits for the pass's end. A pass that dies first has committed
    the run, so it must commit it unprocessed: the next pass transforms it again and judges it."""
    with use_subject(SUBJECT):
        report = tools.log_activity("run", "Easy run", "2026-10-13", 60, rpe=4)["activity_key"]

    def dies(self):
        raise _Died

    with monkeypatch.context() as patched:
        patched.setattr(SyncService, "_judge_after_pass", dies)
        with pytest.raises(_Died):
            _pull(athlete, *_short_evening_pull())
    morning = "21500000121"
    assert _superseded_by(athlete, report) is None

    with use_athlete(athlete), open_session() as s:
        SyncService(s, match_plan=True).retransform()
    assert _superseded_by(athlete, report) == morning
    assert _record_on(athlete) == [morning]


def test_a_retransform_that_fails_after_its_verdict_waits_stays_queued(athlete, monkeypatch):
    """H-2. The morning run's verdict on a time-less report waits for the pass's end, and then a later
    step of the same transform fails (here the record move for a timed report it does take, as a lock
    timeout would). The savepoint restores the run's old result, and the waiting verdict must go with
    the rest of that transform: it used to stay queued, so the verdict after the pass judged the old
    result and marked the raw processed, and the failed retransform was never retried."""
    morning, evening = _pull(athlete, *_short_evening_pull())
    with use_athlete(athlete), open_session() as s:
        untimed = log_manual_activity(s, ManualActivityLog(
            sport="run", title="Easy run", date=dt.date(2026, 10, 13), duration_minutes=60, rpe=4,
            source="dashboard",
        ), allow_duplicate=True).activity_key
        timed = log_manual_activity(s, ManualActivityLog(
            sport="run", title="Easy run", date=dt.date(2026, 10, 13), start_time=dt.time(7, 0),
            duration_minutes=55, rpe=4, source="dashboard",
        ), allow_duplicate=True).activity_key
    repoint = session_reports.repoint_session_reports
    failures: list[str] = []

    def lock_timeout_once(db, activity, raws):
        if not failures:
            failures.append("lock timeout")
            raise RuntimeError("lock timeout")
        return repoint(db, activity, raws)

    monkeypatch.setattr("traen.sync.supersede.repoint_session_reports", lock_timeout_once)
    with use_athlete(athlete), open_session() as s:
        s.execute(update(RawActivity).where(RawActivity.provider == "garmin").values(processed=False))
        stats = SyncService(s, match_plan=True).retransform()

    assert failures and stats == {"transformed": 1, "transform_failed": 1}
    with use_athlete(athlete), open_session() as s:
        queued = s.execute(select(RawActivity.provider_activity_id).where(RawActivity.processed.is_(False))).scalars()
        assert list(queued) == [morning]
    assert _superseded_by(athlete, untimed) is None and _superseded_by(athlete, timed) is None

    with use_athlete(athlete), open_session() as s:  # the next pass transforms it again, and judges it
        assert SyncService(s, match_plan=True).retransform() == {"transformed": 1, "transform_failed": 0}
    assert _superseded_by(athlete, untimed) == morning and _superseded_by(athlete, timed) == morning
    assert set(_results(athlete)) == {morning, evening}


def test_the_verdict_after_the_pass_reads_the_report_as_it_is_now(athlete, monkeypatch):
    """Between the pass and its verdicts the athlete confirms the report a separate session (on
    another connection). The verdict reads the row as it is then, not as the pass loaded it."""
    with use_subject(SUBJECT):
        report = tools.log_activity("run", "Easy run", "2026-10-13", 60, rpe=4)["activity_key"]
    judge = SyncService._judge_after_pass

    def confirmed_first(self):
        with use_athlete(athlete), open_session() as other:
            raw = other.execute(select(RawActivity).where(RawActivity.provider_activity_id == report)).scalar_one()
            raw.raw_data = {**raw.raw_data, "confirmed_distinct": True}
            other.commit()
        judge(self)

    monkeypatch.setattr(SyncService, "_judge_after_pass", confirmed_first)
    _pull(athlete, *_short_evening_pull())
    assert _superseded_by(athlete, report) is None


def test_a_report_with_a_start_time_is_still_superseded_by_the_overlapping_recording(athlete):
    """A stated start time is corroboration of its own: the wall-clock overlap decides, as
    it always did, whatever the two durations."""
    with use_subject(SUBJECT):
        logged = tools.log_activity("run", "Tempo run", "2026-10-13", 30, start_time="07:00", rpe=6)
    device = sync_listing(athlete, _run(21500000109, "2026-10-13 05:05:00", seconds=3000.0))  # 07:05 local, 50 min
    assert _superseded_by(athlete, logged["activity_key"]) == device
    assert set(_results(athlete)) == {device}


@pytest.mark.parametrize("report, recording, type_key, same", [
    ("Paddle match", "Copenhagen Walking", "walking", False),
    ("Yoga class", "Yoga", "yoga", True),
    ("Morning walk", "Copenhagen Walking", "walking", True),
    ("Hike with the family", "Copenhagen Hiking", "hiking", True),
    ("Indoor climbing", "Indoor Rowing", "indoor_rowing", False),  # "indoor" names the setting
    ("Badminton", "Badminton", "other", True),  # no kind in the key: the same title words
    ("", "Yoga", "yoga", False),
])
def test_an_other_report_must_name_the_recordings_kind(report, recording, type_key, same):
    assert titles_comparable(report, recording, type_key) is same


@pytest.mark.parametrize("stated, recorded, agree", [
    (90, 20, False), (90, 59, True), (90, 58, False), (90, 121, True), (90, 122, False),
    (60, None, False), (None, 60, False),
])
def test_a_timeless_reports_duration_must_agree_within_35_percent(stated, recorded, agree):
    assert durations_agree(stated, recorded) is agree


@pytest.mark.parametrize("planned, recorded, plausible", [
    (90, 20, False), (90, 54, True), (90, 53, False), (90, 150, True), (90, 151, False),
    (60, None, False), (None, 60, False),
])
def test_a_named_sessions_duration_is_judged_by_the_matchers_band(planned, recorded, plausible):
    assert plausibly_the_session(planned, recorded) is plausible
    # One band, read from the matcher: a shifted day's claim and a tick's supersession agree.
    assert NAMED_DURATION_RATIO == SHIFTED_DURATION_RATIO


# ── BH-11: the record is the one rating the recording carries ───────────────


def test_a_corrected_rating_is_the_only_rating_and_a_clear_leaves_none(athlete):
    """The hunt's P9, inverted: logged at RPE 5, superseded, corrected to 8 on the device key,
    then cleared. No read ever shows the 5 again, and a retransform does not bring it back."""
    with use_subject(SUBJECT):
        logged = tools.log_activity("run", "Morning run", "2026-10-13", 50, rpe=5)
    device = sync_listing(athlete, _run(21500000110, "2026-10-13 05:30:00", seconds=3000.0))
    assert _superseded_by(athlete, logged["activity_key"]) == device
    assert _results(athlete)[device].rpe is None  # the record moved; the rating is not copied
    assert _record_on(athlete) == [device]

    with use_subject(SUBJECT):
        tools.record_session_report(device, {"session_rpe": 8})
        row = _rows(tools.recent_activities())[0]
        corrected = tools.activity_detail(device)
    assert row["rpe"] != "5" and corrected.get("rpe") != 5
    assert corrected["session_report"]["session_rpe"] == 8
    assert corrected["internal_load"]["session_rpe"] == 8.0

    with use_subject(SUBJECT):
        tools.record_session_report(device, {"session_rpe": None})
        cleared = tools.activity_detail(device)
    assert "internal_load" not in cleared and cleared.get("rpe") is None

    _retransform(athlete, device)
    assert _results(athlete)[device].rpe is None
    with use_subject(SUBJECT):
        assert "internal_load" not in tools.activity_detail(device)


def test_without_a_record_the_reported_set_log_and_words_are_still_carried(athlete):
    """The carry stops only where a record took over: a self-report with no record (an import,
    a direct log) still hands its account to the recording, and a retransform keeps it."""
    with use_athlete(athlete), open_session() as s:
        log_manual_activity(s, ManualActivityLog(
            sport="run", title="Long run", date=dt.date(2026, 10, 12), duration_minutes=95, rpe=6, feel=4,
            notes="windy coast road", source="import",
        ))
    device = sync_listing(athlete, _run(21500000111, "2026-10-12 07:00:00", seconds=5880.0))
    carried = _results(athlete)[device]
    assert (carried.rpe, carried.feel, carried.athlete_notes) == (6, 75, "windy coast road")
    _retransform(athlete, device)
    again = _results(athlete)[device]
    assert (again.rpe, again.feel, again.athlete_notes) == (6, 75, "windy coast road")


def test_a_record_written_later_on_the_recording_ends_the_carry(athlete):
    """The words are carried only while no record exists for the recording, and never
    refreshed past one: once the athlete writes on the device key, the next transform leaves
    the columns to the watch, so the record is the one home of what they said. (The rating
    resolver reads a carried RPE on a device row only while no record row exists, WP3.)"""
    with use_athlete(athlete), open_session() as s:
        log_manual_activity(s, ManualActivityLog(
            sport="run", title="Long run", date=dt.date(2026, 10, 12), duration_minutes=95, rpe=6, feel=4,
            notes="windy coast road", source="import",
        ))
    device = sync_listing(athlete, _run(21500000117, "2026-10-12 07:00:00", seconds=5880.0))
    assert (_results(athlete)[device].rpe, _results(athlete)[device].athlete_notes) == (6, "windy coast road")

    with use_subject(SUBJECT):
        tools.record_session_report(device, {"notes": "legs heavy after 15 km"})
    _retransform(athlete, device)
    rebuilt = _results(athlete)[device]
    assert (rebuilt.rpe, rebuilt.feel, rebuilt.athlete_notes) == (None, None, None)
    with use_subject(SUBJECT):
        assert tools.activity_detail(device)["session_report"]["notes"] == "legs heavy after 15 km"


def _carried_onto_a_recording(athlete) -> str:
    """A self-report with no record (an import: RPE 6, feel 4, notes) superseded by a watch run
    that rated the session 4 itself: the words are carried onto the recording's columns."""
    with use_athlete(athlete), open_session() as s:
        log_manual_activity(s, ManualActivityLog(
            sport="run", title="Long run", date=dt.date(2026, 10, 12), duration_minutes=95, rpe=6, feel=4,
            notes="windy coast road", source="import",
        ))
    device = sync_listing(athlete, _run(21500000119, "2026-10-12 07:00:00", seconds=5880.0),
                          detail={"summaryDTO": {"directWorkoutRpe": 40}})
    carried = _results(athlete)[device]
    assert (carried.rpe, carried.feel, carried.athlete_notes, carried.workout_rpe) == (6, 75, "windy coast road", 40)
    assert _record_on(athlete) == []
    return device


@pytest.mark.parametrize("field, column", [("session_rpe", "rpe"), ("notes", "athlete_notes"), ("feel", "feel")])
def test_a_word_carried_onto_a_recording_can_be_cleared_on_its_key(athlete, field, column):
    """The WP3 review's edge: the resolver reads a device row's carried RPE while its raw has no
    record row, and a null clear met the blank-form guard ("nothing was supplied"), so the
    athlete could not withdraw it. The clear now leaves a record row with that field empty on
    the recording, which ends the read, and drops the column's copy (the notes and feel are read
    off the columns); nothing is deleted, and the watch's own rating is what remains."""
    device = _carried_onto_a_recording(athlete)
    with use_subject(SUBJECT):
        cleared = tools.record_session_report(device, {field: None})
        listed = _rows(tools.recent_activities())[0]
        detail = tools.activity_detail(device)
    assert cleared["recorded"] is True
    assert getattr(_results(athlete)[device], column) is None  # the carried copy is gone
    assert _record_on(athlete) == [device]
    with use_athlete(athlete), open_session() as s:
        record = s.execute(select(SessionReport)).scalar_one()
        assert getattr(record, field) is None  # a record row, its cleared field empty
        manual = s.execute(select(RawActivity).where(RawActivity.provider == "manual")).scalar_one()
        assert manual.superseded_by == device and manual.raw_data[{"session_rpe": "rpe"}.get(field, field)]
    if field == "session_rpe":
        assert listed["rpe"] in ("", "4") and detail.get("rpe") in (None, 4.0)  # the watch's, or none
    elif field == "notes":
        assert listed["has_notes"] == "" and detail.get("athlete_notes") is None
    else:
        assert detail.get("feel") is None  # the watch recorded none

    _retransform(athlete, device)  # and it stays withdrawn: a record row ends the carry
    assert getattr(_results(athlete)[device], column) is None


def test_a_blank_form_on_a_recording_with_nothing_carried_still_writes_nothing(athlete):
    """The no-create guard stands where there is nothing to clear: a watch run the athlete never
    reported by hand, opened and saved blank, mints no record."""
    device = sync_listing(athlete, _run(21500000121, "2026-10-12 07:00:00", seconds=3600.0))
    with use_subject(SUBJECT):
        out = tools.record_session_report(device, {"session_rpe": None, "feel": None, "notes": None})
    assert out["recorded"] is False
    assert _record_on(athlete) == []


def test_the_watch_never_writes_the_athletes_rpe_column(athlete):
    """``ActivityResult.rpe`` is the athlete's 1-10 rating; the watch's own CR10 x 10 goes to
    ``workout_rpe`` and its feel to ``feel``. With a record on the recording nothing is
    carried, so the column stays empty whatever the watch said."""
    with use_subject(SUBJECT):
        logged = tools.log_activity("run", "Tempo", "2026-10-13", 45, rpe=7, feel=2, notes="hard")
    with use_athlete(athlete), open_session() as s:
        listing = _run(21500000118, "2026-10-13 06:00:00", seconds=2700.0)
        raw = RawActivity(provider="garmin", provider_activity_id=str(listing["activityId"]), raw_data=listing,
                          detail_data={"summaryDTO": {"directWorkoutRpe": 60, "directWorkoutFeel": 50}},
                          generated_by="sync", processed=False)
        s.add(raw)
        s.flush()
        SyncService(s, match_plan=True).transform_one(raw)
        device = raw.provider_activity_id
    assert _superseded_by(athlete, logged["activity_key"]) == device
    recorded = _results(athlete)[device]
    assert (recorded.rpe, recorded.workout_rpe, recorded.feel, recorded.athlete_notes) == (None, 60, 50, None)
    assert _record_on(athlete) == [device]  # the athlete's 7, feel 2 and words live in the record


# ── BH-12: the retired key's record ─────────────────────────────────────────


def test_a_report_on_a_superseded_key_lands_on_the_recording(athlete):
    """The hunt's P6, inverted: Claude holds the `man_` key, the watch syncs, the athlete then
    says the knee hurts. The write lands on the recording and every read shows it."""
    with use_subject(SUBJECT):
        logged = tools.log_activity("run", "Easy run", "2026-10-13", 40)
    device = sync_listing(athlete, _run(21500000112, "2026-10-13 06:00:00", seconds=2400.0))
    assert _superseded_by(athlete, logged["activity_key"]) == device

    with use_subject(SUBJECT):
        recorded = tools.record_session_report(
            logged["activity_key"], {"session_rpe": 4, "notes": "my knee hurts"},
        )
        listed = tools.list_interactions(since="2026-10-01")
        detail = tools.activity_detail(device)
    assert recorded["recorded"] is True and recorded["activity_key"] == device
    assert logged["activity_key"] in recorded["note"] and device in recorded["note"]  # the tool says so
    assert [r["activity_key"] for r in listed["session_reports"]] == [device]
    assert [(f["flag"], f["ref"], f["words"]) for f in listed["flags"]] == [("health", device, ["hurts"])]
    assert detail["session_report"]["session_rpe"] == 4
    assert _record_on(athlete) == [device]


def test_a_retired_key_resolves_to_its_own_athletes_recording(athlete):
    """The follow is a lookup by the recording's provider key, so it must stay inside the
    athlete's scope: another athlete's Garmin row under the same key is not this one's."""
    other = provision_user("wp8-other@example.invalid")
    sync_listing(other, _run(21500000116, "2026-10-13 06:00:00", seconds=2400.0))  # same key, the other athlete
    with use_subject(SUBJECT):
        logged = tools.log_activity("run", "Easy run", "2026-10-13", 40)
    device = sync_listing(athlete, _run(21500000116, "2026-10-13 06:00:00", seconds=2400.0))
    assert _superseded_by(athlete, logged["activity_key"]) == device

    with use_subject(SUBJECT):
        recorded = tools.record_session_report(logged["activity_key"], {"notes": "sore calf"})
    assert recorded["activity_key"] == device
    with use_athlete(athlete), open_session() as s:
        mine = s.execute(select(RawActivity.id).where(RawActivity.provider_activity_id == device)).scalar_one()
        assert s.execute(select(SessionReport.raw_activity_id)).scalars().all() == [mine]
    assert _record_on(other) == []


def test_a_merge_carries_every_field_a_record_holds():
    """``_merge_records`` folds a fixed list of fields: a column added to the record later
    and not to the list would be dropped by every merge without a word."""
    bookkeeping = {
        "id", "athlete_id", "raw_activity_id", "source", "updated_by", "created_at", "updated_at",
        "detached_from_key", "detached_from_session", "detached_at", "words_at",
    }
    columns = {column.key for column in SessionReport.__table__.columns}
    assert {*session_reports._RECORD_FIELDS, *session_reports._HARDEST_PART} == columns - bookkeeping


def test_a_merge_takes_the_hardest_part_from_one_record():
    """D308: the label's record gives all three answers, a later record's lone answer none, and with no
    label anywhere the latest answer stands."""
    def record(day, **said):
        return SessionReport(updated_at=dt.datetime(2026, 10, day, tzinfo=dt.UTC), source="dashboard", **said)

    def merged(target, *sources):
        session_reports._merge_records(target, list(sources))
        return target.effort_label, target.fresh, target.minutes_in_reserve

    hard = {"effort_label": "hard", "fresh": False, "minutes_in_reserve": 20}
    assert merged(record(13, **hard), record(14, effort_label="all_out")) == ("all_out", None, None)
    assert merged(record(13, **hard), record(14, fresh=True)) == ("hard", False, 20)
    assert merged(record(13, fresh=False), record(14, minutes_in_reserve=5)) == (None, None, 5)


def test_a_merge_keeps_when_words_were_last_written():
    """A rating given later moves the record's own stamp, not this one; a merge writes no words."""
    def record(day, words=None, **said):
        return SessionReport(updated_at=dt.datetime(2026, 10, day, tzinfo=dt.UTC), source="dashboard",
                             words_at=words and dt.datetime(2026, 10, words, tzinfo=dt.UTC), **said)

    target = record(15, 12, notes="first", session_rpe=7)
    session_reports._merge_records(target, [record(14, 13, gi_note="later"), record(13, session_rpe=5)])
    assert target.words_at == dt.datetime(2026, 10, 13, tzinfo=dt.UTC)
    bare = record(13, session_rpe=5)
    session_reports._merge_records(bare, [record(14, session_rpe=6)])
    assert bare.words_at is None


def test_two_records_merge_field_by_field_the_latest_write_winning(athlete):
    """The athlete wrote on the recording first, then on a self-report of the same session;
    when the recording supersedes it, the two records become one and neither is lost."""
    device = sync_listing(athlete, _run(21500000113, "2026-10-13 06:00:00", seconds=3600.0))
    with use_subject(SUBJECT):
        tools.record_session_report(device, {"carbs_g": 30, "notes": "first words"})
    with use_athlete(athlete), open_session() as s:
        manual = log_manual_activity(s, ManualActivityLog(
            sport="run", title="Easy run", date=dt.date(2026, 10, 13), duration_minutes=60, source="dashboard",
        ), allow_duplicate=True)
    with use_athlete(athlete), open_session() as s:
        put_session_report(s, manual.activity_key, SessionReportPatch(session_rpe=6, notes="later words"),
                           source="dashboard")
    with use_athlete(athlete), open_session() as s:
        stamps = dict(s.execute(
            select(RawActivity.provider_activity_id, SessionReport.updated_at)
            .join(SessionReport, SessionReport.raw_activity_id == RawActivity.id)
        ).all())
    assert stamps[manual.activity_key] > stamps[device]  # the self-report's record is the later write

    _retransform(athlete, device)  # a late FIT, a re-score: the recording meets the self-report
    assert _superseded_by(athlete, manual.activity_key) == device

    with use_subject(SUBJECT):
        merged = tools.activity_detail(device)["session_report"]
    assert (merged["session_rpe"], merged["notes"], merged["fuelling"]["carbs_g"]) == (6, "later words", 30)
    with use_athlete(athlete), open_session() as s:
        assert len(s.execute(select(SessionReport)).scalars().all()) == 2  # nothing deleted
        moved_stamp = s.execute(
            select(SessionReport.updated_at)
            .join(RawActivity, RawActivity.id == SessionReport.raw_activity_id)
            .where(RawActivity.provider_activity_id == device)
        ).scalar_one()
    assert moved_stamp == stamps[manual.activity_key]  # the athlete's latest write, not the sync's


# ── BH-84: the retired key cannot be deleted from under the recording ───────


def test_deleting_a_superseded_self_report_is_refused_and_names_the_recording(athlete):
    with use_subject(SUBJECT):
        logged = tools.log_activity("run", "Easy run", "2026-10-13", 40, rpe=4)
    device = sync_listing(athlete, _run(21500000114, "2026-10-13 06:00:00", seconds=2400.0))
    assert _superseded_by(athlete, logged["activity_key"]) == device

    with use_subject(SUBJECT), pytest.raises(ManualLogError, match=device):
        tools.delete_logged_activity(logged["activity_key"])
    with use_athlete(athlete), open_session() as s:
        assert s.execute(
            select(RawActivity).where(RawActivity.provider_activity_id == logged["activity_key"])
        ).scalar_one() is not None


# ── the true same-session case still supersedes ─────────────────────────────


def test_a_logged_run_and_its_own_recording_still_count_once(athlete):
    """Device data wins on the measurements, as ever: the watch's run retires the self-report
    of the same run, carries the record, and a retransform leaves one activity."""
    with use_subject(SUBJECT):
        logged = tools.log_activity("run", "Easy run", "2026-10-12", 60, rpe=3, notes="easy")
    device = sync_listing(athlete, _run(21500000115, "2026-10-12 06:00:00", seconds=3550.0))
    assert _superseded_by(athlete, logged["activity_key"]) == device
    assert set(_results(athlete)) == {device}
    assert _record_on(athlete) == [device]
    with use_athlete(athlete), open_session() as s:
        s.execute(update(RawActivity).values(processed=False))
    with use_athlete(athlete), open_session() as s:
        SyncService(s, match_plan=True).retransform()
    assert set(_results(athlete)) == {device}


# ── A paused swim: the timer and the clock are one session (D146) ──────────────


@pytest.mark.parametrize("timer, elapsed, logged", [
    (40, 75, 75),  # the clock agrees
    (6, 78, 78),
    (40, 75, 40),  # the timer still does
])
def test_a_paused_swim_logged_in_full_is_one_session(athlete, timer, elapsed, logged):
    with use_subject(SUBJECT):
        report = tools.log_activity("swim", "Pool swim", "2026-10-13", logged)
    device = sync_listing(athlete, _swim(21500000601, "2026-10-13 05:00:00", timer=timer, elapsed=elapsed))
    assert _superseded_by(athlete, report["activity_key"]) == device
    results = _results(athlete)
    assert set(results) == {device}
    assert results[device].load_score == swim_load(elapsed * 60.0)


def test_the_clock_a_detail_fills_corroborates_as_the_listings_does(athlete):
    with use_subject(SUBJECT):
        report = tools.log_activity("swim", "Pool swim", "2026-10-13", 75)
    device = sync_listing(athlete, _swim(21500000602, "2026-10-13 05:00:00", timer=40, elapsed=None),
                          detail={"summaryDTO": {"elapsedDuration": 4500.0}})
    assert _superseded_by(athlete, report["activity_key"]) == device


def test_a_timed_swim_report_that_starts_after_the_timers_end_is_inside_the_clock(athlete):
    with use_subject(SUBJECT):
        report = tools.log_activity("swim", "Pool swim", "2026-10-13", 75, start_time="07:50")
    device = sync_listing(athlete, _swim(21500000603, "2026-10-13 05:00:00", timer=40, elapsed=75))  # 07:00 local
    assert _superseded_by(athlete, report["activity_key"]) == device


@pytest.mark.parametrize("elapsed", [46_000.0, 720.5, None])
def test_a_clock_past_the_sanity_bound_corroborates_nothing(athlete, elapsed):
    """A report at 10:30 that only such a clock would reach, on a 07:00 swim of 40 timer minutes."""
    with use_subject(SUBJECT):
        report = tools.log_activity("swim", "Pool swim", "2026-10-13", 600, start_time="10:30")
    device = sync_listing(athlete, _swim(21500000604, "2026-10-13 05:00:00", timer=40, elapsed=elapsed))
    assert _superseded_by(athlete, report["activity_key"]) is None
    assert _results(athlete)[device].load_score == swim_load(2400.0)


@pytest.mark.parametrize("start_time, minutes", [(None, 75), ("07:50", 75)])
def test_a_paused_runs_clock_corroborates_nothing(athlete, start_time, minutes):
    with use_subject(SUBJECT):
        report = tools.log_activity("run", "Run", "2026-10-13", minutes, start_time=start_time)
    listing = _run(21500000605, "2026-10-13 05:00:00", seconds=2400.0) | {"elapsedDuration": 4500.0}
    sync_listing(athlete, listing)
    assert _superseded_by(athlete, report["activity_key"]) is None


def test_a_swim_logged_after_its_recording_meets_the_whole_clock(athlete):
    sync_listing(athlete, _swim(21500000606, "2026-10-13 05:00:00", timer=40, elapsed=75))
    log = ManualActivityLog(sport="swim", title="Pool swim", date=dt.date(2026, 10, 13), duration_minutes=75,
                            start_time="07:50", source="mcp")
    with use_athlete(athlete), open_session() as s, pytest.raises(ManualLogError):
        log_manual_activity(s, log)


def test_a_run_logged_after_its_recording_meets_the_timer_alone(athlete):
    sync_listing(athlete, _run(21500000607, "2026-10-13 05:00:00", seconds=2400.0) | {"elapsedDuration": 4500.0})
    log = ManualActivityLog(sport="run", title="Run", date=dt.date(2026, 10, 13), duration_minutes=75,
                            start_time="07:50", source="mcp")
    with use_athlete(athlete), open_session() as s:
        assert log_manual_activity(s, log)


def test_the_kept_pairs_read_meets_a_swim_by_the_syncs_clock(athlete):
    """``overlaps`` is one definition for the sync and this read, the clock included."""
    from traen.analytics.sync_health import kept_overlaps

    with use_subject(SUBJECT):
        report = tools.log_activity("swim", "Pool swim", "2026-10-13", 20, start_time="07:50")
    device = sync_listing(athlete, _swim(21500000608, "2026-10-13 05:00:00", timer=40, elapsed=None))
    day = dt.date(2026, 10, 13)
    with use_athlete(athlete), open_session() as s:
        assert kept_overlaps(s, start=day, end=day) == []
        raw = s.execute(select(RawActivity).where(RawActivity.provider_activity_id == device)).scalar_one()
        raw.detail_data = {"summaryDTO": {"elapsedDuration": 4500.0}}
        s.flush()
        pairs = kept_overlaps(s, start=day, end=day)
    assert [(p.report_key, p.recording_key) for p in pairs] == [(report["activity_key"], device)]


@pytest.mark.parametrize("named, recorded, clock, same", [
    (True, 25, 78, True),
    (True, 25, None, False),
    (True, 78, 300, True),
    (False, 40, 75, True),
    (False, 40, 160, False),
])
def test_either_of_a_recordings_two_clocks_agreeing_is_agreement(named, recorded, clock, same):
    from traen.sync.supersession import uncorroborated

    why = uncorroborated(
        sport=SportType.SWIM, timed=False, named_links=("s",) if named else (), matched_link=None,
        recording_link="s", report_minutes=75, recording_minutes=recorded, recording_clock_minutes=clock,
        report_title=None, recording_title=None, type_key=None,
    )
    assert (why is None) is same


def test_a_detached_reports_pickup_reads_a_swims_clock():
    from traen.sync.supersession import is_the_planned_session

    judged = dict(sport=SportType.SWIM, planned_minutes=75, planned_title="Swim", minutes=25, title=None,
                  type_key=None)
    assert is_the_planned_session(**judged, clock_minutes=78)
    assert not is_the_planned_session(**judged)


#: A 07:00 recording and a timed log that meets its clock alone, of another length than it.
_SEPARATE_IN_A_PAUSE = pytest.mark.parametrize("timer, elapsed, start_time, logged", [
    (45, 180, "09:15", 30),  # saved three hours after its start
    (45, 630, "15:00", 60),  # saved ten and a half hours after
    (6, 78, "07:20", 50),
    (40, 75, "07:40", 20),  # at the timer's end exactly
], ids=["saved after 3 h", "saved after 10.5 h", "6 in 78", "at the timer's end"])


@_SEPARATE_IN_A_PAUSE
def test_a_separate_timed_swim_inside_a_pause_is_kept_and_flagged(athlete, timer, elapsed, start_time, logged):
    with use_subject(SUBJECT):
        report = tools.log_activity("swim", "Pool swim", "2026-10-13", logged, start_time=start_time)
    device = sync_listing(athlete, _swim(21500000610, "2026-10-13 05:00:00", timer=timer, elapsed=elapsed))
    _retransform(athlete, device)  # judged again on every transform
    assert _superseded_by(athlete, report["activity_key"]) is None
    results = _results(athlete)
    assert set(results) == {report["activity_key"], device}
    assert results[report["activity_key"]].load_score == swim_load(logged * 60.0)
    assert KEPT in (results[device].anomalies or [])


@_SEPARATE_IN_A_PAUSE
def test_a_separate_timed_swim_logged_into_a_recordings_pause_is_taken_and_flagged(
    athlete, timer, elapsed, start_time, logged
):
    """The duplicate guard and the kept pairs follow the rule: taken, and the pair is named."""
    from traen.analytics.sync_health import kept_overlaps

    device = sync_listing(athlete, _swim(21500000611, "2026-10-13 05:00:00", timer=timer, elapsed=elapsed))
    with use_subject(SUBJECT):
        report = tools.log_activity("swim", "Pool swim", "2026-10-13", logged, start_time=start_time)
        listed = _rows(tools.recent_activities())
    day = dt.date(2026, 10, 13)
    with use_athlete(athlete), open_session() as s:
        pairs = kept_overlaps(s, start=day, end=day)
    assert [(p.report_key, p.recording_key) for p in pairs] == [(report["activity_key"], device)]
    assert all(row["may_double_count"] for row in listed)
    _retransform(athlete, device)
    assert _superseded_by(athlete, report["activity_key"]) is None
    assert KEPT in (_results(athlete)[device].anomalies or [])


@pytest.mark.parametrize("timer, elapsed, start_time, logged", [
    (40, 75, "07:00", 75),  # the timer's overlap corroborates by itself
    (40, 75, "07:50", 75),  # the clock's, with the clock's length
    (40, 75, "07:39", 20),  # started while the timer ran: whatever the two lengths
    (40, 75, "06:50", 20),
])
def test_a_timed_log_of_the_paused_swim_still_merges(athlete, timer, elapsed, start_time, logged):
    with use_subject(SUBJECT):
        report = tools.log_activity("swim", "Pool swim", "2026-10-13", logged, start_time=start_time)
    device = sync_listing(athlete, _swim(21500000612, "2026-10-13 05:00:00", timer=timer, elapsed=elapsed))
    assert _superseded_by(athlete, report["activity_key"]) == device
    assert set(_results(athlete)) == {device}
