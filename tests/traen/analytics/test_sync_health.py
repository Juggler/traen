"""Completeness checks — each fixture reproduces a failure that actually shipped.

Both scenarios below ran undetected in production. They are written as tests so
the detector cannot silently stop detecting them.

Every test runs at 23:30 UTC on a +02:00 athlete calendar (`late_evening`,
autouse): the UTC date and the athlete's date differ by one, which is the hour
band in which the late-arrival lag once subtracted a GMT date from a UTC one
under a host-local anchor — a defect neither a UTC runner nor a daytime local
run can see. Expectations go through the calendar the code uses
(`_today()` = `athlete_today()`), never `date.today()`.
"""

from __future__ import annotations

import contextlib
import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import time_machine
from sqlalchemy import Engine, event, select

from tests.traen.activity_fixtures import add_activity, add_raw
from traen.analytics.sync_health import (
    NORMAL_UPLOAD_LAG_DAYS,
    PLANNED_LOOKBACK_DAYS,
    SILENT_WELLNESS_DAYS,
    STALE_AFTER_HOURS,
    check_sync_health,
    last_sync,
)
from traen.db.models import (
    METRIC_ATTRIBUTES,
    RawActivity,
    SyncRun,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.session import open_session, session_scope
from traen.enums import SportType
from traen.timezone import athlete_today, use_athlete_zone

_CPH = ZoneInfo("Europe/Copenhagen")
# 23:30 UTC on 4 September — 01:30 on 5 September for the athlete.
LATE_UTC = dt.datetime(2026, 9, 4, 23, 30, tzinfo=dt.timezone.utc)


@pytest.fixture(autouse=True)
def late_evening():
    """Pin the athlete's calendar to Copenhagen and freeze the clock at LATE_UTC —
    the boundary every day-keyed assertion below is made on."""
    with use_athlete_zone(_CPH), time_machine.travel(LATE_UTC, tick=False):
        assert athlete_today() == LATE_UTC.date() + dt.timedelta(days=1)
        yield


def _codes(health) -> set[str]:
    return {f.code for f in health.findings}


def _today() -> dt.date:
    """Today on the athlete's calendar — the anchor the checks use. Under
    `late_evening` it is the day AFTER the UTC date."""
    return athlete_today()


def _sync_run(session, *, hours_ago: float = 1.0, status: str = "ok") -> None:
    today = _today()
    session.add(
        SyncRun(
            window_start=today,
            window_end=today,
            status=status,
            completed_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours_ago),
        )
    )


def _wellness_day(session, day: dt.date, *, observed: bool) -> None:
    """Write a full day — every metric — all observed or all missing."""
    for metric in WellnessMetric:
        if metric not in METRIC_ATTRIBUTES:
            continue
        unit, source_kind, evidence_tier = METRIC_ATTRIBUTES[metric]
        session.add(
            WellnessObservation(
                date=day,
                metric=metric,
                value=50.0 if observed else None,
                unit=unit,
                status=WellnessStatus.OBSERVED if observed else WellnessStatus.MISSING_DEVICE_NOT_WORN,
                source_kind=source_kind,
                evidence_tier=evidence_tier,
                quality={"confidence": "high" if observed else "low"},
                source_endpoint="test",
            )
        )


def test_healthy_mirror_reports_nothing(engine):
    today = _today()
    with session_scope(engine) as session:
        _sync_run(session)
        for back in range(1, 10):
            _wellness_day(session, today - dt.timedelta(days=back), observed=True)

    with session_scope(engine) as session:
        health = check_sync_health(session)
    assert health.ok
    assert _codes(health) == set()


def test_silent_feed_is_caught_even_though_every_sync_succeeded(engine):
    """The four-week miss.

    Ten wellness rows written per day, every one a `missing_*` status, for nine
    days running — behind syncs that completed green every eight hours. Counting
    rows says the sync worked; only counting OBSERVED values says the watch
    stopped reporting."""
    today = _today()
    with session_scope(engine) as session:
        _sync_run(session)  # green, recent — the old detector saw only this
        for back in range(10, 20):
            _wellness_day(session, today - dt.timedelta(days=back), observed=True)
        for back in range(1, 10):
            _wellness_day(session, today - dt.timedelta(days=back), observed=False)

    with session_scope(engine) as session:
        health = check_sync_health(session)

    assert "SILENT_SYNC" in _codes(health)
    assert not health.ok
    finding = next(f for f in health.findings if f.code == "SILENT_SYNC")
    assert finding.severity == "critical"
    assert len(finding.dates) == 9


def test_one_missed_wellness_day_is_not_a_dead_feed(engine):
    """A forgotten charge is not an outage — the threshold has to be > 1 day."""
    today = _today()
    with session_scope(engine) as session:
        _sync_run(session)
        for back in range(2, 12):
            _wellness_day(session, today - dt.timedelta(days=back), observed=True)
        _wellness_day(session, today - dt.timedelta(days=1), observed=False)

    with session_scope(engine) as session:
        health = check_sync_health(session)
    assert "SILENT_SYNC" not in _codes(health)
    assert SILENT_WELLNESS_DAYS > 1


def test_stale_mirror_is_caught(engine):
    """The detail names the stale mark, not a cadence: it said "expected every 12h" of a sync that ran
    every 8 h, and runs hourly since D286 (infra/scaleway/jobs.tf holds the cadence)."""
    with session_scope(engine) as session:
        _sync_run(session, hours_ago=STALE_AFTER_HOURS + 6)

    with session_scope(engine) as session:
        health = check_sync_health(session)
    assert "MIRROR_STALE" in _codes(health)
    detail = next(f.detail for f in health.findings if f.code == "MIRROR_STALE")
    assert f"(stale after {STALE_AFTER_HOURS}h)" in detail and "expected every" not in detail


def test_failed_run_is_reported(engine):
    with session_scope(engine) as session:
        _sync_run(session, hours_ago=2)
        session.add(
            SyncRun(
                window_start=_today(),
                window_end=_today(),
                status="failed",
                error="Garmin rejected authentication",
                completed_at=dt.datetime.now(dt.timezone.utc),
            )
        )

    with session_scope(engine) as session:
        health = check_sync_health(session)
    finding = next(f for f in health.findings if f.code == "SYNC_FAILING")
    assert "Garmin rejected authentication" in finding.detail


def test_the_last_sync_is_the_last_that_finished_and_the_newest_attempt_stands_beside_it(engine):
    """The one reader of "the last sync" (an outside review: ``sync_status`` and the overview read
    the newest of every attempt, the query and these checks the newest that did not fail). A
    degraded sync finished; a failed attempt after it is the newest attempt, never the last sync,
    and its window is not the last sync's, here a day further so that the furthest window of every
    attempt would name it."""
    today = _today()
    finished_at = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=3)
    yesterday = today - dt.timedelta(days=1)
    with session_scope(engine) as session:
        session.add(SyncRun(window_start=today - dt.timedelta(days=3), window_end=yesterday, status="degraded",
                            fit_failures=1, transform_failed=0, completed_at=finished_at))
        session.add(SyncRun(window_start=yesterday, window_end=today, status="failed", error="invented",
                            completed_at=finished_at + dt.timedelta(hours=2)))

    with session_scope(engine) as session:
        runs = last_sync(session)
    assert runs.finished is not None and runs.finished.status == "degraded"
    assert runs.finished.completed_at == finished_at.replace(tzinfo=None)
    assert runs.finished.failures() == {"fit_failures": 1}
    assert runs.window_end == yesterday
    assert runs.latest is not None and runs.latest.status == "failed"
    assert runs.latest.completed_at == (finished_at + dt.timedelta(hours=2)).replace(tzinfo=None)
    assert runs.failed_attempt == runs.latest


def test_a_degraded_newest_attempt_is_the_last_sync_not_a_failed_attempt(engine):
    with session_scope(engine) as session:
        session.add(SyncRun(window_start=_today(), window_end=_today(), status="degraded", transform_failed=2,
                            completed_at=dt.datetime.now(dt.timezone.utc)))
    with session_scope(engine) as session:
        runs = last_sync(session)
    assert runs.finished == runs.latest and runs.failed_attempt is None
    assert runs.finished.failures() == {"transform_failed": 2}


def test_no_sync_finished_has_no_window_and_no_run_has_no_attempt(engine):
    with session_scope(engine) as session:
        assert last_sync(session).latest is None
        session.add(SyncRun(window_start=_today(), window_end=_today(), status="failed",
                            completed_at=dt.datetime.now(dt.timezone.utc)))
    with session_scope(engine) as session:
        runs = last_sync(session)
    assert runs.finished is None and runs.window_end is None
    assert runs.latest is not None and runs.latest.status == "failed"


def test_late_arrivals_are_reported_as_recovered(engine):
    """Every row here would have been lost under the old incremental window."""
    today = _today()
    session_day = today - dt.timedelta(days=3)
    with session_scope(engine) as session:
        _sync_run(session)
        session.add(
            RawActivity(
                provider="garmin",
                provider_activity_id="late-1",
                raw_data={
                    "activityId": "late-1",
                    "startTimeGMT": f"{session_day.isoformat()} 07:00:00",
                },
                generated_by="sync",
                processed=True,
                ingested_at=dt.datetime.now(dt.timezone.utc),
            )
        )

    with session_scope(engine) as session:
        health = check_sync_health(session)

    assert "LATE_ARRIVAL" in _codes(health)
    # Informational only: a recovered activity is good news, not an alert.
    assert health.ok
    assert next(f for f in health.findings if f.code == "LATE_ARRIVAL").severity == "info"


def _late_garmin_row(session, activity_id: str, *, start_gmt: str, ingested_utc: dt.datetime) -> None:
    add_raw(session, key=activity_id, raw_data={"activityId": activity_id, "startTimeGMT": start_gmt},
            ingested_at=ingested_utc.replace(tzinfo=dt.timezone.utc))


def test_a_late_evening_session_ingested_the_next_night_is_one_day_late_not_two(engine):
    """Both sides of the lag on the athlete's calendar (audit §2.14).

    A GMT start of 22:30 on the 1st is 00:30 local on the 2nd; ingested at 21:30
    UTC on the 3rd (23:30 local) it is ONE day late — normal, no finding. The UTC
    date of the ingest minus the GMT date of the session said two, and reported
    it."""
    from traen.analytics.sync_health import _check_late_arrivals

    with session_scope(engine) as session:
        _sync_run(session)
        _late_garmin_row(
            session,
            "late-only-on-the-utc-calendar",
            start_gmt="2026-09-01 22:30:00",
            ingested_utc=dt.datetime(2026, 9, 3, 21, 30),
        )

    with session_scope(engine) as session:
        assert _check_late_arrivals(session, _today()) == []


def test_a_session_ingested_just_after_local_midnight_counts_the_extra_day(engine):
    """The mirror case: a 07:00 GMT session on the 1st ingested at 22:30 UTC on
    the 2nd arrived at 00:30 local on the 3rd — two days after the session on
    the athlete's calendar, one on the UTC date. A late arrival the UTC
    subtraction never reported."""
    from traen.analytics.sync_health import _check_late_arrivals

    with session_scope(engine) as session:
        _sync_run(session)
        _late_garmin_row(
            session,
            "late-on-the-athletes-calendar",
            start_gmt="2026-09-01 07:00:00",
            ingested_utc=dt.datetime(2026, 9, 2, 22, 30),
        )

    with session_scope(engine) as session:
        findings = _check_late_arrivals(session, _today())

    assert len(findings) == 1
    assert findings[0].detail.startswith("1 activity(ies)")
    assert "2-2 days after the session" in findings[0].detail


def test_transform_backlog_is_caught(engine):
    with session_scope(engine) as session:
        _sync_run(session)
        session.add(
            RawActivity(
                provider="garmin",
                provider_activity_id="stuck-1",
                raw_data={"activityId": "stuck-1"},
                generated_by="sync",
                processed=False,
                ingested_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=3),
            )
        )

    with session_scope(engine) as session:
        health = check_sync_health(session)
    assert "TRANSFORM_BACKLOG" in _codes(health)


def test_a_raw_queued_for_rescoring_is_information_not_a_backlog(engine):
    """A declaration or `db retransform` re-flags raws whose results stay in place, so every read
    still serves them: the queue is RESCORE_QUEUED (info), never TRANSFORM_BACKLOG (bug hunt BH-33)."""
    from sqlalchemy import update

    with session_scope(engine) as session:
        _sync_run(session)
        _record_activity(session, _today() - dt.timedelta(days=20), sport=SportType.RUN)
        session.flush()
        session.execute(update(RawActivity).values(
            processed=False, ingested_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=20)
        ))

    with session_scope(engine) as session:
        health = check_sync_health(session)
    assert health.ok
    assert _codes(health) == {"RESCORE_QUEUED"}
    queued = next(f for f in health.findings if f.code == "RESCORE_QUEUED")
    assert queued.severity == "info" and queued.detail.startswith("1 activity(ies)")
    assert "could not transform" not in queued.detail  # the last sync transformed everything it tried


def test_a_rescore_queue_beside_a_sync_that_failed_transforms_says_a_rescore_may_be_failing(engine):
    """Every sync tries the whole queue, so a queue still standing after a finished sync whose
    transforms failed may be a re-score that keeps failing: the activities stay served with their
    previous results, the finding stays information, and it says what the last sync could not do
    instead of promising the next one will."""
    from sqlalchemy import update

    with session_scope(engine) as session:
        session.add(SyncRun(window_start=_today(), window_end=_today(), status="degraded", transformed=0,
                            transform_failed=2, completed_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)))
        session.add(SyncRun(window_start=_today(), window_end=_today(), status="failed",
                            completed_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)))
        for days_ago in (20, 21):
            _record_activity(session, _today() - dt.timedelta(days=days_ago), sport=SportType.RUN)
        session.flush()
        session.execute(update(RawActivity).values(
            processed=False, ingested_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=20)
        ))

    with session_scope(engine) as session:
        health = check_sync_health(session)
    queued = next(f for f in health.findings if f.code == "RESCORE_QUEUED")
    assert queued.severity == "info" and queued.detail.startswith("2 activity(ies)")
    # The run that FAILED outright reached no transform; the last one that finished is the evidence.
    assert "The last sync could not transform 2 activity(ies)" in queued.detail
    assert "TRANSFORM_BACKLOG" not in _codes(health)


def test_freshly_ingested_unprocessed_row_is_not_a_backlog(engine):
    """A row ingested moments ago is mid-flight, not stuck."""
    with session_scope(engine) as session:
        _sync_run(session)
        session.add(
            RawActivity(
                provider="garmin",
                provider_activity_id="inflight-1",
                raw_data={"activityId": "inflight-1"},
                generated_by="sync",
                processed=False,
                ingested_at=dt.datetime.now(dt.timezone.utc),
            )
        )

    with session_scope(engine) as session:
        health = check_sync_health(session)
    assert "TRANSFORM_BACKLOG" not in _codes(health)


_WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _plan_a_session(session, day: dt.date, *, sport: str = "bike") -> None:
    """Seed one valid planned session. Bike-only: `workout_type` and the structure's
    `activity` are per-sport enums, so a generic helper would just be wrong."""
    from traen.db.coach_models import PlanSession, PlanWeek
    from traen.plan.dates import iso_week_of

    assert sport == "bike", "fixture only builds valid BikeSessions"

    iso_week = iso_week_of(day)
    week = session.execute(
        select(PlanWeek).where(PlanWeek.iso_week == iso_week)
    ).scalar_one_or_none()
    if week is None:
        session.add(PlanWeek(iso_week=iso_week, revision=1))
        session.flush()
    session.add(
        PlanSession(
            # 's_' + exactly 10 lowercase alphanumerics, per the stable-id contract.
            id=f"s_{day.toordinal():010x}"[:12],
            iso_week=iso_week,
            ordinal=0,
            day=_WEEKDAYS[day.weekday()],
            sport=sport,
            export_to_garmin=False,
            export_zwo=False,
            title=f"{sport} session",
            purpose="aerobic",
            prescription={
                "description": "steady aerobic",
                "general_info": {
                    "title": f"{sport} session",
                    "purpose": "aerobic",
                    "workout_type": "endurance",
                    "estimated_duration_minutes": 60.0,
                    "difficulty": 3,
                },
                "session_structure": [
                    {
                        "type": "segment",
                        "name": "Main",
                        "intent": "work",
                        "activity": "ride",
                        "description": "z2",
                        "prescription": {"mode": "time", "time_minutes": 60.0},
                    }
                ],
            },
            revision=1,
        )
    )


def _assert_plan_is_readable(day: dt.date) -> None:
    """Guard the fixture, not the code.

    A malformed prescription makes `prescribed_sessions_for_date` raise, which the
    check deliberately swallows (a bad stored week must not take the health report
    down) — so every "is NOT flagged" test below would pass for the wrong reason.
    An earlier revision of this fixture did exactly that."""
    from traen.plan.match_source import prescribed_sessions_for_date

    with open_session() as s:
        sessions = prescribed_sessions_for_date(s, day)
    assert sessions, f"fixture did not produce a loadable plan week for {day}"


def _record_activity(session, day: dt.date, *, sport: SportType, started_at: dt.datetime | None = None) -> None:
    """A device activity on `day` — 07:00 UTC, mid-morning on the athlete's
    calendar and the same day — or at an explicit instant."""
    key = f"rec-{sport.value}-{day.isoformat()}"
    add_activity(session, started_at or dt.datetime.combine(day, dt.time(7, 0)), sport=sport, minutes=60, key=key,
                 raw_data={"activityId": key})


def test_planned_session_with_nothing_recorded_is_flagged(engine):
    """The lost-Friday case: the plan knew a bike session belonged there.

    It cannot say WHY the session is absent — a watch that never uploaded and an
    athlete who skipped look identical from here — so it reports and the athlete's
    Claude can ask."""
    today = _today()
    target = today - dt.timedelta(days=3)  # past the normal upload lag
    with session_scope(engine) as session:
        _sync_run(session)
        _plan_a_session(session, target, sport="bike")

    with session_scope(engine) as session:
        health = check_sync_health(session)

    assert "PLANNED_NOT_RECORDED" in _codes(health)
    finding = next(f for f in health.findings if f.code == "PLANNED_NOT_RECORDED")
    assert finding.severity == "warn"  # never critical: skipping a session is legitimate
    assert target in finding.dates


def test_planned_session_with_a_matching_activity_is_not_flagged(engine):
    today = _today()
    target = today - dt.timedelta(days=3)
    with session_scope(engine) as session:
        _sync_run(session)
        _plan_a_session(session, target, sport="bike")
        _record_activity(session, target, sport=SportType.BIKE)

    _assert_plan_is_readable(target)
    with session_scope(engine) as session:
        health = check_sync_health(session)
    assert "PLANNED_NOT_RECORDED" not in _codes(health)


def test_a_planned_session_inside_the_normal_upload_lag_is_not_yet_flagged(engine):
    """Yesterday's session may simply not have uploaded yet — over half of all
    activity lands a day late. Flagging it would cry wolf daily."""
    today = _today()
    with session_scope(engine) as session:
        _sync_run(session)
        _plan_a_session(session, today - dt.timedelta(days=1), sport="bike")

    _assert_plan_is_readable(today - dt.timedelta(days=1))
    with session_scope(engine) as session:
        health = check_sync_health(session)
    assert "PLANNED_NOT_RECORDED" not in _codes(health)


def _local(day: dt.date, hour: int, minute: int) -> dt.datetime:
    """A clock time on the athlete's calendar, as the UTC instant it is."""
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=_CPH).astimezone(dt.timezone.utc)


def test_a_session_after_local_midnight_is_recorded_on_the_planned_day(engine):
    """A 00:30 local ride on the planned day is 22:30 UTC the day before. Keyed
    on the UTC date it was recorded against the wrong day, and the planned day
    read as missing (audit §2.14)."""
    planned = _today() - dt.timedelta(days=3)
    with session_scope(engine) as session:
        _sync_run(session)
        _plan_a_session(session, planned, sport="bike")
        _record_activity(session, planned, sport=SportType.BIKE, started_at=_local(planned, 0, 30))

    _assert_plan_is_readable(planned)
    with session_scope(engine) as session:
        health = check_sync_health(session)
    assert "PLANNED_NOT_RECORDED" not in _codes(health)


def test_a_session_after_local_midnight_does_not_cover_the_day_before(engine):
    """The other direction: a 00:30 local ride on the morning after the window's
    newest day is inside the normal upload lag and outside the window on the
    athlete's calendar. Keyed on the UTC date it fell INTO the window, on the
    newest day, and satisfied a planned session there that was not done."""
    newest = _today() - dt.timedelta(days=NORMAL_UPLOAD_LAG_DAYS)
    with session_scope(engine) as session:
        _sync_run(session)
        _plan_a_session(session, newest, sport="bike")
        _record_activity(session, newest, sport=SportType.BIKE, started_at=_local(newest + dt.timedelta(days=1), 0, 30))

    _assert_plan_is_readable(newest)
    with session_scope(engine) as session:
        health = check_sync_health(session)
    finding = next(f for f in health.findings if f.code == "PLANNED_NOT_RECORDED")
    assert finding.dates == [newest]


def test_normal_upload_lag_matches_the_measured_distribution(engine):
    """Lag 0 and 1 are the NORMAL arrival distribution (measured 2026-08-09: 9
    same-day, 10 next-day). Flagging them would make the check cry wolf daily."""
    assert NORMAL_UPLOAD_LAG_DAYS == 2


# ── cost: the same findings from fewer, narrower statements (audit §2.15) ────


@contextlib.contextmanager
def _sql_statements():
    """Every statement any engine executes inside the block (the plan loader
    opens its own sessions on the shared engine, so listen at the class)."""
    statements: list[str] = []

    def _capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(Engine, "before_cursor_execute", _capture)
    try:
        yield statements
    finally:
        event.remove(Engine, "before_cursor_execute", _capture)


def test_planned_not_recorded_loads_each_iso_week_once(engine):
    """The 13-day lookback spans at most three ISO weeks, and the check reloaded
    the plan week for every DAY of it — 13 plan loads behind each `sync_status`.
    Same findings from one load per week."""
    from traen.plan.dates import iso_week_of

    today = _today()
    targets = [today - dt.timedelta(days=back) for back in (3, 8, 13)]
    with session_scope(engine) as session:
        _sync_run(session)
        for day in targets:
            _plan_a_session(session, day, sport="bike")
    for day in targets:
        _assert_plan_is_readable(day)

    with _sql_statements() as statements, session_scope(engine) as session:
        health = check_sync_health(session)

    finding = next(f for f in health.findings if f.code == "PLANNED_NOT_RECORDED")
    assert set(targets) <= set(finding.dates)
    lookback = [
        today - dt.timedelta(days=back)
        for back in range(NORMAL_UPLOAD_LAG_DAYS, PLANNED_LOOKBACK_DAYS + 1)
    ]
    weeks = {iso_week_of(d) for d in lookback}
    week_loads = [s for s in statements if "FROM plan_weeks" in s]
    assert len(week_loads) == len(weeks) < len(lookback)


def test_late_arrivals_project_the_date_key_in_sql(engine):
    """The check pulled whole `raw_data` payloads — the full Garmin activity
    summary, for a month of activities — to read ten characters of each. The
    two date keys are projected in SQL now; the blob itself is never selected,
    and a payload with only `startTimeLocal` still counts — its date is already
    the athlete's calendar. The lags are athlete-calendar days on both sides:
    under `late_evening` the old UTC-date subtraction read 2-4 here."""
    from traen.analytics.sync_health import _check_late_arrivals

    today = _today()
    with session_scope(engine) as session:
        _sync_run(session)
        for key, when, lag in (("startTimeGMT", "late-gmt", 3), ("startTimeLocal", "late-local", 5)):
            session.add(
                RawActivity(
                    provider="garmin",
                    provider_activity_id=when,
                    raw_data={
                        "activityId": when,
                        key: f"{(today - dt.timedelta(days=lag)).isoformat()} 07:00:00",
                        "summaryDTO": {"bulk": "x" * 2000},
                    },
                    generated_by="sync",
                    processed=True,
                    ingested_at=dt.datetime.now(dt.timezone.utc),
                )
            )

    with _sql_statements() as statements, session_scope(engine) as session:
        findings = _check_late_arrivals(session, today)

    assert len(findings) == 1
    assert findings[0].detail.startswith("2 activity(ies)")
    assert "3-5 days after the session" in findings[0].detail
    raw_reads = [s for s in statements if "FROM raw_activities" in s]
    assert len(raw_reads) == 1
    # Every reference to the column is a key projection (`->>`), so the
    # statement never selects the payload itself.
    assert raw_reads[0].count("raw_activities.raw_data ->>") == 2
    assert raw_reads[0].count("raw_activities.raw_data") == 2
