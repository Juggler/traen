"""``sync_status``'s completeness findings agree with the reads they speak for (bug hunt WP5).

Claude is told to read ``sync_status`` before trusting an empty window, so a finding that
contradicts the other published reads sends it the wrong way:

- **PLANNED_NOT_RECORDED** (BH-32) used a private same-day, same-sport rule. A session done a day
  late, which ``week_review`` counts as completed through the sync's date-shifted link, was reported
  missing ("ask before assuming"); a commute on the day of a planned ride made the ride "recorded"
  while ``week_review`` reads it as missed. It now reads the week matcher's executed sessions, as
  the past/done guard does (``traen.analytics.executed_sessions``).
- **TRANSFORM_BACKLOG** (BH-33) counted every unprocessed raw, so the re-score queue a
  ``declare_threshold`` leaves (raws re-flagged, results still served) read as half a year of
  sessions "absent from load" and ``ok: false``. The backlog is raws with no result; the queue is
  an info-level RESCORE_QUEUED.
- **SILENT_SYNC** (BH-55) counted any observed metric, so a scale weigh-in every other day hid a
  watch left in a drawer. Only the watch's own channels count now.

Every test runs on a Copenhagen athlete at a Copenhagen-zoned midday (Wednesday 14 October 2026),
through the published tool functions.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import time_machine

from tests.traen.activity_fixtures import add_activity
from tests.traen.plan_seed import seed_week
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.models import RawActivity, SyncRun, WellnessMetric, WellnessObservation, WellnessStatus
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType

SUBJECT = "wp5-sync-status@example.invalid"
CPH = ZoneInfo("Europe/Copenhagen")
NOON = dt.datetime(2026, 10, 14, 12, 0, tzinfo=CPH)  # a Wednesday
TODAY = NOON.date()
WEEK = "2026-W41"  # Monday 5 October .. Sunday 11 October: inside the 14-day lookback

_VOCABULARY = {"run": ("tempo", "run"), "bike": ("endurance", "ride")}


def _session(sid: str, day: str, sport: str, title: str, minutes: float) -> str:
    workout_type, activity = _VOCABULARY[sport]
    return f"""\
  - id: {sid}
    day: {day}
    sport: {sport}
    title: "{title}"
    purpose: steady aerobic
    prescription:
      description: steady
      general_info:
        title: "{title}"
        purpose: steady aerobic
        workout_type: {workout_type}
        estimated_duration_minutes: {minutes}
        difficulty: 3
      session_structure:
        - type: segment
          name: Main
          intent: work
          activity: {activity}
          prescription:
            mode: time
            time_minutes: {minutes}
"""


@pytest.fixture
def athlete():
    athlete_id = provision_user(SUBJECT)
    with use_athlete(athlete_id), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
        # A completed sync an hour ago, so the mirror itself is fresh.
        s.add(SyncRun(window_start=TODAY, window_end=TODAY, status="ok",
                      completed_at=NOON.astimezone(dt.UTC) - dt.timedelta(hours=1)))
    with time_machine.travel(NOON, tick=False):
        yield athlete_id


@pytest.fixture(autouse=True)
def _names_its_surface():
    with use_tool_caller("mcp"):
        yield


def _device_activity(athlete, key: str, started_local: dt.datetime, *, sport: SportType, minutes: int,
                     km: float, link: str | None = None, ingested: dt.datetime | None = None) -> None:
    with use_athlete(athlete), open_session() as s:
        add_activity(s, started_local.astimezone(dt.UTC).replace(tzinfo=None), sport=sport, minutes=minutes, key=key,
                     raw_data={"activityId": key},
                     raw_fields={"ingested_at": ingested or started_local + dt.timedelta(hours=2)},
                     distance_km=km, load_score=50.0, planned_session_id=link)


def _findings(status: dict) -> dict[str, dict]:
    return {f["code"]: f for f in status.get("findings", [])}


def _adherence(status: dict) -> dict[str, dict]:
    """The findings about the athlete's sessions, listed apart from the sync's and never in ``ok``
    (the toolkit evaluation's #10)."""
    return {f["code"]: f for f in status.get("adherence", [])}


def test_a_session_done_a_day_late_is_not_reported_missing(athlete):
    """Tuesday's tempo run, done on Wednesday: the sync's matcher wrote its date-shifted link, and
    ``week_review`` counts the session completed. ``sync_status`` said it was never recorded."""
    from traen.plan.match_source import prescribed_sessions_for_date

    with use_subject(SUBJECT):
        seed_week(f'iso_week: "{WEEK}"\nsessions:\n' + _session("s_wp5shift01", "tue", "run", "Tempo Run", 50.0),
                  base_revision="new", reason="the week under review")
    with use_athlete(athlete), open_session() as s:
        link = prescribed_sessions_for_date(s, dt.date(2026, 10, 6))[0]["id"]
    _device_activity(athlete, "9900005001", dt.datetime(2026, 10, 7, 7, 0, tzinfo=CPH), sport=SportType.RUN,
                     minutes=48, km=9.5, link=link)

    with use_subject(SUBJECT):
        review = tools.week_review(WEEK)
        status = tools.sync_status()

    assert review["planned"]["sessions"][0]["status"] == "completed"
    assert "PLANNED_NOT_RECORDED" not in _adherence(status)


def test_a_commute_does_not_record_the_planned_ride_beside_it(athlete):
    """A standing bike commute on Thursday, and a planned ride that day that was not done. The
    commute is never inferred as the ride (``week_review`` reads it missed), so ``sync_status``
    asks about it; before the fix the commute made the ride "recorded"."""
    from traen.coach.commitments import put_commitment
    from traen.plan.commitments import StandingCommitment

    with use_subject(SUBJECT):
        seed_week(f'iso_week: "{WEEK}"\nsessions:\n'
                  + _session("s_wp5ride001", "thu", "bike", "Endurance Ride", 75.0),
                  base_revision="new", reason="the week under review")
    with use_athlete(athlete), open_session() as s:
        put_commitment(s, StandingCommitment.model_validate({
            "label": "Bike commute", "sport": "bike", "active_from": dt.date(2026, 1, 1),
            "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 2},
            "expected": {"duration_minutes": 31.0, "distance_km": 13.3, "estimated_load": 19.0},
            "load_basis": "device", "consumes_availability": False,
            "match_rule": {"duration_minutes_min": 20, "duration_minutes_max": 45,
                           "distance_km_min": 10.0, "distance_km_max": 17.0},
        }))
    _device_activity(athlete, "9900005002", dt.datetime(2026, 10, 8, 7, 40, tzinfo=CPH), sport=SportType.BIKE,
                     minutes=31, km=13.2)

    with use_subject(SUBJECT):
        review = tools.week_review(WEEK)
        status = tools.sync_status()

    assert review["planned"]["sessions"][0]["status"] == "missed"
    finding = _adherence(status)["PLANNED_NOT_RECORDED"]
    assert finding["dates"] == ["2026-10-08"] and "Endurance Ride" in finding["detail"]


def test_a_declaration_queues_a_rescore_and_the_mirror_stays_complete(athlete):
    """``declare_threshold`` re-flags the sport's recent raws for re-scoring and leaves their results
    in place, so every read still serves them. ``sync_status`` read the queue as a transform backlog
    "absent from load" and turned ``ok`` false until the next sync."""
    for n in range(3):
        start = dt.datetime(2026, 9, 20 + n, 7, 0, tzinfo=CPH)
        _device_activity(athlete, f"99000051{n:02d}", start, sport=SportType.RUN, minutes=50, km=10.0)

    with use_subject(SUBJECT):
        before = tools.sync_status()
        tools.declare_threshold("run", "threshold_pace", "4:21/km", protocol="threshold_pace_30min")
        after = tools.sync_status()

    with use_athlete(athlete), open_session() as s:
        queued = s.query(RawActivity).filter(RawActivity.processed.is_(False)).count()
    assert queued == 3  # the declaration did queue them
    assert before["ok"] is True and "findings" not in before
    assert after["ok"] is True
    findings = _findings(after)
    assert "TRANSFORM_BACKLOG" not in findings
    assert findings["RESCORE_QUEUED"]["severity"] == "info"
    assert findings["RESCORE_QUEUED"]["detail"].startswith("3 activity(ies)")


def test_a_raw_that_never_became_a_result_is_still_a_backlog(athlete):
    """The other half: a raw stored over a day ago with no result at all is absent from every read."""
    with use_athlete(athlete), open_session() as s:
        s.add(RawActivity(provider="garmin", provider_activity_id="9900005200", raw_data={},
                          generated_by="sync", processed=False,
                          ingested_at=NOON.astimezone(dt.UTC) - dt.timedelta(days=3)))

    with use_subject(SUBJECT):
        status = tools.sync_status()

    assert status["ok"] is False
    findings = _findings(status)
    assert findings["TRANSFORM_BACKLOG"]["detail"].startswith("1 activity(ies)")
    assert "RESCORE_QUEUED" not in findings


class _DrawerWatchWithScale:
    """The watch is in a drawer (Garmin answers every endpoint, with nothing in it), and the athlete
    steps on a Garmin scale every other morning."""

    def fetch_bundle(self, date_str):
        from traen.sync.wellness import RawBundle, RawEndpointResult

        ok = lambda payload: RawEndpointResult(outcome="ok", payload=payload)  # noqa: E731
        weigh_in = dt.date.fromisoformat(date_str).toordinal() % 2 == 0
        weight = {"dateWeightList": [{"weight": 72_500.0}], "totalAverage": {"weight": 72_500.0}}
        return RawBundle(
            user_summary=ok({"calendarDate": date_str, "includesWellnessData": False}),
            sleep_data=ok({"dailySleepDTO": {"sleepTimeSeconds": None}}),
            hrv_data=ok(None),
            body_composition=ok(weight if weigh_in else {"dateWeightList": [], "totalAverage": {"weight": None}}),
            endurance_score=ok({}),
        )


def test_a_scale_weigh_in_does_not_hide_a_silent_watch(athlete):
    """28 days with no watch metric observed and fourteen weigh-ins: before the fix the weigh-ins
    broke every three-day streak and ``sync_status`` said ``ok``."""
    from traen.sync.wellness import ingest_wellness_range

    with use_athlete(athlete), open_session() as s:
        ingest_wellness_range(s, _DrawerWatchWithScale(), TODAY - dt.timedelta(days=27), TODAY)
    with use_athlete(athlete), open_session() as s:
        observed = s.query(WellnessObservation).filter(WellnessObservation.status == WellnessStatus.OBSERVED)
        assert {r.metric for r in observed} == {WellnessMetric.WEIGHT} and observed.count() == 14

    with use_subject(SUBJECT):
        status = tools.sync_status()

    silent = _findings(status)["SILENT_SYNC"]
    assert silent["severity"] == "critical" and status["ok"] is False
    assert silent["dates"][-1] == (TODAY - dt.timedelta(days=1)).isoformat()


def test_one_watch_reading_breaks_the_silent_streak(athlete):
    """The control: the same drawer, but resting HR observed yesterday — the watch is reporting."""
    from traen.sync.wellness import ingest_wellness_range

    with use_athlete(athlete), open_session() as s:
        ingest_wellness_range(s, _DrawerWatchWithScale(), TODAY - dt.timedelta(days=27), TODAY)
    with use_athlete(athlete), open_session() as s:
        row = s.query(WellnessObservation).filter(
            WellnessObservation.date == TODAY - dt.timedelta(days=1),
            WellnessObservation.metric == WellnessMetric.RESTING_HR,
        ).one()
        row.value, row.status = 46.0, WellnessStatus.OBSERVED

    with use_subject(SUBJECT):
        status = tools.sync_status()

    assert "SILENT_SYNC" not in _findings(status)
