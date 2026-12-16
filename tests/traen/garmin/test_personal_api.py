"""Garmin's Personal API client (WORKLOG D219, the one route since D272): the token exchange, and each
method answering in the unofficial client's shape, so rows stored before and since read alike. No network: every
answer is an ``httpx.MockTransport`` shaped like Garmin's OpenAPI description."""

from __future__ import annotations

import io
import json
import zipfile

import httpx
import pytest

from traen.db.models import WellnessMetric, WellnessStatus
from traen.garmin import personal_api
from traen.garmin.personal_api import KeyRefused, PersonalApiClient, PersonalApiError, exchange_token
from traen.sync.fetch import _answered_not_found, _fetch_extra, download_fit
from traen.sync.wellness import GarminWellnessFetcher, extract_observations

_JWT = "aaa.bbb.ccc"


def _transport(routes: dict, seen: list | None = None):
    """A mock Garmin: ``routes`` maps a path to a response (or a callable of the request)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.url.path == personal_api.TOKEN_PATH:
            assert request.headers["Authorization"] == "ApiKey the-key"
            return httpx.Response(200, text=_JWT)
        answer = routes.get(request.url.path)
        if answer is None:
            return httpx.Response(404, json={"message": "not found"})
        if callable(answer):
            return answer(request)
        return answer

    return httpx.MockTransport(handler)


def _client(routes: dict, seen: list | None = None) -> PersonalApiClient:
    http = httpx.Client(base_url=personal_api.BASE_URL, transport=_transport(routes, seen))
    return PersonalApiClient("the-key", http=http)


def test_the_key_is_exchanged_once_and_the_token_rides_every_call():
    seen: list = []
    with _client({"/activity-service/activity/7": httpx.Response(200, json={"activityId": 7})}, seen) as c:
        assert c.get_activity(7) == {"activityId": 7}
    assert [r.url.path for r in seen] == [personal_api.TOKEN_PATH, "/activity-service/activity/7"]
    assert seen[1].headers["Authorization"] == f"Bearer {_JWT}"


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (httpx.Response(401, text="no"), KeyRefused),
        (httpx.Response(500, text="boom"), PersonalApiError),
        (httpx.Response(200, text="<html>not a token</html>"), PersonalApiError),
    ],
)
def test_a_failed_exchange_raises_without_quoting_the_answer(answer, error):
    http = httpx.Client(base_url=personal_api.BASE_URL, transport=httpx.MockTransport(lambda r: answer))
    with pytest.raises(error) as caught:
        exchange_token("the-key", http=http)
    assert "the-key" not in str(caught.value) and "boom" not in str(caught.value)


def test_with_the_freshener_set_the_exchange_goes_through_it_and_data_calls_stay_direct(monkeypatch):
    """Since 2026-12-16 Garmin's token endpoint answers Scaleway an empty 500 (WORKLOG D290): the
    server's own exchange cannot be the one production makes."""
    monkeypatch.setenv("FRESHENER_KEY", "relay-secret")
    seen: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if str(request.url) == personal_api.FRESHENER_URL:
            assert request.headers["Authorization"] == "Bearer relay-secret"
            assert request.headers["X-Garmin-Key"] == "the-key"
            return httpx.Response(200, text=_JWT)
        assert request.url.host == "personal.connectapi.garmin.com"
        return httpx.Response(200, json={"activityId": 7})

    http = httpx.Client(base_url=personal_api.BASE_URL, transport=httpx.MockTransport(handler))
    with PersonalApiClient("the-key", http=http) as c:
        assert c.get_activity(7) == {"activityId": 7}
    assert [str(r.url) for r in seen][0] == personal_api.FRESHENER_URL
    assert seen[1].headers["Authorization"] == f"Bearer {_JWT}"


def test_a_freshener_refusing_its_caller_is_not_a_refused_key(monkeypatch):
    monkeypatch.setenv("FRESHENER_KEY", "stale-secret")
    http = httpx.Client(base_url=personal_api.BASE_URL, transport=httpx.MockTransport(lambda r: httpx.Response(403)))
    with pytest.raises(PersonalApiError) as caught:
        exchange_token("the-key", http=http)
    assert type(caught.value) is PersonalApiError and "through the freshener" in str(caught.value)


def test_a_refused_key_is_not_a_generic_failure():
    assert issubclass(KeyRefused, PersonalApiError)


def test_a_failed_exchange_leaves_a_callers_http_client_open():
    http = httpx.Client(base_url=personal_api.BASE_URL, transport=httpx.MockTransport(lambda r: httpx.Response(401)))
    with pytest.raises(KeyRefused):
        PersonalApiClient("the-key", http=http)
    assert not http.is_closed


def test_the_file_download_follows_a_redirect_without_the_token():
    seen: list = []
    store = "https://files.example.net/123.zip"
    routes = {
        "/download-service/files/activity/123": httpx.Response(302, headers={"Location": store}),
        "/123.zip": httpx.Response(200, content=b"ZIP"),
    }
    with _client(routes, seen) as c:
        assert c.download_activity(123) == b"ZIP"
    assert str(seen[-1].url) == store and "Authorization" not in seen[-1].headers


def test_the_listing_reads_every_page_with_the_date_window():
    rows = [{"activityId": n} for n in range(personal_api.LIST_PAGE + 3)]

    def page(request: httpx.Request) -> httpx.Response:
        start = int(request.url.params["start"])
        assert request.url.params["startDate"] == "2026-12-01"
        assert request.url.params["endDate"] == "2026-12-09"
        return httpx.Response(200, json=rows[start : start + personal_api.LIST_PAGE])

    with _client({"/activitylist-service/activities/search/activities": page}) as c:
        assert c.get_activities_by_date("2026-12-01", "2026-12-09") == rows


def test_a_404_reads_as_garmin_answering_nothing_there():
    with _client({}) as c:
        with pytest.raises(httpx.HTTPStatusError) as caught:
            c.get_activity(9)
        assert _answered_not_found(caught.value)
        assert _fetch_extra(c, "get_activity", 9, retry_spent=False) == {}


def test_weather_is_a_definite_empty_answer():
    with _client({}) as c:
        assert _fetch_extra(c, "get_activity_weather", 9, retry_spent=False) == {}


def test_the_original_file_is_the_zip_download_fit_opens():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("123_ACTIVITY.fit", b"FIT-BYTES")
    with _client({"/download-service/files/activity/123": httpx.Response(200, content=buf.getvalue())}) as c:
        assert download_fit(c, "123") == b"FIT-BYTES"


@pytest.mark.parametrize("content", [b"definitely-not-a-zip", b""], ids=["not-a-zip", "empty"])
def test_an_answer_that_is_no_zip_holds_no_file(content):
    with _client({"/download-service/files/activity/5": httpx.Response(200, content=content)}) as c:
        assert download_fit(c, 5) is None


def test_a_zip_with_no_fit_holds_no_file():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("notes.txt", b"no fit here")
    with _client({"/download-service/files/activity/6": httpx.Response(200, content=buf.getvalue())}) as c:
        assert download_fit(c, 6) is None


def _wellness_routes(day: str) -> dict:
    return {
        "/usersummary-service/usersummary/daily": httpx.Response(
            200,
            json={
                "calendarDate": day,
                "includesWellnessData": True,
                "restingHeartRate": 44,
                "averageStressLevel": 21,
                "bodyBatteryHighestValue": 88,
                "bodyBatteryLowestValue": 19,
                "lastSyncTimestampGMT": f"{day}T20:00:00.0",
            },
        ),
        "/sleep-service/sleep/dailySleep": httpx.Response(
            200,
            json={
                "calendarDate": day,
                "sleepTimeSeconds": 27000,
                "awakeSleepSeconds": 1200,
                "sleepStartTimestampGMT": 1765229400000,
                "sleepEndTimestampGMT": 1765257600000,
                "sleepWindowConfirmed": True,
                "sleepFromDevice": True,
                "sleepScores": {"overall": {"value": 81}},
            },
        ),
        f"/hrv-service/hrv/{day}": httpx.Response(
            200,
            json={"hrvSummary": {"lastNightAvg": 62, "weeklyAvg": 60, "status": "BALANCED"}, "hrvReadings": []},
        ),
        f"/weight-service/weight/range/{day}/{day}": httpx.Response(
            200,
            json={
                "dailyWeightSummaries": [
                    {"summaryDate": day, "allWeightMetrics": [{"calendarDate": day, "weight": 70500.0}]}
                ],
                "totalAverage": {"weight": 70500.0},
            },
        ),
    }


def test_a_wellness_day_reads_through_the_same_extractors():
    import datetime as dt

    day = "2026-12-08"
    with _client(_wellness_routes(day)) as c:
        observations = extract_observations(dt.date(2026, 12, 8), GarminWellnessFetcher(c).fetch_bundle(day))
    by = {o.metric: o for o in observations}
    assert by[WellnessMetric.RESTING_HR].value == 44
    assert by[WellnessMetric.STRESS_SCORE].value == 21
    assert by[WellnessMetric.BODY_BATTERY_HIGH].value == 88
    assert by[WellnessMetric.OVERNIGHT_HRV].value == 62
    assert by[WellnessMetric.HRV_7DAY_AVG].value == 60
    assert by[WellnessMetric.SLEEP_DURATION].status == WellnessStatus.OBSERVED
    assert by[WellnessMetric.SLEEP_SCORE].value == 81
    assert by[WellnessMetric.WEIGHT].value == pytest.approx(70.5)
    # The Personal API has no Endurance Score: recorded as not in the source, never as a gap.
    assert by[WellnessMetric.ENDURANCE_SCORE].status == WellnessStatus.NOT_AVAILABLE_IN_SOURCE


def test_empty_answers_keep_the_unofficial_clients_meaning():
    day = "2026-12-08"
    with _client(
        {
            "/usersummary-service/usersummary/daily": httpx.Response(200, content=b""),
            "/sleep-service/sleep/dailySleep": httpx.Response(200, content=b""),
            f"/hrv-service/hrv/{day}": httpx.Response(204),
        }
    ) as c:
        # An empty user summary is a failure (a vendor gap), as the unofficial client raises it.
        with pytest.raises(PersonalApiError):
            c.get_user_summary(day)
        assert c.get_sleep_data(day) == {}
        assert c.get_hrv_data(day) is None


def test_weight_falls_back_to_the_days_latest_entry():
    day = "2026-12-08"
    route = {
        f"/weight-service/weight/range/{day}/{day}": httpx.Response(
            200,
            content=json.dumps(
                {"dailyWeightSummaries": [{"latestWeight": {"weight": 71000.0}}], "totalAverage": None}
            ).encode(),
        )
    }
    with _client(route) as c:
        assert c.get_body_composition(day, day) == {"dateWeightList": [{"weight": 71000.0}], "totalAverage": None}


def test_the_key_expiry_counts_days_and_goes_negative_once_past():
    import datetime as dt

    today = dt.date(2026, 12, 9)
    assert personal_api.key_expires_in_days(dt.date(2027, 12, 9), today) == 365
    assert personal_api.key_expires_in_days(dt.date(2026, 12, 1), today) == -8
    assert personal_api.key_expires_in_days(None, today) is None
