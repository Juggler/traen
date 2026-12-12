"""Tests for traen.sync.service.SyncService (single-athlete sync port).

Every "today" here is ``athlete_today()``, never ``date.today()``: the sync
window is anchored on the ATHLETE'S calendar (audit §2.14), so a test anchored on
the process/UTC date compares two different calendars and passes only where they
happen to agree. They disagree for two hours a day on a UTC runner with a
Copenhagen athlete — which is how eight assertions in this file went red at
23:21Z on CI while every developer box was green."""

import io
import zipfile
from datetime import date, timedelta

import httpx
import pytest
from sqlalchemy import event, select

from tests.traen.activity_fixtures import add_activity
from tests.traen.transformers.fit_factory import make_run_fit_data
from traen.analytics.zones_view import scoring_horizon
from traen.db.models import (
    ActivityResult,
    ActivitySplit,
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    OutlierStatus,
    PeakEffort,
    ProtocolQuality,
    RawActivity,
    SyncRun,
    ThresholdAnchorCandidate,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.session import session_scope
from traen.enums import LoadBasis, SportType
from traen.sync.service import SyncService
from traen.timezone import athlete_today
from traen.transformers.garmin import GarminTransformer


class FakeGarmin:
    """Mimics the garminconnect surface SyncService touches."""

    def __init__(self, activities=None, user_summary=None, fit_bytes=None):
        self._activities = activities or []
        self._user_summary = user_summary
        self._fit_bytes = fit_bytes
        self.activity_calls: list[tuple[str, str]] = []
        self.download_calls: list = []
        self.user_summary_calls = 0

    # --- activities ---

    def get_activities_by_date(self, startdate, enddate=None, activitytype=None, sortorder=None):
        self.activity_calls.append((startdate, enddate))
        return self._activities

    def download_activity(self, activity_id, dl_fmt=None):
        # garminconnect ORIGINAL returns a zip wrapping the .fit; mirror that so
        # the download_fit() helper's extraction path is exercised.
        self.download_calls.append(activity_id)
        if self._fit_bytes is None:
            raise RuntimeError("no FIT in unit test")  # service must tolerate FIT failure
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(f"{activity_id}.fit", self._fit_bytes)
        return buf.getvalue()

    # --- wellness endpoints (called via GarminWellnessFetcher) ---

    def get_user_summary(self, date_str):
        self.user_summary_calls += 1
        return self._user_summary

    def get_sleep_data(self, date_str):
        return None

    def get_hrv_data(self, date_str):
        return None

    def get_body_composition(self, start_str, end_str):
        return None

    def get_endurance_score(self, date_str):
        return None


def _activity(provider_id: str) -> dict:
    return {
        "activityId": provider_id,
        "activityName": "Morning Run",
        "startTimeGMT": "2026-06-08 07:00:00",
        "activityType": {"typeKey": "running"},
        "duration": 2700.0,
        "distance": 9000.0,
        "averageHR": 150.0,
        "maxHR": 172.0,
    }


def test_upsert_idempotency(engine):
    """Syncing the same activity twice produces exactly one RawActivity row."""
    client = FakeGarmin(activities=[_activity("111")])
    with session_scope(engine) as session:
        svc = SyncService(session)
        svc.sync(client, days=2)
        svc.sync(client, days=2)

    with session_scope(engine) as session:
        rows = session.execute(select(RawActivity)).scalars().all()
        assert len(rows) == 1
        assert rows[0].provider_activity_id == "111"
        assert rows[0].provider == "garmin"


def test_resync_skips_downloaded_fits_and_an_explicit_days_repulls_wellness(engine, monkeypatch):
    """Resume-safety for FITs: a second sync over the same window re-downloads none.
    Wellness goes the other way: `days` is the explicit re-pull (`sync_now(days)`,
    `traen sync --days`), so the second `sync(days=4)` fetches all five days again —
    it fetched only yesterday and today and reported that (bug hunt BH-30). The
    incremental path keeps its resume-skip of final days
    (`test_wellness_sync_slots.py`, `test_wellness_range.py`)."""
    # Stub parse_fit so the fake FIT bytes "parse" and the transform keeps them.
    monkeypatch.setattr("traen.sync.transform.parse_fit", lambda _b: make_run_fit_data())

    client = FakeGarmin(activities=[_activity("rs-1")], fit_bytes=b"fit-bytes")
    with session_scope(engine) as session:
        SyncService(session).sync(client, days=4)
    assert len(client.download_calls) == 1  # downloaded the one activity's FIT
    assert client.user_summary_calls == 5  # fetched wellness for the whole window

    client2 = FakeGarmin(activities=[_activity("rs-1")], fit_bytes=b"fit-bytes")
    with session_scope(engine) as session:
        stats = SyncService(session).sync(client2, days=4)
    assert client2.download_calls == []  # FIT already stored — not re-downloaded
    assert client2.user_summary_calls == 5 and stats["wellness_days"] == 5


def test_sync_returns_counts(engine):
    """sync() returns new_activities / transformed / wellness_days counts."""
    client = FakeGarmin(activities=[_activity("222")])
    with session_scope(engine) as session:
        svc = SyncService(session)
        stats = svc.sync(client, days=2)

    assert stats["new_activities"] == 1
    assert stats["transformed"] == 1
    assert stats["transform_failed"] == 0
    assert stats["wellness_days"] == 3  # days=2 → [today-2, today] inclusive


def test_sync_counts_failed_transforms(engine, monkeypatch):
    """A per-activity transform failure is surfaced in stats["transform_failed"]
    instead of being silently swallowed; the good activity still lands and the
    failed raw stays unprocessed so the next sync retries it."""
    orig = GarminTransformer.transform

    def poisoned(self, raw_data, athlete_metrics, fit_data=None, zone_sets=None, **kwargs):
        if raw_data["activityId"] == "bad-1":
            raise ValueError("poisoned transform (unit test)")
        return orig(self, raw_data, athlete_metrics, fit_data, zone_sets=zone_sets, **kwargs)

    monkeypatch.setattr(GarminTransformer, "transform", poisoned)

    client = FakeGarmin(activities=[_activity("ok-1"), _activity("bad-1")])
    with session_scope(engine) as session:
        stats = SyncService(session).sync(client, days=2)

    assert stats["transformed"] == 1
    assert stats["transform_failed"] == 1

    with session_scope(engine) as session:
        bad = session.execute(
            select(RawActivity).where(RawActivity.provider_activity_id == "bad-1")
        ).scalar_one()
        assert bad.processed is False  # left queued — retries on the next sync


def test_retransform_reads_each_fit_blob_once_under_its_raws_lock(engine, monkeypatch):
    """A history rebuild must not hydrate every stored FIT blob at once.

    The one read of each blob is the locked re-read of its raw (``_lock_raw``,
    #145) — one ``SELECT … FOR UPDATE`` per activity, never the batch load — so
    memory is bounded by one activity, and the bytes the transform parses are
    the bytes on the row once the lock is held, not the ones loaded before a
    wait on another writer.
    """
    monkeypatch.setattr("traen.sync.service.TRANSFORM_BATCH_SIZE", 2)
    monkeypatch.setattr("traen.sync.transform.parse_fit", lambda _b: make_run_fit_data())

    with session_scope(engine) as session:
        for i in range(5):
            session.add(
                RawActivity(
                    provider="garmin",
                    provider_activity_id=f"batch-{i}",
                    raw_data=_activity(f"batch-{i}"),
                    fit_data=b"fit-bytes",
                    generated_by="sync",
                    processed=False,
                )
            )

    blob_selects: list[str] = []

    def count_blob_selects(_conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().startswith("SELECT") and "raw_activities.fit_data" in statement:
            blob_selects.append(statement)

    event.listen(engine, "before_cursor_execute", count_blob_selects)
    try:
        with session_scope(engine) as session:
            stats = SyncService(session).retransform()
    finally:
        event.remove(engine, "before_cursor_execute", count_blob_selects)

    assert stats == {"transformed": 5, "transform_failed": 0}
    assert len(blob_selects) == 5  # once per raw — never per batch
    assert all("FOR UPDATE" in statement for statement in blob_selects)


def test_transform_pipeline_summary_only(engine):
    """FIT download fails → summary-only transform still yields an ActivityResult.

    Exercises the no-candidates path end-to-end: with no threshold candidates
    in the DB, the pipeline yields empty metrics/zones and the transformer
    must fall back to defaults.
    """
    client = FakeGarmin(activities=[_activity("333")])
    with session_scope(engine) as session:
        svc = SyncService(session)
        svc.sync(client, days=2)

    with session_scope(engine) as session:
        result = session.execute(select(ActivityResult)).scalars().one()
        assert result.sport_type == SportType.RUN
        assert result.duration_minutes == 45
        assert result.avg_hr == 150
        # FIT failed → summary-only path; avg_hr present → "partial" tier; no
        # anchors in the DB → the flat per-hour fallback, and the row says so.
        assert result.data_tier == "partial"
        assert result.load_basis == LoadBasis.DURATION
        assert result.load_score is not None
        # interval_summary must be persisted (not silently dropped)
        assert result.interval_summary is not None, (
            "interval_summary was not persisted — check TransformerResult and service._transform_unprocessed"
        )
        raw = session.execute(select(RawActivity)).scalars().one()
        assert raw.processed is True


def test_reprocess_with_late_fit_replaces_result(engine, monkeypatch):
    """Late-arriving FIT bytes trigger a reprocess that REPLACES the old result.

    First sync: FIT download fails → summary-only ActivityResult ("partial").
    Second sync: FIT bytes arrive → the raw row is marked unprocessed and the
    transform must delete the stale result (and children) before inserting the
    new FIT-based one — exactly one ActivityResult must remain.
    """
    client = FakeGarmin(activities=[_activity("555")])
    with session_scope(engine) as session:
        SyncService(session).sync(client, days=2)

    # Second sync: FIT downloads succeed; bytes are fake, so stub the parser.
    monkeypatch.setattr("traen.sync.transform.parse_fit", lambda _b: make_run_fit_data())
    client2 = FakeGarmin(activities=[_activity("555")], fit_bytes=b"fake-fit-bytes")
    with session_scope(engine) as session:
        SyncService(session).sync(client2, days=2)

    with session_scope(engine) as session:
        results = session.execute(select(ActivityResult)).scalars().all()
        assert len(results) == 1
        result = results[0]
        assert result.data_tier == "full"  # reflects the FIT data path
        # No orphaned children from the deleted summary-only result
        split_parents = set(session.execute(select(ActivitySplit.activity_result_id)).scalars())
        assert split_parents <= {result.id}
        effort_parents = set(session.execute(select(PeakEffort.activity_result_id)).scalars())
        assert effort_parents <= {result.id}
        raw = session.execute(select(RawActivity)).scalars().one()
        assert raw.processed is True


def test_existing_fit_activity_refreshes_changed_summary_without_redownload(engine, monkeypatch):
    monkeypatch.setattr("traen.sync.transform.parse_fit", lambda _b: make_run_fit_data())
    original = _activity("refresh-1")
    client = FakeGarmin(activities=[original], fit_bytes=b"fit")
    with session_scope(engine) as session:
        SyncService(session).sync(client, days=2)

    changed = {**original, "activityName": "Corrected Run", "duration": 3000.0}
    client2 = FakeGarmin(activities=[changed], fit_bytes=b"unused")
    with session_scope(engine) as session:
        stats = SyncService(session).sync(client2, days=2)

    assert client2.download_calls == []
    assert stats["new_activities"] == 0
    assert stats["transformed"] == 1
    with session_scope(engine) as session:
        raw = session.execute(select(RawActivity)).scalars().one()
        result = session.execute(select(ActivityResult)).scalars().one()
        assert raw.raw_data["activityName"] == "Corrected Run"
        assert result.title == "Corrected Run"
        assert result.duration_minutes == 50


def test_recent_existing_activity_refreshes_changed_detail(engine, monkeypatch):
    monkeypatch.setattr("traen.sync.transform.parse_fit", lambda _b: make_run_fit_data())
    activity = _activity("detail-refresh")
    activity["startTimeGMT"] = f"{athlete_today().isoformat()} 07:00:00"

    class DetailGarmin(FakeGarmin):
        def __init__(self, rpe):
            super().__init__(activities=[activity], fit_bytes=b"fit")
            self.rpe = rpe

        def get_activity(self, activity_id):
            return {"summaryDTO": {"directWorkoutRpe": self.rpe}}

        def get_activity_weather(self, activity_id):
            return {"temp": 60}

    with session_scope(engine) as session:
        SyncService(session).sync(DetailGarmin(20), days=2)
    second = DetailGarmin(50)
    with session_scope(engine) as session:
        stats = SyncService(session).sync(second, days=2)

    assert second.download_calls == []
    assert stats["transformed"] == 1
    with session_scope(engine) as session:
        assert session.execute(select(ActivityResult.workout_rpe)).scalar_one() == 50


class _RichGarmin(FakeGarmin):
    """The two rich-sync endpoints, scripted per call and counted. An answer that
    is an exception is raised; a script exhausted answers None."""

    def __init__(self, activities, *, details=(), weathers=()):
        super().__init__(activities=activities)
        self._details = list(details)
        self._weathers = list(weathers)
        self.detail_calls = 0
        self.weather_calls = 0

    def get_activity(self, activity_id):
        self.detail_calls += 1
        answer = self._details.pop(0) if self._details else None
        if isinstance(answer, Exception):
            raise answer
        return answer

    def get_activity_weather(self, activity_id):
        self.weather_calls += 1
        answer = self._weathers.pop(0) if self._weathers else None
        if isinstance(answer, Exception):
            raise answer
        return answer


def _raw_extras(engine, provider_id: str | None = None) -> tuple:
    with session_scope(engine) as session:
        stmt = select(RawActivity.detail_data, RawActivity.weather_data)
        if provider_id is not None:
            stmt = stmt.where(RawActivity.provider_activity_id == provider_id)
        row = session.execute(stmt).one()
        return row.detail_data, row.weather_data


def test_a_fruitless_detail_or_weather_fetch_is_marked_and_never_asked_again(engine):
    """Garmin answered "nothing" for an old activity: `{}` is stored as the
    marker, the transformer reads it as absent, and the next sync — which still
    LISTS the activity (the wide window) — calls neither endpoint. Without the
    marker a None answer is SQL NULL and would be re-fetched every sync."""
    client = _RichGarmin([_activity("no-extras")])  # every answer None
    with session_scope(engine) as session:
        SyncService(session).sync(client, days=2)
    assert (client.detail_calls, client.weather_calls) == (1, 1)
    assert _raw_extras(engine) == ({}, {})
    with session_scope(engine) as session:
        has = session.execute(
            select(RawActivity.detail_data.isnot(None), RawActivity.weather_data.isnot(None))
        ).one()
        assert tuple(has) == (True, True)
        result = session.execute(select(ActivityResult)).scalar_one()
        assert result.feel is None and result.workout_rpe is None and result.weather is None

    with session_scope(engine) as session:
        SyncService(session).sync(client, days=2)
    assert (client.detail_calls, client.weather_calls) == (1, 1)
    assert _raw_extras(engine) == ({}, {})


def _http_error(status: int, reason: str) -> Exception:
    """An HTTP error from a data endpoint as garminconnect 0.3.2 raises it: the native client's
    `API Error <status>`, re-raised by the `connectapi` wrapper as a connection error with the
    status only in its text (the wrapper finds no status attribute, so a 429 arrives this way too;
    `test_garminconnects_own_http_errors_are_read_by_their_status` pins the wording)."""
    from garminconnect import GarminConnectConnectionError

    native = GarminConnectConnectionError(f"API Error {status} - {reason}")
    error = GarminConnectConnectionError(f"HTTP error: {native}")
    error.__cause__ = native
    return error


def _not_found() -> Exception:
    return _http_error(404, "Not Found")


def _rate_limited() -> Exception:
    return _http_error(429, "Too Many Requests")


def _timed_out() -> Exception:
    from garminconnect import GarminConnectConnectionError

    return GarminConnectConnectionError(
        "Connection error: HTTPSConnectionPool(host='connectapi.garmin.com', port=443): Read timed out."
    )


def test_a_404_is_a_definite_empty_answer_and_is_never_asked_again(engine):
    """Garmin answered 404 for an old activity (nothing to give): the `{}` marker is stored, as for
    a None answer, and the wide listing window stops asking."""
    old = _RichGarmin([_activity("old")], details=[_not_found()], weathers=[_not_found()])
    for _ in range(2):
        with session_scope(engine) as session:
            SyncService(session).sync(old, days=2)
    assert (old.detail_calls, old.weather_calls) == (1, 1)
    assert _raw_extras(engine, "old") == ({}, {})


def test_garminconnects_own_http_errors_are_read_by_their_status(monkeypatch):
    """The 404 test reads garminconnect's wording, because its errors carry no status attribute. This
    pins that wording on Garmin's own client: its HTTP layer stubbed (no request leaves the process),
    the detail and weather calls answered 404, 429 and 503. An upgrade that rewords the errors fails
    here, instead of quietly turning every 404 into `DETAIL_RETRY_DAYS` of retries."""
    import requests
    from garminconnect import Garmin

    from traen.sync.fetch import _fetch_extra

    status: dict[str, int] = {}

    class _Answer:
        text = '{"message": "Garmin says no"}'

        def __init__(self, code: int):
            self.status_code = code

        def json(self):
            return {"message": "Garmin says no"}

    def _request(self, method, url, **kwargs):
        assert url.startswith("https://connectapi.garmin.com/activity-service/activity/4242")
        return _Answer(status["code"])

    monkeypatch.setattr(requests.Session, "request", _request)
    # garminconnect's own backoff between its retries of a 503: recorded, not waited. The target is
    # `time.sleep` itself (`_common` reaches it through its `time` import), which a single-threaded
    # test may patch for the whole process.
    slept: list[float] = []
    monkeypatch.setattr("garminconnect.api._common.time.sleep", slept.append)
    client = Garmin()
    client.client.di_token = "unsigned"  # the client counts itself signed in; nothing is sent anywhere
    for method in ("get_activity", "get_activity_weather"):
        status["code"] = 404
        assert _fetch_extra(client, method, 4242, retry_spent=False) == {}
        for code in (429, 503):
            status["code"] = code
            assert _fetch_extra(client, method, 4242, retry_spent=False) is None
            assert _fetch_extra(client, method, 4242, retry_spent=True) == {}
    assert slept, "the 503s went through garminconnect's own retries"


def test_only_a_404_garmin_answered_is_read_as_not_found():
    """A 404 is read where garminconnect leaves its status: in the error's text or its explicit
    cause's, or on a requests `HTTPError`'s response. A 429, a 503, a timeout whose URL holds a 404,
    and a failure raised while a 404 was being handled are no answer about the activity: imagined, a
    404 stores `{}` and an old activity is never asked again."""
    import requests
    from garminconnect import GarminConnectConnectionError

    from traen.sync.fetch import _answered_not_found

    response = requests.Response()
    response.status_code = 404
    assert _answered_not_found(_not_found())
    assert _answered_not_found(_not_found().__cause__)
    assert _answered_not_found(requests.HTTPError(response=response))
    url_404 = GarminConnectConnectionError(
        "Connection error: HTTPSConnectionPool(host='connectapi.garmin.com', port=443): Max retries exceeded "
        "with url: /activity-service/activity/404/weather"
    )
    for other in (_rate_limited(), _http_error(503, "Service Unavailable"), _timed_out(), url_404):
        assert not _answered_not_found(other), other
    try:
        try:
            raise _not_found()
        except GarminConnectConnectionError:
            raise _timed_out()  # no `from`: the implicit context is the point
    except GarminConnectConnectionError as later:
        assert later.__context__ is not None and later.__cause__ is None
        assert not _answered_not_found(later)


def test_a_failing_refetch_on_the_mutable_edge_keeps_the_payload_it_found(engine):
    """A recent activity is re-asked every sync. Once its detail and weather have landed, a 429, a
    timeout or a 404 on a later re-fetch leaves both as they are: a failure is no answer, and the
    `{}` marker never replaces a payload."""
    activity = _activity("kept")
    activity["startTimeGMT"] = f"{athlete_today().isoformat()} 07:00:00"
    client = _RichGarmin(
        [activity],
        details=[{"summaryDTO": {"directWorkoutRpe": 60}}, _rate_limited(), _timed_out(), _not_found()],
        weathers=[{"temp": 41}, _rate_limited(), _timed_out(), _not_found()],
    )
    for _ in range(4):
        with session_scope(engine) as session:
            SyncService(session).sync(client, days=2)
    assert (client.detail_calls, client.weather_calls) == (4, 4)
    assert _raw_extras(engine) == ({"summaryDTO": {"directWorkoutRpe": 60}}, {"temp": 41})


def test_a_fetch_that_raises_leaves_the_column_unset_and_the_next_sync_asks_again(engine):
    """BH-64: a 429 or a timeout stored the same `{}` marker as an empty answer, so an activity
    older than the 2-day mutable edge never got its watch RPE, feel or weather. An exception now
    leaves the column as it was (NULL), the next sync asks again, and the answer lands."""
    old = _RichGarmin(
        [_activity("old")],
        details=[_rate_limited(), {"summaryDTO": {"directWorkoutRpe": 30, "directWorkoutFeel": 50}}],
        weathers=[_timed_out(), {"temp": 50}],
    )
    with session_scope(engine) as session:
        SyncService(session).sync(old, days=2)
    assert _raw_extras(engine, "old") == (None, None)
    with session_scope(engine) as session:
        SyncService(session).sync(old, days=2)
    assert (old.detail_calls, old.weather_calls) == (2, 2)
    assert _raw_extras(engine, "old") == ({"summaryDTO": {"directWorkoutRpe": 30, "directWorkoutFeel": 50}},
                                          {"temp": 50})
    with session_scope(engine) as session:
        assert session.execute(select(ActivityResult.workout_rpe)).scalar_one() == 30
    with session_scope(engine) as session:  # stored now, and old: not asked a third time
        SyncService(session).sync(old, days=2)
    assert (old.detail_calls, old.weather_calls) == (2, 2)

    fresh_activity = _activity("fresh")
    fresh_activity["startTimeGMT"] = f"{athlete_today().isoformat()} 07:00:00"
    fresh = _RichGarmin(
        [fresh_activity],
        details=[_rate_limited(), {"summaryDTO": {"directWorkoutRpe": 30}}],
        weathers=[_rate_limited(), {"temp": 50}],
    )
    with session_scope(engine) as session:
        SyncService(session).sync(fresh, days=2)
    assert _raw_extras(engine, "fresh") == (None, None)
    with session_scope(engine) as session:
        SyncService(session).sync(fresh, days=2)
    assert _raw_extras(engine, "fresh") == ({"summaryDTO": {"directWorkoutRpe": 30}}, {"temp": 50})


def test_a_fetch_that_keeps_failing_is_marked_once_its_retry_bound_has_passed(engine):
    """The retry is bounded by the activity's ingest: past `DETAIL_RETRY_DAYS` a failing fetch
    stores `{}` and the activity stops being asked about — the cost the marker exists to cap."""
    from sqlalchemy import func, update

    from traen.sync.fetch import DETAIL_RETRY_DAYS

    flaky = _RichGarmin([_activity("flaky")], details=[_timed_out()] * 3, weathers=[_timed_out()] * 3)
    with session_scope(engine) as session:
        SyncService(session).sync(flaky, days=2)
    assert _raw_extras(engine) == (None, None)
    # The database stamps `ingested_at`, so the test ages it on the database's clock.
    with session_scope(engine) as session:
        session.execute(update(RawActivity).values(
            ingested_at=func.now() - timedelta(days=DETAIL_RETRY_DAYS, hours=1)
        ))
    with session_scope(engine) as session:
        SyncService(session).sync(flaky, days=2)
    assert (flaky.detail_calls, flaky.weather_calls) == (2, 2)
    assert _raw_extras(engine) == ({}, {})
    with session_scope(engine) as session:
        SyncService(session).sync(flaky, days=2)
    assert (flaky.detail_calls, flaky.weather_calls) == (2, 2)


@pytest.mark.parametrize(
    "zone, start_gmt, refetched",
    [
        # 22:30 UTC on the 11th is 00:30 on the 12th in Copenhagen: two local days ago, inside the edge.
        ("Europe/Copenhagen", "2026-10-11 22:30:00", True),
        # 02:30 UTC on the 12th is 22:30 on the 11th in New York: three local days ago, outside it.
        ("America/New_York", "2026-10-12 02:30:00", False),
    ],
)
def test_the_mutable_edge_reads_the_activitys_day_on_the_athletes_calendar(engine, zone, start_gmt, refetched):
    """BH-89: the 2-day re-fetch of detail (the watch RPE, feel) and weather compared the UTC date
    of `startTimeGMT` with the athlete's today — a day short after local midnight east of UTC, a
    day long every evening west of it. The edge is the activity's day on the athlete's calendar."""
    import datetime as dt
    from zoneinfo import ZoneInfo

    import time_machine

    from traen.timezone import use_athlete_zone

    activity = _activity("edge")
    activity["startTimeGMT"] = start_gmt
    client = _RichGarmin([activity], details=[{"summaryDTO": {"directWorkoutRpe": 20}},
                                              {"summaryDTO": {"directWorkoutRpe": 40}}])
    noon = dt.datetime(2026, 10, 14, 12, 0, tzinfo=ZoneInfo(zone))
    for _ in range(2):
        with use_athlete_zone(zone), time_machine.travel(noon, tick=False), session_scope(engine) as session:
            SyncService(session).sync(client, days=2)
    assert client.detail_calls == (2 if refetched else 1)
    with session_scope(engine) as session:
        assert session.execute(select(ActivityResult.workout_rpe)).scalar_one() == (40 if refetched else 20)


def test_activity_date_converts_the_gmt_start_and_falls_back_to_the_local_one():
    """The listing row's day: `startTimeGMT` through the athlete's zone (the transformer's own
    parser), else the device's `startTimeLocal` as written, else None."""
    import datetime as dt
    from zoneinfo import ZoneInfo

    from traen.sync.fetch import activity_date as _activity_date

    plus_two = dt.timezone(dt.timedelta(hours=2))
    new_york = ZoneInfo("America/New_York")
    local = {"startTimeLocal": "2026-10-12 00:30:00"}
    assert _activity_date({"startTimeGMT": "2026-10-11 22:30:00"}, plus_two) == date(2026, 10, 12)
    assert _activity_date({"startTimeGMT": "2026-10-12 02:30:00"}, new_york) == date(2026, 10, 11)
    assert _activity_date(local, plus_two) == date(2026, 10, 12)
    assert _activity_date({"startTimeGMT": "not a time", **local}, plus_two) == date(2026, 10, 12)
    assert _activity_date({}, plus_two) is None


def test_inside_the_mutable_window_a_payload_replaces_the_marker_but_not_the_reverse(engine):
    """Recent activities are re-asked every sync (Garmin still edits them): a
    real answer overwrites `{}`, and a later empty answer never erases it."""
    activity = _activity("fresh")
    activity["startTimeGMT"] = f"{athlete_today().isoformat()} 07:00:00"
    client = _RichGarmin(
        [activity],
        details=[None, {"summaryDTO": {"directWorkoutRpe": 40}}, None],
        weathers=[None, {"temp": 50}, None],
    )
    for _ in range(3):
        with session_scope(engine) as session:
            SyncService(session).sync(client, days=2)
    assert (client.detail_calls, client.weather_calls) == (3, 3)
    assert _raw_extras(engine) == ({"summaryDTO": {"directWorkoutRpe": 40}}, {"temp": 50})
    with session_scope(engine) as session:
        result = session.execute(select(ActivityResult)).scalar_one()
        assert result.workout_rpe == 40 and result.weather["temp_c"] == 10.0


def _bike_activity(provider_id: str) -> dict:
    return {
        "activityId": provider_id,
        "activityName": "Evening Ride",
        "startTimeGMT": "2026-06-08 17:00:00",
        "activityType": {"typeKey": "cycling"},
        "duration": 3600.0,
        "distance": 30000.0,
        "averageHR": 145.0,
        "maxHR": 168.0,
        "avgPower": 240,
    }


def _ftp_candidate(value: float, source_date: date) -> ThresholdAnchorCandidate:
    """Sanctioned direct ThresholdAnchorCandidate insert — test seeding only;
    production reads go through get_threshold_state / build_threshold_dict."""
    return ThresholdAnchorCandidate(
        sport=AnchorSport.CYCLING,
        anchor_id=AnchorId.FTP,
        value=value,
        unit="W",
        source_type=CandidateSourceType.PROTOCOL_TEST,
        source_date=source_date,
        protocol_quality=ProtocolQuality.HIGH,
        outlier_status=OutlierStatus.NONE,
        sport_specificity_ok=True,
    )


def test_threshold_pipeline_feeds_transformer(engine):
    """With an authoritative FTP candidate, the transform path receives thresholds
    — the ones in force on the ACTIVITY'S day (a week after the test), not today's."""
    ride_day = date(2026, 6, 8)  # _bike_activity's startTimeGMT
    with session_scope(engine) as session:
        session.add(_ftp_candidate(268.0, ride_day - timedelta(days=7)))  # fresh on the ride's day

    client = FakeGarmin(activities=[_bike_activity("777")])
    with session_scope(engine) as session:
        svc = SyncService(session)
        # The transformer input dict carries the FTP selected as of the ride's day.
        assert svc._get_athlete_metrics(as_of=ride_day) == {"ftp": 268.0}
        # And zone sets are derived from the same candidate (bike power zones).
        zone_sets = svc._get_zone_sets(as_of=ride_day)
        assert any(zs.threshold_value == 268.0 for zs in zone_sets)
        svc.sync(client, days=2)

    with session_scope(engine) as session:
        result = session.execute(select(ActivityResult)).scalars().one()
        assert result.sport_type == SportType.BIKE
        # Summary-only bike path: load_score/intensity_ratio require FTP —
        # both were None before the threshold pipeline was wired in.
        assert result.load_score is not None
        assert result.intensity_ratio == pytest.approx(240 / 268.0, abs=0.001)


def test_transform_resolves_anchors_as_of_each_activitys_day(engine, monkeypatch):
    """Audit §2.1. An FTP declared 1 May and a new one declared 1 June: in ONE
    run, without a retransform, the May ride is judged against 250 W and the
    June ride against 254 W — the anchors in force on each ride's own day, not
    today's for both. And the pipeline runs once per distinct day, not per
    activity: two rides on 15 June share one pass.

    (254, not 270: two protocol tests more than 5 % apart read as a major
    disagreement between trustworthy sources and the confidence scorer withholds
    the fresh anchor from the load dict — the admission rule, not the as-of
    plumbing, and not what this test is about.)"""
    import traen.sync.service as service_mod

    with session_scope(engine) as session:
        session.add(_ftp_candidate(250.0, date(2026, 5, 1)))
        session.add(_ftp_candidate(254.0, date(2026, 6, 1)))

    seen: list[date] = []
    real = service_mod.build_threshold_dict

    def spy(db, *, as_of=None, include_stale=False):
        seen.append(as_of)
        return real(db, as_of=as_of, include_stale=include_stale)

    monkeypatch.setattr(service_mod, "build_threshold_dict", spy)

    rides = [
        {**_bike_activity("may"), "startTimeGMT": "2026-05-15 07:00:00"},
        {**_bike_activity("june"), "startTimeGMT": "2026-06-15 07:00:00"},
        {**_bike_activity("june-evening"), "startTimeGMT": "2026-06-15 17:00:00"},
    ]
    with session_scope(engine) as session:
        for raw in rides:
            session.add(
                RawActivity(
                    provider="garmin", provider_activity_id=raw["activityId"], raw_data=raw,
                    generated_by="sync", processed=False,
                )
            )
    with session_scope(engine) as session:
        stats = SyncService(session).retransform()
    assert stats == {"transformed": 3, "transform_failed": 0}

    with session_scope(engine) as session:
        ratio = {
            raw.provider_activity_id: act.intensity_ratio
            for act, raw in session.execute(
                select(ActivityResult, RawActivity).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            ).all()
        }
    assert ratio["may"] == pytest.approx(240 / 250.0, abs=0.001)
    assert ratio["june"] == pytest.approx(240 / 254.0, abs=0.001)
    assert ratio["june-evening"] == pytest.approx(240 / 254.0, abs=0.001)
    # One pass per distinct day (the two-pass stale fallback is inside the one call), at the
    # day's scoring horizon.
    assert sorted(seen, key=lambda horizon: horizon.as_of) == [
        scoring_horizon(date(2026, 5, 15)), scoring_horizon(date(2026, 6, 15))]


@pytest.mark.parametrize("ids", ["ascending", "descending"])
def test_a_transform_runs_in_start_order_whatever_the_raw_ids(engine, monkeypatch, ids):
    """``RawActivity.id`` is a uuid4, so ordering the pass by it ran activities in a random order,
    and a day's anchors (read once per day, at its first activity) could depend on it: an anchor
    derived from stored rows, as the provisional LTHR is, sees an earlier day's ride only when the
    pass reached that ride first. The pass runs in start order now (then by id), so two rides on
    one day get the same anchors whatever ids their raws drew.

    The derived anchor is simulated: an FTP of 254 W once any ride before the day is stored, else
    250 W (both protocol tests 1.6 % apart, so the scorer admits either), read at the day's scoring
    horizon as the pipeline's own activity-derived anchors are."""
    import uuid

    import traen.sync.service as service_mod

    real = service_mod.build_threshold_dict

    def derived(db, *, as_of=None, include_stale=False):
        out = real(db, as_of=as_of, include_stale=include_stale)
        earlier = db.execute(select(ActivityResult.started_at)).scalars().all()
        if any(started <= as_of.activity_horizon for started in earlier):
            out = {**out, "ftp": 254.0}
        return out

    monkeypatch.setattr(service_mod, "build_threshold_dict", derived)
    order: list[str] = []
    real_transform = SyncService._transform_raw

    def recording(self, raw, *args, **kwargs):
        order.append(raw.provider_activity_id)
        return real_transform(self, raw, *args, **kwargs)

    monkeypatch.setattr(SyncService, "_transform_raw", recording)
    with session_scope(engine) as session:
        session.add(_ftp_candidate(250.0, date(2026, 5, 1)))
    rides = [  # start order; the ids run with it, or against it
        ("may-31", "2026-05-31 07:00:00"),
        ("june-1-morning", "2026-06-01T06:30:00.0"),
        ("june-1-evening", "2026-06-01 17:00:00"),
    ]
    numbers = range(1, 4) if ids == "ascending" else range(3, 0, -1)
    with session_scope(engine) as session:
        for (key, when), number in zip(rides, numbers, strict=True):
            session.add(RawActivity(
                id=uuid.UUID(int=number), provider="garmin", provider_activity_id=key, generated_by="sync",
                processed=False, raw_data={**_bike_activity(key), "startTimeGMT": when},
            ))
    with session_scope(engine) as session:
        assert SyncService(session).retransform() == {"transformed": 3, "transform_failed": 0}

    assert order == [key for key, _ in rides]
    with session_scope(engine) as session:
        ratio = {
            raw.provider_activity_id: act.intensity_ratio
            for act, raw in session.execute(
                select(ActivityResult, RawActivity).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            ).all()
        }
    assert ratio == pytest.approx(
        {"may-31": 240 / 250.0, "june-1-morning": 240 / 254.0, "june-1-evening": 240 / 254.0}, abs=0.001)


def test_the_start_order_reads_a_self_report_on_its_stated_clock_and_puts_an_unreadable_start_last():
    """A Garmin start is read in the athlete's zone, a self-report on its stated date and time (noon
    without one), so the two interleave on one wall clock; equal starts fall back to the id."""
    import uuid
    from zoneinfo import ZoneInfo

    from traen.sync.service import in_start_order

    ids = {name: uuid.UUID(int=n) for n, name in enumerate(
        ["unreadable", "noon-report", "evening-ride", "morning-report", "morning-ride", "same-start"], 1)}
    rows = [
        (ids["unreadable"], "garmin", "not a time", None, None),
        (ids["noon-report"], "manual", None, "2026-06-01", None),
        (ids["evening-ride"], "garmin", "2026-06-01 15:00:00", None, None),  # 17:00 in Copenhagen
        (ids["morning-report"], "manual", None, "2026-06-01", "08:30:00"),
        (ids["morning-ride"], "garmin", "2026-06-01T05:00:00.0", None, None),  # 07:00 in Copenhagen
        (ids["same-start"], "garmin", "2026-06-01 05:00:00", None, None),
    ]
    ordered = in_start_order(rows, ZoneInfo("Europe/Copenhagen"))
    names = {v: k for k, v in ids.items()}
    assert [names[i] for i in ordered] == [
        "morning-ride", "same-start", "morning-report", "noon-report", "evening-ride", "unreadable"]


def test_transform_one_does_not_serve_a_previous_calls_anchors(engine):
    """The per-day memo is a WITHIN-RUN cache and a single transform is its own
    run. A service instance reused across two `transform_one` calls, with a
    declaration landing between them, must re-resolve — otherwise the second
    row is costed against anchors that were already superseded when it ran.

    (254, not a rounder number: two protocol tests more than 5 % apart read as a
    major disagreement and the scorer withholds the fresh anchor from the load
    dict — the admission rule, not the memo, and not what this test is about.)"""
    ride_day = date(2026, 6, 8)  # _bike_activity's startTimeGMT
    with session_scope(engine) as session:
        session.add(_ftp_candidate(250.0, ride_day - timedelta(days=7)))

    with session_scope(engine) as session:
        first = RawActivity(
            provider="garmin", provider_activity_id="before", generated_by="sync", processed=False,
            raw_data=_bike_activity("before"),
        )
        second = RawActivity(
            provider="garmin", provider_activity_id="after", generated_by="sync", processed=False,
            raw_data=_bike_activity("after"),
        )
        session.add_all([first, second])
        session.flush()

        svc = SyncService(session)  # ONE service across both calls
        svc.transform_one(first)
        # A declaration lands mid-life, dated the ride's own day.
        session.add(_ftp_candidate(254.0, ride_day))
        session.flush()
        svc.transform_one(second)

    with session_scope(engine) as session:
        ratios = {
            raw.provider_activity_id: act.intensity_ratio
            for act, raw in session.execute(
                select(ActivityResult, RawActivity).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            ).all()
        }
    assert ratios["before"] == pytest.approx(240 / 250.0, abs=0.001)
    assert ratios["after"] == pytest.approx(240 / 254.0, abs=0.001)


def test_a_backdated_declaration_reaches_stored_rows_only_through_a_retransform(engine):
    """A candidate dated in the past changes nothing already stored until the
    rows dated on or after it are re-derived — and a retransform moves ONLY
    those, because every row is re-derived as of its own day. (The candidate is
    added directly here: a declaration through `declare_threshold` also queues
    its sport's recent Garmin activities for the next sync.)"""
    with session_scope(engine) as session:
        session.add(_ftp_candidate(250.0, date(2026, 5, 1)))
        for key, when in (("may", "2026-05-15 07:00:00"), ("june", "2026-06-15 07:00:00")):
            session.add(
                RawActivity(
                    provider="garmin", provider_activity_id=key, generated_by="sync", processed=False,
                    raw_data={**_bike_activity(key), "startTimeGMT": when},
                )
            )
    with session_scope(engine) as session:
        SyncService(session).retransform()

    def _ratios() -> dict[str, float]:
        with session_scope(engine) as session:
            return {
                raw.provider_activity_id: act.intensity_ratio
                for act, raw in session.execute(
                    select(ActivityResult, RawActivity).join(
                        RawActivity, RawActivity.id == ActivityResult.raw_activity_id
                    )
                ).all()
            }

    assert _ratios() == pytest.approx({"may": 240 / 250.0, "june": 240 / 250.0}, abs=0.001)

    # A declaration backdated to 1 June: stored rows are untouched by the write.
    with session_scope(engine) as session:
        session.add(_ftp_candidate(254.0, date(2026, 6, 1)))
    assert _ratios() == pytest.approx({"may": 240 / 250.0, "june": 240 / 250.0}, abs=0.001)

    # The retransform re-derives both rows, each as of its own day: only June moves.
    from traen.commands.db import mark_unprocessed

    with session_scope(engine) as session:
        mark_unprocessed(session, since=None)
    with session_scope(engine) as session:
        SyncService(session).retransform()
    assert _ratios() == pytest.approx({"may": 240 / 250.0, "june": 240 / 254.0}, abs=0.001)


def test_wellness_observations_written(engine):
    """A fake user-summary payload produces observed + correctly-stamped missing rows."""
    client = FakeGarmin(
        user_summary={
            "includesWellnessData": True,
            "restingHeartRate": 47,
            "averageStressLevel": 22,
            "bodyBatteryHighestValue": 90,
            "bodyBatteryLowestValue": 30,
            "lastSyncTimestampGMT": "2026-06-11T06:00:00.0",
        }
    )
    with session_scope(engine) as session:
        svc = SyncService(session)
        stats = svc.sync(client, days=1)

    assert stats["wellness_days"] == 2

    with session_scope(engine) as session:
        rows = session.execute(select(WellnessObservation)).scalars().all()
        # every metric per day, 2 days
        assert len(rows) == 2 * len(WellnessMetric)

        rhr = [r for r in rows if r.metric == WellnessMetric.RESTING_HR]
        assert all(r.status == WellnessStatus.OBSERVED for r in rhr)
        assert all(r.value == 47.0 for r in rhr)

        # sleep endpoints returned None payloads → worn-no-signal missingness
        sleep = [r for r in rows if r.metric == WellnessMetric.SLEEP_DURATION]
        assert all(r.status == WellnessStatus.MISSING_WORN_NO_SIGNAL for r in sleep)
        assert all(r.value is None for r in sleep)


def test_first_run_default_window_is_180_days(engine):
    """Empty DB + days=None → sync requests a 180-day window."""
    expected_today = athlete_today()  # captured BEFORE sync to survive midnight rollover
    client = FakeGarmin()
    with session_scope(engine) as session:
        svc = SyncService(session)
        svc.sync(client)

    assert len(client.activity_calls) == 1
    start_str, end_str = client.activity_calls[0]
    start = date.fromisoformat(start_str)
    end = date.fromisoformat(end_str)
    assert end - start == timedelta(days=180)
    assert end in {expected_today, athlete_today()}


def test_incremental_sync_starts_from_completed_window_end(engine):
    """After a completed sync, days=None resumes the INCREMENTAL window from that
    sync's window end. That window drives wellness — the per-day-expensive axis —
    so it must stay narrow even though the activity listing reaches much further
    back (see test_listing_window_reaches_back_past_incremental_start)."""
    client = FakeGarmin(activities=[_activity("444")])
    with session_scope(engine) as session:
        SyncService(session).sync(client, days=1)

    with session_scope(engine) as session:
        first_window_end = session.execute(select(SyncRun)).scalars().one().window_end

    client2 = FakeGarmin()
    with session_scope(engine) as session:
        SyncService(session).sync(client2)

    with session_scope(engine) as session:
        runs = session.execute(select(SyncRun).order_by(SyncRun.completed_at, SyncRun.id)).scalars().all()
        assert len(runs) == 2
        assert runs[1].window_start == first_window_end


def test_listing_window_reaches_back_past_incremental_start(engine):
    """The activity LISTING is decoupled from the incremental window.

    Garmin's listing filters on activity START DATE while data arrives by UPLOAD
    time, so an incremental window that has advanced past a day can never see a
    late upload for it. Listing is the cheap axis (paginated by activity count,
    not window width), so it always reaches back the configured lookback."""
    from traen.config import get_settings

    with session_scope(engine) as session:
        SyncService(session).sync(FakeGarmin(), days=1)  # advance the window to today

    client = FakeGarmin()
    with session_scope(engine) as session:
        SyncService(session).sync(client)

    start_str, end_str = client.activity_calls[0]
    lookback = get_settings().sync_listing_lookback_days
    assert date.fromisoformat(end_str) - date.fromisoformat(start_str) == timedelta(days=lookback)


def test_deep_repair_bounds_wellness_but_not_the_listing(engine, monkeypatch):
    """`--days N` past WELLNESS_MAX_PULL_DAYS lists activities for all N days
    and pulls wellness for the bound only. The 2026-07 full-history backfills
    (`--days 3650`) walked the five-calls-per-day wellness pull back to 2016 —
    9 050 all-missing rows per athlete, years before a wellness wearable — and
    nothing served reads wellness further back than the bound."""
    import traen.sync.service as service

    # 365-day maximum `wellness` tool window + its 28-day baseline context.
    assert service.WELLNESS_MAX_PULL_DAYS == 400
    monkeypatch.setattr(service, "WELLNESS_MAX_PULL_DAYS", 10)
    today = athlete_today()
    client = FakeGarmin()
    with session_scope(engine) as session:
        stats = SyncService(session).sync(client, days=30)

    start_str, end_str = client.activity_calls[0]
    assert date.fromisoformat(end_str) - date.fromisoformat(start_str) == timedelta(days=30)
    assert stats["wellness_days"] == 11  # today-10 .. today, inclusive
    assert client.user_summary_calls == 11
    with session_scope(engine) as session:
        run = session.execute(select(SyncRun)).scalars().one()
        assert run.window_start in {today - timedelta(days=30), athlete_today() - timedelta(days=30)}
        oldest_wellness = session.execute(
            select(WellnessObservation.date).order_by(WellnessObservation.date).limit(1)
        ).scalar_one()
        assert oldest_wellness >= today - timedelta(days=10)


def test_wide_listing_does_not_widen_the_expensive_wellness_window(engine):
    """The efficiency claim the whole design rests on.

    Listing is cheap (paginated by activity count, so 45 days costs about one
    extra HTTP call) while wellness costs FIVE endpoint calls per day. Widening
    the listing must therefore not drag wellness with it — otherwise looking back
    45 days would cost 225 wellness calls per sync instead of ~10."""
    from traen.config import get_settings

    with session_scope(engine) as session:
        SyncService(session).sync(FakeGarmin(), days=1)

    client = FakeGarmin()
    with session_scope(engine) as session:
        SyncService(session).sync(client)

    lookback = get_settings().sync_listing_lookback_days
    start_str, end_str = client.activity_calls[0]
    assert date.fromisoformat(end_str) - date.fromisoformat(start_str) == timedelta(days=lookback)
    # Wellness stayed on the narrow incremental window — the trailing mutable edge
    # only, nowhere near the listing's reach.
    assert client.user_summary_calls <= 2


def test_volatile_listing_keys_do_not_force_a_retransform(engine, monkeypatch):
    """Garmin flips several booleans per request without anything changing.

    Measured on 2026-08-09: nine such keys differed on 36 of 45 already-stored
    activities. With a wide listing window, treating those as real changes would
    force ~36 FIT re-parses on every sync for nothing. The mirror still stores the
    fresh payload; only the RE-TRANSFORM is suppressed."""
    monkeypatch.setattr("traen.sync.transform.parse_fit", lambda _b: make_run_fit_data())
    activity = _activity("volatile-1")
    activity["isFavorite"] = False
    activity["isPR"] = False

    with session_scope(engine) as session:
        SyncService(session).sync(FakeGarmin(activities=[activity], fit_bytes=b"f"), days=2)

    flipped = dict(activity, isFavorite=True, isPR=True)
    with session_scope(engine) as session:
        SyncService(session).sync(FakeGarmin(activities=[flipped], fit_bytes=b"f"), days=2)

    with session_scope(engine) as session:
        raw = session.execute(select(RawActivity)).scalars().one()
        assert raw.processed is True  # never re-queued
        assert raw.raw_data["isFavorite"] is True  # but the mirror IS up to date

    # A change the transform can actually see still re-queues it.
    real = dict(flipped, distance=12345.0)
    with session_scope(engine) as session:
        stats = SyncService(session).sync(FakeGarmin(activities=[real], fit_bytes=b"f"), days=2)
    assert stats["transformed"] == 1


def test_late_uploaded_activity_is_still_ingested(engine):
    """THE regression: two rides on 2026-08-07 uploaded two days late and became
    permanently invisible, because every future window started after their date.

    A day already behind the incremental window must still be ingested."""
    with session_scope(engine) as session:
        SyncService(session).sync(FakeGarmin(), days=1)  # window now ends today

    late = _activity("late-upload")
    late_day = athlete_today() - timedelta(days=4)  # older than any incremental window
    late["startTimeGMT"] = f"{late_day.isoformat()} 07:00:00"

    with session_scope(engine) as session:
        stats = SyncService(session).sync(FakeGarmin(activities=[late]))

    assert stats["new_activities"] == 1
    with session_scope(engine) as session:
        raw = session.execute(
            select(RawActivity).where(RawActivity.provider_activity_id == "late-upload")
        ).scalars().one()
        assert raw.processed is True


def test_failed_sync_records_a_row_and_does_not_advance_window(engine, monkeypatch):
    """A sync that raises must leave EVIDENCE and must not advance the window.

    Recording only successes made a crashed sync and a healthy one produce the
    same artefact — none — so a broken feed was indistinguishable from a quiet
    athlete. The row is written; it just does not move the window."""

    def boom(self, *args, **kwargs):
        raise RuntimeError("wellness exploded")

    monkeypatch.setattr("traen.sync.service.sync_wellness_range", boom)
    client = FakeGarmin()
    with pytest.raises(RuntimeError):
        with session_scope(engine) as session:
            SyncService(session).sync(client)

    with session_scope(engine) as session:
        run = session.execute(select(SyncRun)).scalars().one()
        assert run.status == "failed"
        assert "wellness exploded" in run.error

    monkeypatch.undo()
    client2 = FakeGarmin()
    with session_scope(engine) as session:
        SyncService(session).sync(client2)

    start_str, end_str = client2.activity_calls[0]
    start = date.fromisoformat(start_str)
    end = date.fromisoformat(end_str)
    # No completed run on record → still the full first-run default window
    assert end - start == timedelta(days=180)


#: A connection string with a password, as libpq quotes one into a connection failure.
_LEAKED_DSN = "postgresql://traen_owner:s3cret-pw@db.example:5432/traen"


def _failed_run_error(engine, monkeypatch, exc: BaseException) -> str:
    """Make the wellness pull raise ``exc``, run a sync, and return the stored ``SyncRun.error``."""

    def boom(self, *args, **kwargs):
        raise exc

    monkeypatch.setattr("traen.sync.service.sync_wellness_range", boom)
    with pytest.raises(type(exc)):
        with session_scope(engine) as session:
            SyncService(session).sync(FakeGarmin())
    with session_scope(engine) as session:
        return session.execute(select(SyncRun.error)).scalars().one()


def test_a_failed_sync_stores_a_database_error_as_its_type_and_sqlstate(engine, monkeypatch):
    """libpq quotes the connection string, password included, into a connection failure.
    ``SyncRun.error`` reaches ``sync_status`` and ``traen doctor``, so a database error is
    stored as the driver's type and SQLSTATE, never its text (WP31 fix 3)."""
    import psycopg
    from sqlalchemy.exc import OperationalError

    orig = psycopg.errors.ConnectionFailure(f'connection to server failed: "{_LEAKED_DSN}"')
    error = _failed_run_error(engine, monkeypatch, OperationalError("SELECT 1", {}, orig))

    assert "s3cret-pw" not in error and "postgresql://" not in error
    assert error == "database error (ConnectionFailure, SQLSTATE 08006)"


def test_a_failed_sync_finds_a_database_error_wrapped_in_another(engine, monkeypatch):
    """A non-database exception raised from (or while handling) a database error says it
    is one: its own message may have copied the driver's text."""
    import psycopg

    try:
        try:
            raise psycopg.OperationalError(f"could not connect: {_LEAKED_DSN}")
        except psycopg.OperationalError as inner:
            raise RuntimeError(f"pull aborted: {_LEAKED_DSN}") from inner
    except RuntimeError as outer:
        wrapped = outer
    error = _failed_run_error(engine, monkeypatch, wrapped)

    assert "s3cret-pw" not in error
    assert error == "database error (OperationalError)"


def test_a_failed_sync_withholds_a_message_that_quotes_a_connection_string(engine, monkeypatch):
    """A non-database error whose message names a connection string keeps its type only."""
    error = _failed_run_error(engine, monkeypatch, RuntimeError(f"cannot reach {_LEAKED_DSN}"))

    assert "s3cret-pw" not in error
    assert error.startswith("RuntimeError")


def test_a_failed_sync_tells_login_from_network_from_database(engine, monkeypatch):
    """The operator reads ``SyncRun.error`` through ``traen doctor`` and ``sync_status``'s
    SYNC_FAILING detail, and must still tell a Garmin login failure from a network failure
    from a database failure: a non-database error keeps its type and its message."""
    import psycopg
    from garminconnect import GarminConnectAuthenticationError, GarminConnectConnectionError

    from traen.analytics.sync_health import check_sync_health

    details = {}
    for kind, exc in (
        ("login", GarminConnectAuthenticationError("Authentication failed: 401")),
        ("network", GarminConnectConnectionError("Connection error: read timed out")),
        ("database", psycopg.errors.ConnectionFailure(f"server closed the connection: {_LEAKED_DSN}")),
    ):
        _failed_run_error(engine, monkeypatch, exc)
        monkeypatch.undo()
        with session_scope(engine) as session:
            finding = next(f for f in check_sync_health(session).findings if f.code == "SYNC_FAILING")
            details[kind] = finding.detail
            session.execute(SyncRun.__table__.delete())

    assert details["login"].endswith("GarminConnectAuthenticationError: Authentication failed: 401")
    assert details["network"].endswith("GarminConnectConnectionError: Connection error: read timed out")
    assert details["database"].endswith("database error (ConnectionFailure, SQLSTATE 08006)")
    assert all("s3cret-pw" not in d for d in details.values())


def test_transform_isolation_one_bad_activity(engine):
    """A failing transform rolls back only its own activity (savepoint isolation).

    The bad activity fails AFTER the result row is flushed (corrupt peak_efforts)
    — the savepoint must roll back the half-written row without poisoning the
    session, and the good activity that follows must still persist.
    """
    client = FakeGarmin(activities=[_activity("bad-1"), _activity("good-2")])
    with session_scope(engine) as session:
        svc = SyncService(session)
        original = svc._transformer.transform

        def flaky(raw_data, *args, **kwargs):
            tr = original(raw_data, *args, **kwargs)
            if raw_data.get("activityId") == "bad-1":
                tr.peak_efforts = [{}]  # missing keys → KeyError after the result flush
            return tr

        svc._transformer.transform = flaky
        stats = svc.sync(client, days=2)  # must not raise

    assert stats["transformed"] == 1

    with session_scope(engine) as session:
        results = session.execute(select(ActivityResult)).scalars().all()
        assert len(results) == 1
        raws = {r.provider_activity_id: r for r in session.execute(select(RawActivity)).scalars()}
        assert raws["good-2"].processed is True
        assert raws["bad-1"].processed is False


# ---------------------------------------------------------------------------
# Plan adherence matching (Phase 3 Task 4; the plan store in Postgres)
# ---------------------------------------------------------------------------

# The _activity() fixture's started_at is 2026-06-08 07:00 UTC → Monday, ISO W24.
_W24 = "2026-W24"

# A Monday 5x800m run in W24 (snake_case, loads through the plan schema).
_W24_MON_RUN_YAML = """\
iso_week: "2026-W24"
sessions:
  - id: s_w24monrun1
    day: mon
    sport: run
    title: 5x800m Threshold
    purpose: threshold development
    prescription:
      description: 5x800m at threshold pace with jog recoveries.
      general_info:
        title: 5x800m
        purpose: threshold
        workout_type: threshold
        estimated_duration_minutes: 55.0
        estimated_distance_km: 9.0
        difficulty: 7
      session_structure:
        - type: segment
          name: Warm-up
          intent: warmup
          activity: jog
          prescription:
            mode: time
            time_minutes: 15.0
        - type: repeat
          name: 5x800m
          intent: work
          repeat:
            count: 5
          children:
            - type: segment
              name: 800m hard
              intent: work
              activity: run
              prescription:
                mode: distance
                distance_meters: 800.0
              targets:
                intensity:
                  percent: 100.0
                  of: threshold_pace
            - type: segment
              name: 2min jog
              intent: recovery
              activity: jog
              prescription:
                mode: time
                time_minutes: 2.0
              recovery:
                style: jog
        - type: segment
          name: Cool-down
          intent: cooldown
          activity: jog
          prescription:
            mode: time
            time_minutes: 10.0
"""


def _corrupt_stored_session(session_id: str) -> None:
    """Break one stored session's prescription so the loader raises PlanLoadError."""
    from traen.db.scoped import get_plan_session
    from traen.db.session import get_engine, session_scope

    eng = get_engine()
    try:
        with session_scope(eng) as s:
            get_plan_session(s, session_id).prescription = {"description": "broken"}
    finally:
        eng.dispose()


def _interval_analysis_5x800_perfect() -> dict:
    """5 work bouts at 4.0 m/s / 200s each, 120s recoveries — matches the plan."""
    bouts, recoveries = [], []
    for i in range(1, 6):
        bouts.append(
            {
                "order": i,
                "duration_sec": 200,
                "distance_m": 800.0,
                "avg_speed": 4.0,
                "avg_power": None,
                "avg_hr": 172,
            }
        )
        if i < 5:
            recoveries.append({"order": i, "duration_sec": 120, "recovery_sec": 120})
    return {"sets": [{"set_order": 1, "bouts": bouts, "recoveries": recoveries}]}


def _seed_run_activity(session, *, interval_analysis=None) -> ActivityResult:
    """Seed a Monday-W24 run ActivityResult (started_at 2026-06-08 07:00 UTC)."""
    from datetime import UTC, datetime

    return add_activity(session, datetime(2026, 6, 8, 7, 0, tzinfo=UTC), minutes=55, key="adh-1", processed=False,
                        generated_by="test", distance_km=9.0, interval_analysis=interval_analysis)


def test_sync_without_match_plan_leaves_linkage_unset(engine):
    """Default SyncService (match_plan=False) never sets planned_session_id."""
    client = FakeGarmin(activities=[_activity("np-1")])
    with session_scope(engine) as session:
        SyncService(session).sync(client, days=2)  # coach_db=None

    with session_scope(engine) as session:
        result = session.execute(select(ActivityResult)).scalars().one()
        assert result.planned_session_id is None
        assert result.interval_adherence is None


def test_sync_with_plan_but_no_match_leaves_linkage_unset(engine, seed_coach_db):
    """A plan week with no session on the activity's day → no match."""
    # Saturday-only bike plan; the synced activity is a Monday run → no match.
    sat_bike_yaml = """\
iso_week: "2026-W24"
sessions:
  - id: s_w24satbike
    day: sat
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
    seed_coach_db(weeks={_W24: sat_bike_yaml})
    client = FakeGarmin(activities=[_activity("nm-1")])
    with session_scope(engine) as session:
        SyncService(session, match_plan=True).sync(client, days=2)

    with session_scope(engine) as session:
        result = session.execute(select(ActivityResult)).scalars().one()
        assert result.sport_type == SportType.RUN
        assert result.planned_session_id is None


def test_sync_matches_plan_session_sets_planned_session_id(engine, seed_coach_db):
    """End-to-end sync: a Monday run matches the Monday plan session →
    planned_session_id is set (the session's own id)."""
    seed_coach_db(weeks={_W24: _W24_MON_RUN_YAML})

    client = FakeGarmin(activities=[_activity("mt-1")])
    with session_scope(engine) as session:
        SyncService(session, match_plan=True).sync(client, days=2)

    with session_scope(engine) as session:
        result = session.execute(select(ActivityResult)).scalars().one()
        assert result.planned_session_id == "s_w24monrun1"
        # Summary-only run (FIT failed) → no interval_analysis → comparator
        # records applicable=False, but the linkage and audit row exist.
        assert result.interval_adherence is not None
        assert result.interval_adherence["applicable"] is False


def test_match_and_score_threads_real_adherence_number(engine, seed_coach_db):
    """Strongest assertion: stored plan → matched session → comparator →
    a real adherence score on the activity.

    Seed a run with a perfect 5x800m interval_analysis + a run threshold_speed,
    then run the matcher directly: interval_adherence is populated, applicable,
    and scores AS_PRESCRIBED with 5 on-target bouts.
    """
    seed_coach_db(weeks={_W24: _W24_MON_RUN_YAML})

    with session_scope(engine) as session:
        act = _seed_run_activity(session, interval_analysis=_interval_analysis_5x800_perfect())
        svc = SyncService(session, match_plan=True)
        # threshold_speed = 4.0 m/s lets the comparator resolve numeric targets.
        svc._match_and_score_adherence(act, athlete_metrics={"threshold_speed": 4.0}, zone_sets=[])

        assert act.planned_session_id == "s_w24monrun1"

        payload = act.interval_adherence
        assert payload is not None
        assert payload["applicable"] is True
        assert payload["sport"] == "run"
        assert payload["used_thresholds"] is True
        assert payload["target_metric"] == "speed"
        assert payload["adherence_score"] >= 90
        assert payload["verdict"] == "as_prescribed"
        assert len(payload["bout_comparisons"]) == 5
        assert all(c["outcome"] == "on_target" for c in payload["bout_comparisons"])


# A declared graded LT1 bike ramp on the same Monday: eight four-minute stages
# at ascending % of FTP. Issue #263 — the intensity classifier calls the bottom
# rungs `unclassified`, so the detected work bouts are the wrong evidence and
# the LAPS are the right one.
_W24_MON_GRADED_BIKE_YAML = (
    """\
iso_week: "2026-W24"
sessions:
  - id: s_w24mongrd1
    day: mon
    sport: bike
    title: LT1 Talk-Test Ramp
    purpose: aerobic threshold determination
    prescription:
      description: Graded ramp, four-minute stages, talk test at each stage end.
      general_info:
        title: LT1 ramp
        purpose: aerobic threshold determination
        workout_type: test
        test_protocol_id: lt1_power_talk
        estimated_duration_minutes: 52.0
        difficulty: 6
      session_structure:
        - type: segment
          name: Warm-up
          intent: warmup
          activity: ride
          prescription:
            mode: time
            time_minutes: 10.0
"""
    + "".join(
        f"""        - type: segment
          name: Stage {i + 1}
          intent: work
          activity: ride
          prescription:
            mode: time
            time_minutes: 4.0
          targets:
            intensity:
              percent: {float(pct)}
              of: ftp
"""
        for i, pct in enumerate((45, 52, 59, 66, 73, 80, 87, 93))
    )
    + """\
        - type: segment
          name: Cool-down
          intent: cooldown
          activity: ride
          prescription:
            mode: time
            time_minutes: 10.0
"""
)


def test_the_write_path_scores_a_graded_test_on_its_laps(engine, seed_coach_db):
    """Issue #263 on the SYNC side — which is what `traen db retransform`
    replays, and therefore what heals the historical rows.

    Eight stages ridden exactly as prescribed. `interval_analysis` holds only
    the three rungs that cleared the generic work-intensity threshold; the
    laps hold all eight, and the stored adherence must come from the laps.
    """
    from datetime import UTC, datetime

    from traen.db.models import ActivitySplit

    seed_coach_db(weeks={_W24: _W24_MON_GRADED_BIKE_YAML})
    ftp = 300.0
    watts = [int(round(ftp * pct / 100.0)) for pct in (45, 52, 59, 66, 73, 80, 87, 93)]

    with session_scope(engine) as session:
        raw = RawActivity(
            provider="garmin", provider_activity_id="grad-1", raw_data={}, generated_by="test"
        )
        session.add(raw)
        session.flush()
        act = ActivityResult(
            raw_activity_id=raw.id,
            sport_type=SportType.BIKE,
            started_at=datetime(2026, 6, 8, 7, 0, tzinfo=UTC),
            duration_minutes=52,
            distance_km=35.0,
            generated_by="test",
            interval_analysis={
                "sets": [
                    {
                        "set_order": 1,
                        "bouts": [
                            {"duration_sec": 240, "avg_power": w} for w in watts if w >= ftp * 0.76
                        ],
                        "recoveries": [],
                    }
                ]
            },
        )
        session.add(act)
        session.flush()
        laps = [(600, 120)] + [(240, w) for w in watts] + [(600, 120)]
        for order, (seconds, power) in enumerate(laps, start=1):
            session.add(
                ActivitySplit(
                    activity_result_id=act.id,
                    split_order=order,
                    duration_seconds=seconds,
                    avg_power=power,
                    lap_trigger="manual",
                )
            )
        session.flush()

        SyncService(session, match_plan=True)._match_and_score_adherence(
            act, athlete_metrics={"ftp": ftp}, zone_sets=[]
        )

        payload = act.interval_adherence
        assert payload is not None
        assert payload["applicable"] is True
        assert payload["verdict"] == "as_prescribed"
        assert payload["adherence_score"] == 100.0
        assert [c["outcome"] for c in payload["bout_comparisons"]] == ["on_target"] * 8
        assert payload["sets"][0]["missed_count"] == 0


def test_match_and_score_tolerates_malformed_stored_week(engine, seed_coach_db):
    """A present-but-invalid stored week is swallowed (logged) — the activity
    still persists with linkage unset, no exception bubbles."""
    seed_coach_db(weeks={_W24: _W24_MON_RUN_YAML})
    _corrupt_stored_session("s_w24monrun1")

    with session_scope(engine) as session:
        act = _seed_run_activity(session, interval_analysis=_interval_analysis_5x800_perfect())
        svc = SyncService(session, match_plan=True)
        # Must not raise despite the malformed stored week.
        svc._match_and_score_adherence(act, athlete_metrics={"threshold_speed": 4.0}, zone_sets=[])
        assert act.planned_session_id is None
        assert act.interval_adherence is None


# ---------------------------------------------------------------------------
# Full-sync regression: adherence errors must never drop a transformed activity
# ---------------------------------------------------------------------------


def test_full_sync_malformed_stored_week_activity_still_persisted(engine, seed_coach_db):
    """Full sync path: malformed stored week → activity is transformed and
    persisted (ActivityResult exists, raw.processed True) with planned_session_id
    None, and sync does NOT raise.

    This exercises the end-to-end wiring, not just the direct helper. The
    corrupt stored row raises PlanLoadError during matching, which must be
    caught inside the savepoint so the activity row is committed.
    """
    seed_coach_db(weeks={_W24: _W24_MON_RUN_YAML})
    # Break the stored prescription → validation error during plan load.
    _corrupt_stored_session("s_w24monrun1")

    client = FakeGarmin(activities=[_activity("mf-full-1")])
    # Must not raise.
    with session_scope(engine) as session:
        stats = SyncService(session, match_plan=True).sync(client, days=2)

    assert stats["transformed"] == 1

    with session_scope(engine) as session:
        result = session.execute(select(ActivityResult)).scalars().one()
        assert result.planned_session_id is None
        raw = session.execute(select(RawActivity)).scalars().one()
        assert raw.processed is True


def test_full_sync_classify_raises_activity_still_persisted(engine, seed_coach_db, monkeypatch):
    """Full sync path: classify raises an unexpected error → activity is still
    transformed and persisted with planned_session_id None, sync does not raise.

    Monkeypatches the classifier to simulate an unexpected runtime error
    from the adherence classifier after a plan match succeeds.
    """
    seed_coach_db(weeks={_W24: _W24_MON_RUN_YAML})

    def _boom(*args, **kwargs):
        raise RuntimeError("classifier exploded unexpectedly")

    monkeypatch.setattr("traen.sync.plan_match.classify", _boom)

    client = FakeGarmin(activities=[_activity("cls-err-1")])
    with session_scope(engine) as session:
        stats = SyncService(session, match_plan=True).sync(client, days=2)

    assert stats["transformed"] == 1

    with session_scope(engine) as session:
        result = session.execute(select(ActivityResult)).scalars().one()
        assert result.planned_session_id is None
        assert result.interval_adherence is None
        raw = session.execute(select(RawActivity)).scalars().one()
        assert raw.processed is True


def test_full_sync_a_database_error_in_matching_still_persists_the_activity(engine, seed_coach_db, monkeypatch):
    """A DATABASE error inside matching is swallowed like any other: the matching runs in a
    savepoint of its own, so the failed statement rolls back only the matching, and the
    transform's next statement does not find the transaction aborted. Without it the activity
    was lost from the run (``transformed == 0``, the raw left unprocessed) while the log said it
    was persisted. Here the commitment read, one of matching's own reads, hits a division by zero."""
    from sqlalchemy import text

    seed_coach_db(weeks={_W24: _W24_MON_RUN_YAML})

    def _db_error(db):
        db.execute(text("SELECT 1/0"))

    monkeypatch.setattr("traen.plan.commitment_read.list_commitments", _db_error)

    client = FakeGarmin(activities=[_activity("db-err-1")])
    with session_scope(engine) as session:
        stats = SyncService(session, match_plan=True).sync(client, days=2)

    assert stats["transformed"] == 1
    with session_scope(engine) as session:
        result = session.execute(select(ActivityResult)).scalars().one()
        assert result.planned_session_id is None
        assert result.interval_adherence is None
        assert session.execute(select(RawActivity)).scalars().one().processed is True


def test_full_sync_a_pending_write_the_database_refuses_fails_the_raw_not_the_report_pick_up(engine, monkeypatch):
    """What the transform has pending when the report pick-up opens its savepoint is flushed
    outside the pick-up's try, so a write the database refuses fails the raw. ``begin_nested``
    flushed it inside the try, which rolled back the raw's own savepoint and swallowed the error:
    the raw was stored processed with none of its rows. No write a real transform leaves pending
    there can be refused (supersession's mark is a JSON list), so one is planted: a link longer
    than its column."""
    from traen.sync import service

    real = service.supersede_overlapping_manual

    def leaves_a_refused_write(db, activity, *args, **kwargs):
        real(db, activity, *args, **kwargs)
        activity.planned_session_id = "s_" + "x" * 200

    monkeypatch.setattr(service, "supersede_overlapping_manual", leaves_a_refused_write)
    with session_scope(engine) as session:
        stats = SyncService(session).sync(FakeGarmin(activities=[_activity("refused-1")]), days=2)

    assert (stats["transformed"], stats["transform_failed"]) == (0, 1)
    with session_scope(engine) as session:
        assert session.execute(select(ActivityResult)).first() is None
        assert session.execute(select(RawActivity)).scalars().one().processed is False


# --- Rich-sync (2026-07): detail/weather fetch + rich persistence + streams ---


def test_sync_stores_detail_weather_and_stream(tmp_path):
    """End-to-end: fake Garmin client -> raw rows carry detail/weather; the
    transform persists rich columns; feel/RPE/weather land on the result."""
    from traen.db.models import ActivityResult, RawActivity
    from traen.db.session import get_engine, session_scope
    from traen.sync.service import SyncService

    summary = {
        "activityId": 999, "activityType": {"typeKey": "running"},
        "startTimeGMT": "2026-05-13 07:14:09", "duration": 600.0,
        "distance": 1650.0, "averageHR": 148, "maxHR": 163,
        "aerobicTrainingEffect": 2.6, "calories": 120.0,
        "locationName": "Riverside", "steps": 1700,
    }

    class FakeGarmin:
        def get_activities_by_date(self, start, end):
            return [summary]

        def download_activity(self, activity_id, dl_fmt=None):
            return b""  # no FIT -> summary-only path

        def get_activity(self, activity_id):
            return {"summaryDTO": {"directWorkoutFeel": 75, "directWorkoutRpe": 30}}

        def get_activity_weather(self, activity_id):
            return {"temp": 64, "relativeHumidity": 58,
                    "weatherTypeDTO": {"desc": "Partly Cloudy"}}

        # wellness endpoints -- empty payloads are fine (extractors handle them)
        def get_user_summary(self, d):
            return {}

        def get_sleep_data(self, d):
            return {}

        def get_hrv_data(self, d):
            return {}

        def get_body_composition(self, d, e):
            return {}

        def get_endurance_score(self, d):
            return {}

    engine = get_engine()
    with session_scope(engine) as s:
        SyncService(s).sync(garmin_client=FakeGarmin(), days=1)

    with session_scope(engine) as s:
        raw = s.query(RawActivity).one()
        assert raw.detail_data["summaryDTO"]["directWorkoutRpe"] == 30
        assert raw.weather_data["temp"] == 64
        ar = s.query(ActivityResult).one()
        assert ar.aerobic_te == 2.6
        assert ar.feel == 75 and ar.workout_rpe == 30
        assert ar.weather["temp_c"] == 17.8
        assert ar.location_name == "Riverside" and ar.steps == 1700


def test_retransform_replaces_stream_row(tmp_path):
    """A processed activity WITH FIT records gets exactly one stream row,
    and re-transform replaces it (unique activity_result_id holds)."""
    import unittest.mock as mock

    from tests.traen.transformers.fit_factory import make_run_fit_data
    from traen.db.models import ActivityStream, RawActivity
    from traen.db.session import get_engine, session_scope
    from traen.sync.service import SyncService

    engine = get_engine()

    fit_data = make_run_fit_data(duration_s=120, distance_m=400.0, num_laps=2)

    with session_scope(engine) as s:
        s.add(RawActivity(
            provider="garmin", provider_activity_id="7",
            raw_data={"activityId": 7, "activityType": {"typeKey": "running"},
                      "startTimeGMT": "2026-07-01 06:00:00", "duration": 120.0,
                      "distance": 400.0, "averageHR": 145},
            generated_by="t", processed=False, fit_data=b"placeholder",
        ))

    def run_transform():
        with session_scope(engine) as s:
            svc = SyncService(s)
            # bypass binary parsing -- hand the service parsed FitData directly
            with mock.patch("traen.sync.transform.parse_fit", return_value=fit_data):
                stats = svc.retransform()
            assert stats["transform_failed"] == 0

    run_transform()
    with session_scope(engine) as s:
        assert s.query(ActivityStream).count() == 1
        s.query(RawActivity).one().processed = False
    run_transform()
    with session_scope(engine) as s:
        assert s.query(ActivityStream).count() == 1  # replaced, not duplicated


def test_failed_fit_download_is_retried_then_given_up_on(engine):
    """A FIT that never arrives is retried a bounded number of times.

    The window is no longer held back for it — the wide listing window keeps the
    activity in view on its own, which is exactly why a ceiling is now REQUIRED:
    without one, an activity Garmin simply has no FIT for would be re-requested
    on every run forever."""
    from traen.sync.fetch import MAX_FIT_ATTEMPTS

    today = athlete_today()
    activity = _activity("fitfail-1")
    activity["startTimeGMT"] = f"{(today - timedelta(days=2)).isoformat()} 07:00:00"

    for expected in range(1, MAX_FIT_ATTEMPTS + 1):
        client = FakeGarmin(activities=[activity], fit_bytes=None)  # download raises
        with session_scope(engine) as session:
            SyncService(session).sync(client, days=4)
        assert client.download_calls == ["fitfail-1"]  # still trying
        with session_scope(engine) as session:
            raw = session.execute(select(RawActivity)).scalars().one()
            assert raw.fit_attempts == expected

    # Ceiling reached: no further download is attempted, and the window still moves.
    client = FakeGarmin(activities=[activity], fit_bytes=None)
    with session_scope(engine) as session:
        stats = SyncService(session).sync(client, days=4)
    assert client.download_calls == []
    assert stats["fit_failures"] == 0
    with session_scope(engine) as session:
        run = (
            session.execute(select(SyncRun).order_by(SyncRun.completed_at.desc(), SyncRun.id.desc()).limit(1))
            .scalars()
            .one()
        )
        assert run.window_end == today


class _Answering(FakeGarmin):
    """A client whose download answers ``answer``: bytes as given, or an exception raised."""

    def __init__(self, activities, answer):
        super().__init__(activities=activities)
        self._answer = answer

    def download_activity(self, activity_id, dl_fmt=None):
        self.download_calls.append(activity_id)
        if isinstance(self._answer, BaseException):
            raise self._answer
        return self._answer


_NOT_FOUND = httpx.HTTPStatusError(
    "404", request=httpx.Request("GET", "https://example.invalid"), response=httpx.Response(404)
)


@pytest.mark.parametrize(
    ("typed_in", "answer", "failures"),
    [
        pytest.param(True, b"", 0, id="typed-in-no-file"),
        pytest.param(True, _NOT_FOUND, 0, id="typed-in-404"),
        pytest.param(True, RuntimeError("timeout"), 1, id="typed-in-download-raised"),
        pytest.param(False, b"", 1, id="recorded-no-file"),
    ],
)
def test_a_typed_in_entry_without_a_file_is_no_failure_and_is_not_asked_again(engine, typed_in, answer, failures):
    """A session typed into Garmin Connect (the listing's ``manualActivity``) may have no file, and
    Garmin answers its download with none. Every such answer counted as a FIT failure, retried
    ``MAX_FIT_ATTEMPTS`` times, so a typed-in strength session made five syncs ``degraded`` and the
    header said a file was missing (a code review). A download that raised, or a recorded activity
    without its file, is still a failure, retried by the next sync."""
    activity = {**_activity("typed-1"), "manualActivity": typed_in}
    activity["startTimeGMT"] = f"{(athlete_today() - timedelta(days=2)).isoformat()} 07:00:00"

    client = _Answering([activity], answer)
    with session_scope(engine) as session:
        stats = SyncService(session).sync(client, days=4)
    assert client.download_calls == ["typed-1"]
    assert stats["fit_failures"] == failures
    with session_scope(engine) as session:
        assert session.execute(select(SyncRun.status)).scalar_one() == ("degraded" if failures else "ok")
        raw = session.execute(select(RawActivity)).scalars().one()
        assert raw.processed  # summarised from the listing, as a row without a file always was

    client = _Answering([activity], answer)
    with session_scope(engine) as session:
        assert SyncService(session).sync(client, days=4)["fit_failures"] == failures
    assert client.download_calls == (["typed-1"] if failures else [])


def test_degraded_run_still_advances_the_window(engine):
    """A per-activity failure marks the run degraded but must NOT pin the window.

    Freezing it would hold the expensive wellness range open indefinitely for a
    problem the listing lookback and fit_attempts already retry on their own."""
    today = athlete_today()
    activity = _activity("degraded-1")
    activity["startTimeGMT"] = f"{(today - timedelta(days=2)).isoformat()} 07:00:00"
    client = FakeGarmin(activities=[activity], fit_bytes=None)
    with session_scope(engine) as session:
        SyncService(session).sync(client, days=4)

    with session_scope(engine) as session:
        run = session.execute(select(SyncRun)).scalars().one()
        assert run.status == "degraded"
        assert run.fit_failures == 1
        assert run.window_end == today
        assert run.listed_activities == 1


def test_fit_parse_failure_clears_bytes_for_redownload(engine, monkeypatch):
    activity = _activity("bad-fit")
    activity_day = athlete_today() - timedelta(days=2)
    activity["startTimeGMT"] = f"{activity_day.isoformat()} 07:00:00"
    with session_scope(engine) as session:
        session.add(
            RawActivity(
                provider="garmin",
                provider_activity_id="bad-fit",
                raw_data=activity,
                fit_data=b"corrupt-but-retryable",
                generated_by="sync",
                processed=False,
            )
        )

    monkeypatch.setattr("traen.sync.transform.parse_fit", lambda _b: (_ for _ in ()).throw(ValueError("bad")))
    with session_scope(engine) as session:
        stats = SyncService(session).sync(FakeGarmin(activities=[activity]), days=4)

    assert stats["transform_failed"] == 1
    with session_scope(engine) as session:
        raw = session.execute(select(RawActivity)).scalars().one()
        run = session.execute(select(SyncRun)).scalars().one()
        assert raw.fit_data is None
        assert raw.processed is False
        # The corrupt parse counts as a FIT attempt, so download → parse-fail →
        # clear cannot loop forever now that the listing window keeps it in view.
        assert raw.fit_attempts == 1
        # The window advances: the wide listing window re-lists it regardless.
        assert run.status == "degraded"
        assert run.window_end == athlete_today()

    monkeypatch.setattr("traen.sync.transform.parse_fit", lambda _b: make_run_fit_data())
    retry = FakeGarmin(activities=[activity], fit_bytes=b"fresh-fit")
    with session_scope(engine) as session:
        stats = SyncService(session).sync(retry, days=4)
    assert retry.download_calls == ["bad-fit"]
    assert stats["transformed"] == 1
    with session_scope(engine) as session:
        raw = session.execute(select(RawActivity)).scalars().one()
        assert raw.fit_data == b"fresh-fit"
        assert raw.processed is True


# ---------------------------------------------------------------------------
# Gap 22: sync-side match-pool filtering (spec §13 row 8)
# ---------------------------------------------------------------------------

# Saturday-only bike week: the shape of prod 2026-W33, whose only bike session
# is Saturday's KEY FTP test while mon-fri are commute days. ±1-day matching
# would hand Friday's commute leg the test at write time.
_W24_SAT_BIKE_ONLY_YAML = """\
iso_week: "2026-W24"
sessions:
  - id: s_w24ftptest
    day: sat
    sport: bike
    title: FTP test 20 min
    purpose: re-anchor bike power
    prescription:
      description: 20-min FTP test.
      general_info:
        title: FTP test
        purpose: re-anchor
        workout_type: test
        test_protocol_id: ftp_20min
        estimated_duration_minutes: 60.0
        difficulty: 9
      session_structure:
        - type: segment
          name: Test effort
          intent: work
          activity: ride
          prescription:
            mode: time
            time_minutes: 20.0
          targets:
            intensity:
              percent: 100.0
              of: ftp
"""

# Monday bike week: the same-day collision (prod W34's Wednesday sweet-spot on
# a commute weekday) — a morning leg would claim it at confidence 1.0.
_W24_MON_BIKE_YAML = """\
iso_week: "2026-W24"
sessions:
  - id: s_w24monbike
    day: mon
    sport: bike
    title: Sweet-spot 60
    purpose: threshold development
    prescription:
      description: Sweet-spot trainer set.
      general_info:
        title: Sweet-spot
        purpose: threshold
        workout_type: sweet_spot
        estimated_duration_minutes: 60.0
        difficulty: 7
      session_structure:
        - type: segment
          name: Sweet-spot
          intent: work
          activity: ride
          prescription:
            mode: time
            time_minutes: 50.0
          targets:
            intensity:
              percent: 90.0
              of: ftp
"""


def _declare_commute(session):
    """Declare the mon-fri two-leg bike commute (the prod c_4ad1f60ac3 shape)."""
    from traen.coach.commitments import put_commitment
    from traen.plan.commitments import StandingCommitment

    put_commitment(session, StandingCommitment.model_validate({
        "label": "Bike commute",
        "sport": "bike",
        "active_from": date(2026, 1, 1),
        "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 2},
        "expected": {"duration_minutes": 31.0, "distance_km": 13.3, "estimated_load": 19.0},
        "load_basis": "device",
        "consumes_availability": False,
        "match_rule": {
            "duration_minutes_min": 20, "duration_minutes_max": 45,
            "distance_km_min": 10.0, "distance_km_max": 17.0,
        },
    }))


def _seed_bike_activity(session, *, started_at, duration_minutes, distance_km, pid, lap_seconds=None):
    act = add_activity(session, started_at, sport=SportType.BIKE, minutes=duration_minutes, key=pid, processed=False,
                       generated_by="test", distance_km=distance_km)
    for order, seconds in enumerate(lap_seconds or []):
        session.add(
            ActivitySplit(
                activity_result_id=act.id, split_order=order, duration_seconds=seconds
            )
        )
    session.flush()
    return act


def test_commute_shaped_activity_never_steals_an_adjacent_days_session(engine, seed_coach_db):
    """The census case (2026-08-12): the week's only bike session is Saturday's
    KEY FTP test and Friday is a commute day. Date+sport matching alone links
    Friday's leg to the test at write time (±1 day, DATE_SHIFTED) and the read
    side then scores a Z1 commute as the KEY session while the real test reads
    unplanned. The commitment filter keeps the leg out of the pool entirely."""
    from datetime import UTC, datetime

    seed_coach_db(weeks={_W24: _W24_SAT_BIKE_ONLY_YAML})
    with session_scope(engine) as session:
        _declare_commute(session)
        leg = _seed_bike_activity(
            session,
            started_at=datetime(2026, 6, 12, 5, 30, tzinfo=UTC),  # Friday, W24
            duration_minutes=31, distance_km=13.2, pid="commute-fri-am",
        )
        SyncService(session, match_plan=True)._match_and_score_adherence(
            leg, athlete_metrics={}, zone_sets=[]
        )
        assert leg.planned_session_id is None
        assert leg.interval_adherence is None


def test_commute_shaped_activity_never_claims_a_same_day_session(engine, seed_coach_db):
    """Same-day collision (prod W34's Wednesday sweet-spot on a commute
    weekday): the morning leg would claim the session at confidence 1.0 hours
    before the real ride happens. Filtered for the same reason."""
    from datetime import UTC, datetime

    seed_coach_db(weeks={_W24: _W24_MON_BIKE_YAML})
    with session_scope(engine) as session:
        _declare_commute(session)
        leg = _seed_bike_activity(
            session,
            started_at=datetime(2026, 6, 8, 5, 30, tzinfo=UTC),  # Monday, W24
            duration_minutes=31, distance_km=13.2, pid="commute-mon-am",
        )
        SyncService(session, match_plan=True)._match_and_score_adherence(
            leg, athlete_metrics={}, zone_sets=[]
        )
        assert leg.planned_session_id is None


def test_a_real_ride_still_matches_with_the_commitment_declared(engine, seed_coach_db):
    """The filter is a shape test, not a sport ban: the actual Monday ride
    (outside the commute's duration/distance rule) still links normally."""
    from datetime import UTC, datetime

    seed_coach_db(weeks={_W24: _W24_MON_BIKE_YAML})
    with session_scope(engine) as session:
        _declare_commute(session)
        ride = _seed_bike_activity(
            session,
            started_at=datetime(2026, 6, 8, 16, 30, tzinfo=UTC),  # Monday evening
            duration_minutes=58, distance_km=1.0, pid="trainer-mon-pm",
        )
        SyncService(session, match_plan=True)._match_and_score_adherence(
            ride, athlete_metrics={}, zone_sets=[]
        )
        assert ride.planned_session_id == "s_w24monbike"


def test_preset_link_wins_over_commitment_shape(engine, seed_coach_db):
    """An athlete naming the session (the dashboard completed-click, a manual
    log) is a statement, not a shape — a commute-shaped activity with a preset
    link still links to the named session."""
    from datetime import UTC, datetime

    seed_coach_db(weeks={_W24: _W24_MON_BIKE_YAML})
    with session_scope(engine) as session:
        _declare_commute(session)
        act = _seed_bike_activity(
            session,
            started_at=datetime(2026, 6, 8, 5, 30, tzinfo=UTC),
            duration_minutes=31, distance_km=13.2, pid="named-by-athlete",
        )
        SyncService(session, match_plan=True)._match_and_score_adherence(
            act, athlete_metrics={}, zone_sets=[], preset_link="s_w24monbike"
        )
        assert act.planned_session_id == "s_w24monbike"


# ---------------------------------------------------------------------------
# Write-time match gates (the 2026-08-19 FTP-test mispairing) — the cases the
# commitment filter cannot cover because nothing was declared.
# ---------------------------------------------------------------------------


def test_a_short_ride_never_claims_an_adjacent_days_session(engine, seed_coach_db):
    """The incident with NO commitment declared: a 28-min Tuesday ride must
    not claim Monday's 60-min session — a DATE_SHIFTED claim is an inference
    and needs a plausible duration."""
    from datetime import UTC, datetime

    seed_coach_db(weeks={_W24: _W24_MON_BIKE_YAML})
    with session_scope(engine) as session:
        ride = _seed_bike_activity(
            session,
            started_at=datetime(2026, 6, 9, 5, 52, tzinfo=UTC),  # Tuesday, W24
            duration_minutes=28, distance_km=13.2, pid="short-tue-am",
        )
        SyncService(session, match_plan=True)._match_and_score_adherence(
            ride, athlete_metrics={}, zone_sets=[]
        )
        assert ride.planned_session_id is None
        assert ride.interval_adherence is None


def test_a_plausible_ride_still_claims_an_adjacent_days_session(engine, seed_coach_db):
    """The duration gate is a plausibility band, not a day ban: a moved
    session executed near its planned length still links DATE_SHIFTED."""
    from datetime import UTC, datetime

    seed_coach_db(weeks={_W24: _W24_MON_BIKE_YAML})
    with session_scope(engine) as session:
        ride = _seed_bike_activity(
            session,
            started_at=datetime(2026, 6, 9, 16, 30, tzinfo=UTC),  # Tuesday, W24
            duration_minutes=55, distance_km=30.0, pid="moved-tue-pm",
        )
        SyncService(session, match_plan=True)._match_and_score_adherence(
            ride, athlete_metrics={}, zone_sets=[]
        )
        assert ride.planned_session_id == "s_w24monbike"


def test_a_ride_never_claims_a_future_days_test(engine, seed_coach_db):
    """A test is anchored to its protocol day: Friday's ride must not claim
    Saturday's FTP test even at a plausible duration, or the test reads as
    executed before it was ridden (seen 2026-08-19)."""
    from datetime import UTC, datetime

    seed_coach_db(weeks={_W24: _W24_SAT_BIKE_ONLY_YAML})
    with session_scope(engine) as session:
        ride = _seed_bike_activity(
            session,
            started_at=datetime(2026, 6, 12, 16, 30, tzinfo=UTC),  # Friday, W24
            duration_minutes=58, distance_km=30.0, pid="fri-pm-ride",
            lap_seconds=[600, 1200, 600],
        )
        SyncService(session, match_plan=True)._match_and_score_adherence(
            ride, athlete_metrics={}, zone_sets=[]
        )
        assert ride.planned_session_id is None


def test_a_day_late_test_with_the_protocol_lap_still_links(engine, seed_coach_db):
    """A test ridden the day after its planned day links when the ride carries
    a lap near the protocol's anchor effort (ftp_20min → ~1200 s)."""
    from datetime import UTC, datetime

    seed_coach_db(weeks={_W24: _W24_SAT_BIKE_ONLY_YAML})
    with session_scope(engine) as session:
        ride = _seed_bike_activity(
            session,
            started_at=datetime(2026, 6, 14, 9, 0, tzinfo=UTC),  # Sunday, W24
            duration_minutes=45, distance_km=28.0, pid="sun-test-redo",
            lap_seconds=[600, 1195, 300],
        )
        SyncService(session, match_plan=True)._match_and_score_adherence(
            ride, athlete_metrics={}, zone_sets=[]
        )
        assert ride.planned_session_id == "s_w24ftptest"


def test_a_day_late_ride_without_the_protocol_lap_does_not_claim_the_test(engine, seed_coach_db):
    """A plausible-duration Sunday ride with no ~20-min lap is not the test —
    a shifted claim on a test needs the protocol's anchor effort when lap data
    exists to judge by."""
    from datetime import UTC, datetime

    seed_coach_db(weeks={_W24: _W24_SAT_BIKE_ONLY_YAML})
    with session_scope(engine) as session:
        ride = _seed_bike_activity(
            session,
            started_at=datetime(2026, 6, 14, 9, 0, tzinfo=UTC),  # Sunday, W24
            duration_minutes=55, distance_km=32.0, pid="sun-endurance",
            lap_seconds=[600, 600, 600, 600, 600],
        )
        SyncService(session, match_plan=True)._match_and_score_adherence(
            ride, athlete_metrics={}, zone_sets=[]
        )
        assert ride.planned_session_id is None


def test_a_swims_lengths_never_reach_the_plan_matcher_as_laps(engine, seed_coach_db, monkeypatch):
    """A pool swim's length rows (#319) share the splits table with its laps.
    The matcher's DATE_SHIFTED test-claim gate reads `lap_seconds` as "the laps
    of this activity", so the sync hands it the laps alone — a 25 s length or a
    long wall rest is not a lap near anyone's protocol anchor."""
    from datetime import UTC, datetime

    import traen.sync.plan_match as plan_match_module
    from traen.transformers.matching import match_session as real_match_session

    seen: list[list[int] | None] = []

    def spy(*args, **kwargs):
        seen.append(kwargs.get("lap_seconds"))
        return real_match_session(*args, **kwargs)

    monkeypatch.setattr(plan_match_module, "match_session", spy)
    seed_coach_db(weeks={_W24: _W24_SAT_BIKE_ONLY_YAML})
    with session_scope(engine) as session:
        raw = RawActivity(provider="garmin", provider_activity_id="sat-pool-swim", raw_data={}, generated_by="test")
        session.add(raw)
        session.flush()
        swim = ActivityResult(
            raw_activity_id=raw.id, sport_type=SportType.SWIM,
            started_at=datetime(2026, 6, 13, 7, 0, tzinfo=UTC),  # Saturday, W24
            duration_minutes=40, distance_km=2.0, generated_by="test",
        )
        session.add(swim)
        session.flush()
        rows = [
            (0, 1200, "work", None), (1, 1195, "work", None),
            (2, 30, "length", 20), (3, 31, "length", 21), (4, 1200, "length_idle", None),
        ]
        for order, seconds, kind, strokes in rows:
            session.add(ActivitySplit(
                activity_result_id=swim.id, split_order=order, duration_seconds=seconds,
                split_type=kind, stroke_count=strokes,
            ))
        session.flush()

        SyncService(session, match_plan=True)._match_and_score_adherence(swim, athlete_metrics={}, zone_sets=[])

    assert seen == [[1200, 1195]]
