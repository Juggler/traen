"""``sync_status``'s freshness figures and ``training_load``'s window (bug hunt WP3).

Through the handler ``/mcp`` runs, on Copenhagen-zoned clocks at midday; the watch's silence
on a New York evening too, when the UTC date is already the next day.

- BH-23, read side: ``latest_wellness`` was the newest day FETCHED. The sync writes eleven
  rows a day, observed or not, so a watch left in a drawer read "current" beside the
  SILENT_SYNC finding in the same payload. And it counts the readings SILENT_SYNC counts
  (``sync_health.watch_reading``): a scale weigh-in is not the watch reporting, and nor is a
  legacy stress row at the -1 "not measured" sentinel (the integration fixes).
- BH-38, ``sync_status``'s site: ``last_sync_completed_at`` was the naive UTC clock face,
  which an ISO reader takes for local time.
- BH-76: ``training_load(days=N)`` returned whole calendar periods, so ``days=7`` on a
  Monday covered one day.
- An outside review (D265): ``last_sync_completed_at`` was the newest of every attempt, a failed
  one included, while the query's note took the newest that finished; every surface reads
  ``sync_health.last_sync`` now: a newer failed attempt is named beside it, and what failed in a
  degraded one on it.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from tests.traen.activity_fixtures import add_activity
from tests.traen.mcp_calls import mcp_call
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.models import (
    METRIC_ATTRIBUTES,
    SyncRun,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import SportType

SUBJECT = "status-window@example.invalid"
COPENHAGEN = ZoneInfo("Europe/Copenhagen")
#: The metrics a worn watch observes on a night here; the other eight are absent from the source.
_WORN = {WellnessMetric.RESTING_HR: 47.0, WellnessMetric.OVERNIGHT_HRV: 61.0, WellnessMetric.SLEEP_DURATION: 455.0}


def _mcp(name: str, clock: dt.datetime, **args) -> dict:
    return mcp_call(SUBJECT, name, args, clock=clock)


def _wellness_day(s, day: dt.date, *, worn: bool, weighed: bool = False, sentinel: bool = False) -> None:
    """One synced day in the sync's shape: a row for every metric, observed or not. ``weighed``:
    the athlete stepped on the scale that morning, watch or no watch. ``sentinel``: the day's
    stress row is the legacy one stored as observed at Garmin's -1 "not measured" sentinel
    (BH-36; the extractor refuses it now, and repair R4 re-fetches the stored ones)."""
    for metric in WellnessMetric:
        unit, source_kind, evidence_tier = METRIC_ATTRIBUTES[metric]
        if worn and metric in _WORN:
            value, status = _WORN[metric], WellnessStatus.OBSERVED
        elif weighed and metric == WellnessMetric.WEIGHT:
            value, status = 81.4, WellnessStatus.OBSERVED
        elif sentinel and metric == WellnessMetric.STRESS_SCORE:
            value, status = -1.0, WellnessStatus.OBSERVED
        else:
            value = None
            status = WellnessStatus.MISSING_DEVICE_NOT_WORN if not worn else WellnessStatus.NOT_AVAILABLE_IN_SOURCE
        s.add(WellnessObservation(
            date=day, metric=metric, value=value, unit=unit, status=status, source_kind=source_kind,
            evidence_tier=evidence_tier, quality={}, source_endpoint="probe",
        ))


@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


def test_latest_wellness_is_the_newest_observed_day_and_the_last_sync_carries_its_offset(athlete):
    clock = dt.datetime(2026, 10, 14, 12, 0, tzinfo=COPENHAGEN)  # Wednesday, midday
    completed = dt.datetime(2026, 10, 14, 9, 30)  # naive UTC, as the column reads back
    with use_athlete(athlete), open_session() as s:
        s.add(SyncRun(window_start=dt.date(2026, 10, 12), window_end=dt.date(2026, 10, 14),
                      completed_at=completed, status="ok", wellness_days_fetched=3, wellness_observed=0))
        for i in range(9):  # 10-06 … 10-14: the watch went into a drawer after the 10th
            day = dt.date(2026, 10, 6) + dt.timedelta(days=i)
            _wellness_day(s, day, worn=day <= dt.date(2026, 10, 10))
        s.commit()

    status = _mcp("sync_status", clock)
    assert status["today"] == "2026-10-14"
    assert status["latest_wellness"] == "2026-10-10"  # not 10-14, the newest day fetched
    published = dt.datetime.fromisoformat(status["last_sync_completed_at"])
    assert published.tzinfo is not None and published == completed.replace(tzinfo=dt.UTC)
    assert status["last_sync_completed_at"] == "2026-10-14T11:30:00+02:00"


#: Wednesday the 14th on the athlete's calendar, read on two clocks: Copenhagen at midday, and
#: New York in the evening, when the UTC date (and Copenhagen's) is already the 15th.
_CALENDARS = [
    pytest.param("Europe/Copenhagen", dt.datetime(2026, 10, 14, 12, 0, tzinfo=COPENHAGEN), id="copenhagen-midday"),
    pytest.param(
        "America/New_York", dt.datetime(2026, 10, 14, 21, 0, tzinfo=ZoneInfo("America/New_York")),
        id="new-york-evening",
    ),
]


def _drawer_fortnight(athlete, zone: str, clock: dt.datetime, *, weighed: bool = False, sentinel: bool = False):
    """10-01 … 10-14 on the athlete's calendar: the watch reported through the 7th, then went into a
    drawer. ``weighed``: the scale every morning regardless; ``sentinel``: each drawer day keeps a
    legacy stress row at the -1 sentinel."""
    with use_athlete(athlete), open_session() as s:
        set_athlete_timezone(s, zone)
        completed = clock.astimezone(dt.UTC).replace(tzinfo=None) - dt.timedelta(hours=2, minutes=30)
        s.add(SyncRun(window_start=dt.date(2026, 10, 12), window_end=dt.date(2026, 10, 14), completed_at=completed,
                      status="ok", wellness_days_fetched=3, wellness_observed=0))
        for i in range(14):
            day = dt.date(2026, 10, 1) + dt.timedelta(days=i)
            worn = day <= dt.date(2026, 10, 7)
            _wellness_day(s, day, worn=worn, weighed=weighed, sentinel=sentinel and not worn)
        s.commit()


@pytest.mark.parametrize(("zone", "clock"), _CALENDARS)
def test_a_daily_weigh_in_does_not_make_a_watch_in_a_drawer_current(athlete, zone, clock):
    """The WP3 x WP5 overlap on the merged tree. ``latest_wellness`` was the newest day any
    metric was observed, and SILENT_SYNC counts the watch's channels only (``WATCH_METRICS``,
    BH-55), so the morning weigh-in read today as current beside "SILENT_SYNC: 6 days".
    Both read the watch now: the last day it reported is the 7th, and the silence runs to
    yesterday on the athlete's calendar, the 13th, on a New York evening too."""
    _drawer_fortnight(athlete, zone, clock, weighed=True)

    status = _mcp("sync_status", clock)
    assert status["today"] == "2026-10-14"
    assert status["latest_wellness"] == "2026-10-07"  # not 10-14, the weigh-in
    silent = {f["code"]: f for f in status["findings"]}["SILENT_SYNC"]
    assert silent["dates"][0] == "2026-10-08" and silent["dates"][-1] == "2026-10-13"


@pytest.mark.parametrize(("zone", "clock"), _CALENDARS)
def test_a_legacy_stress_sentinel_is_no_watch_reading(athlete, zone, clock):
    """WP6's review. A stress row stored as observed at Garmin's -1 "not measured" sentinel (52
    legacy rows across two athletes, until repair R4 re-fetches them) is no reading on every
    wellness read (``wellness_view.wellness_reading``), and the sync's upsert draws the same
    line. ``latest_wellness`` took it for the watch reporting and SILENT_SYNC counted its day as
    observed, so a watch in a drawer read current and not silent. Both read
    ``sync_health.watch_reading`` now: a watch reading is at a value of 0 or more."""
    _drawer_fortnight(athlete, zone, clock, sentinel=True)

    status = _mcp("sync_status", clock)
    assert status["latest_wellness"] == "2026-10-07"  # not 10-14, the sentinel
    silent = {f["code"]: f for f in status["findings"]}["SILENT_SYNC"]
    assert silent["dates"][0] == "2026-10-08" and silent["dates"][-1] == "2026-10-13"


def test_no_observed_wellness_reads_as_none_at_all(athlete):
    clock = dt.datetime(2026, 10, 14, 12, 0, tzinfo=COPENHAGEN)
    with use_athlete(athlete), open_session() as s:
        for i in range(3):
            _wellness_day(s, dt.date(2026, 10, 12) + dt.timedelta(days=i), worn=False)
        s.commit()
    assert "latest_wellness" not in _mcp("sync_status", clock)


#: Wednesday the 14th at midday in Copenhagen (+02:00), the process zone under this clock, and two
#: attempts before it, naive UTC as the column reads back: one that ended at 07:30Z (09:30 local)
#: and a later one at 09:45Z (11:45 local). Each test says how each ended.
_NOON = dt.datetime(2026, 10, 14, 12, 0, tzinfo=COPENHAGEN)
_EARLIER = dt.datetime(2026, 10, 14, 7, 30)
_LATER = dt.datetime(2026, 10, 14, 9, 45)
#: The days the attempts' windows reached. The later attempt reaches a day further, so a reader
#: that took the furthest window of every attempt, a failed one included, names the 14th.
_TO_13TH, _TO_14TH = dt.date(2026, 10, 13), dt.date(2026, 10, 14)


def _attempts(athlete, *runs: tuple[dt.datetime, str, dt.date, dict], zone: str | None = None) -> None:
    with use_athlete(athlete), open_session() as s:
        if zone is not None:
            set_athlete_timezone(s, zone)
        for completed, status, window_end, counts in runs:
            s.add(SyncRun(
                window_start=dt.date(2026, 10, 12), window_end=window_end, completed_at=completed,
                status=status, error="GarminAuthError: invented" if status == "failed" else None, **counts,
            ))
        s.commit()


def test_a_failed_attempt_is_not_the_last_sync_and_stands_beside_it(athlete):
    """An outside review: ``last_sync_completed_at`` and ``last_sync_window_end`` were the newest
    of every attempt, so a failed one passed for the last sync. They are the last that finished,
    and the failed attempt is named beside it (``sync_health.last_sync``)."""
    _attempts(athlete, (_EARLIER, "ok", _TO_13TH, {}), (_LATER, "failed", _TO_14TH, {}))

    status = _mcp("sync_status", _NOON)
    assert status["last_sync_completed_at"] == "2026-10-14T09:30:00+02:00"  # not 11:45, the failure
    assert status["last_sync_window_end"] == "2026-10-13"  # not the failed attempt's 14th
    assert status["last_sync_attempt"] == {"at": "2026-10-14T11:45:00+02:00", "status": "failed"}
    assert "last_sync_degraded" not in status
    assert "SYNC_FAILING" in {f["code"] for f in status["findings"]}


def test_the_failed_attempt_is_on_the_athletes_clock(athlete):
    """The process zone is Copenhagen's under this clock; the athlete's calendar is New York's,
    and both instants are stated on it."""
    _attempts(athlete, (_EARLIER, "ok", _TO_13TH, {}), (_LATER, "failed", _TO_14TH, {}), zone="America/New_York")

    status = _mcp("sync_status", _NOON)
    assert status["last_sync_completed_at"] == "2026-10-14T03:30:00-04:00"
    assert status["last_sync_attempt"] == {"at": "2026-10-14T05:45:00-04:00", "status": "failed"}


def test_no_sync_finished_when_every_attempt_failed(athlete):
    _attempts(athlete, (_LATER, "failed", _TO_14TH, {}))

    status = _mcp("sync_status", _NOON)
    assert "last_sync_completed_at" not in status and "last_sync_window_end" not in status
    assert status["last_sync_attempt"] == {"at": "2026-10-14T11:45:00+02:00", "status": "failed"}


def test_a_degraded_sync_is_the_last_sync_and_says_what_failed_once(athlete):
    """A degraded sync finished (it advances the window), with an activity's FIT file not
    downloaded: the dashboard's header said "Up to date", and ``sync_status`` said nothing. It is
    the last sync, and what failed in it is said on it, not again as a second attempt at the
    same instant (a code review), here and on the overview's line."""
    _attempts(athlete, (_EARLIER, "ok", _TO_13TH, {}),
              (_LATER, "degraded", _TO_14TH, {"fit_failures": 1, "transform_failed": 0}))

    status = _mcp("sync_status", _NOON)
    overview = _mcp("athlete_overview", _NOON, sections=["coverage"])["text"]
    assert status["last_sync_completed_at"] == "2026-10-14T11:45:00+02:00"
    assert status["last_sync_window_end"] == "2026-10-14"
    assert status["last_sync_degraded"] == {"fit_failures": 1}
    assert "last_sync_attempt" not in status
    assert "last sync 2026-10-14 11:45 local (window through 2026-10-14), degraded: fit_failures 1" in overview
    assert "newest attempt" not in overview


def test_an_ok_attempt_after_a_failed_one_needs_no_word(athlete):
    _attempts(athlete, (_EARLIER, "failed", _TO_14TH, {}), (_LATER, "ok", _TO_13TH, {}))

    status = _mcp("sync_status", _NOON)
    assert status["last_sync_completed_at"] == "2026-10-14T11:45:00+02:00"
    assert status["last_sync_window_end"] == "2026-10-13"
    assert "last_sync_attempt" not in status and "last_sync_degraded" not in status


def test_each_surface_reads_the_last_sync_once(athlete, monkeypatch):
    """``check_sync_health`` takes the ``last_sync`` its caller read: it read the log again (a code
    review)."""
    import traen.analytics.overview.collect as collect
    import traen.analytics.sync_health as sync_health

    real, reads = sync_health.last_sync, []

    def counted(session):
        reads.append(session)
        return real(session)

    monkeypatch.setattr(sync_health, "last_sync", counted)
    monkeypatch.setattr(collect, "last_sync", counted)
    _attempts(athlete, (_EARLIER, "ok", _TO_13TH, {}))

    _mcp("sync_status", _NOON)
    assert len(reads) == 1
    reads.clear()
    _mcp("athlete_overview", _NOON, sections=["coverage"])
    assert len(reads) == 1


def test_sync_status_the_overview_and_the_query_name_one_last_sync(athlete):
    """Three surfaces, three readings of the log: ``sync_status`` and the overview took the
    newest attempt, failed or not, and ``query_training_data`` the newest that did not fail.
    All three read ``sync_health.last_sync`` now, and the overview names the failed attempt
    as ``sync_status`` does."""
    _attempts(athlete, (_EARLIER, "ok", _TO_13TH, {}), (_LATER, "failed", _TO_14TH, {}))

    status = _mcp("sync_status", _NOON)
    overview = _mcp("athlete_overview", _NOON, sections=["coverage"])["text"]
    note = _mcp("query_training_data", _NOON, sql="SELECT count(*) FROM days")["note"]
    assert status["last_sync_completed_at"] == "2026-10-14T09:30:00+02:00"
    assert ("last sync 2026-10-14 09:30 local (window through 2026-10-13); "
            "newest attempt 2026-10-14 11:45 local failed") in overview
    assert "last sync 2026-10-14 09:30" in note


def _ride(s, started_utc: dt.datetime, key: str, load: float) -> None:
    add_activity(s, started_utc, sport=SportType.BIKE, minutes=60, key=key, load_score=load)


def _load_rows(payload: dict) -> list[dict]:
    lines = payload["rows"].splitlines()
    header = lines[0].split("\t")
    return [dict(zip(header, line.split("\t"), strict=True)) for line in lines[1:]]


def test_seven_days_on_a_monday_include_last_week(athlete):
    monday = dt.datetime(2026, 10, 12, 12, 0, tzinfo=COPENHAGEN)
    with use_athlete(athlete), open_session() as s:
        _ride(s, dt.datetime(2026, 10, 8, 16, 0), "21000000401", 60.0)  # last Thursday
        _ride(s, dt.datetime(2026, 10, 12, 5, 0), "21000000402", 40.0)  # this morning
        s.commit()
    rows = _load_rows(_mcp("training_load", monday, days=7))
    assert len(rows) == 2  # the running week and the one before it, not today alone
    assert sorted(float(row["load_score"]) for row in rows) == [40.0, 60.0]


@pytest.mark.parametrize("day, days, granularity, periods", [
    (dt.date(2026, 10, 12), 7, "week", 2),     # Monday: last week and this one
    (dt.date(2026, 10, 18), 7, "week", 2),     # Sunday: the seven whole days reach back into last week
    (dt.date(2026, 10, 14), 90, "week", 14),   # the default: 13 whole weeks back, and this one
    (dt.date(2026, 10, 17), 30, "month", 2),   # September's last fortnight, and October
    (dt.date(2026, 10, 14), 7, "day", 8),      # seven whole days, and today
])
def test_the_window_holds_the_days_asked_for_in_whole_periods(day, days, granularity, periods):
    from traen.app.tools.reads import _periods_covering

    assert _periods_covering(days, granularity, day) == periods
