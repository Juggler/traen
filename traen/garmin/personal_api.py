"""Garmin's official Personal API (WORKLOG D219): one athlete's own Garmin Connect data, read with a
key they create themselves.

Since 2026-10-21 every Garmin Connect user can create a Personal API key in Garmin Connect's web
settings (``CREATE_KEY_URL``): no application, no approval, free. The key lasts 30, 90 or 180 days
or a year, is shown once, and is exchanged at ``TOKEN_PATH`` for a 24-hour access token with no
refresh token, so each pull asks for a new one. Garmin's terms make it personal: used only by its
owner, in tools they build or run for themselves, never shared. It is read-only and pull-only.

:class:`PersonalApiClient` answers the methods :class:`traen.sync.service.SyncService` and
:class:`traen.sync.wellness.GarminWellnessFetcher` call, in the shapes of the unofficial
``garminconnect`` client traen read Garmin through until WORKLOG D272, so every raw row stored
before and since reads the same to the pipeline after the fetch. Most of the Personal API is the
same Garmin services at the same paths (the activity listing, an activity, its original file, the
user summary, HRV); where a path differs the answer is reshaped here (sleep, weight). Two things the
unofficial route read are not in the Personal API: an activity's weather (:meth:`get_activity_weather`
answers "nothing there", which the fetch stores as its definite-empty marker) and the Endurance Score
(:meth:`get_endurance_score` answers an empty payload, which the extractor records as
``not_available_in_source``).

The endpoint list and shapes are Garmin's OpenAPI description, "Garmin Connect Personal API" 1.0.0
(``developer.garmin.com/gc-developer-program/personal/swagger-docs/``, read 2026-12-09) and its
official client, ``garmin/connect-personal-api-python``. Garmin publishes no rate limit and may
throttle without notice: a 429, like any failure, raises, and the fetch treats it as a vendor gap.

The key exchange goes through the token freshener (``FRESHENER_URL``, a Cloudflare Worker in
``infra/garmin-token-freshener``) wherever ``FRESHENER_KEY`` is set, as it is in production (WORKLOG
D290): since 2026-12-04 Garmin's token endpoint answers an empty 500 to many datacenter addresses
while it still answers a home connection and Cloudflare's network, and Scaleway's joined them on
2026-12-16. A token got that way reads every data path from the server as before, so only the
exchange moves; every other call stays here.

The key is every athlete's one route since WORKLOG D272: the unofficial sign-in, its refresh
grant (the freshener Worker's first job) and the side-by-side check that proved this route (the
same activities, every FIT byte for byte and every settled wellness reading equal, over two weeks
of real data, D233) are gone. An athlete with no key stored is not connected.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import httpx

from traen.config import get_settings

BASE_URL = "https://personal.connectapi.garmin.com"
TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"
#: Where the athlete creates a key (Garmin's Personal API page names it).
CREATE_KEY_URL = "https://connect.garmin.com/app/settings/personalApiToken"
#: The token freshener: it trades the key at ``TOKEN_PATH`` from Cloudflare's network and answers
#: Garmin's own status and body (``infra/garmin-token-freshener/src/worker.js``).
FRESHENER_URL = "https://garmin-relay.traen.org/token"

#: Per-request timeout. Garmin's official client uses 30 s.
TIMEOUT_S = 30.0
#: Activities asked for per listing page, and the most pages one listing reads before it fails
#: loudly rather than loop (a server that never answers a short page).
LIST_PAGE = 100
LIST_MAX_PAGES = 100


class PersonalApiError(RuntimeError):
    """A Personal API call failed in a way the pipeline should see as a failure."""


class KeyRefused(PersonalApiError):
    """Garmin's token endpoint refused the key (401): wrong, expired or deleted. Nothing else will
    work until the athlete stores a new one."""


def exchange_token(key: str, *, http: httpx.Client) -> str:
    """The 24-hour access token for ``key``, through the token freshener when ``FRESHENER_KEY`` is
    set (the module docstring), else from Garmin directly. Raises :class:`KeyRefused` on a 401, and
    :class:`PersonalApiError` on any other failure (the status code only, never a body: an
    error page may echo the request)."""
    freshener_key = get_settings().freshener_key
    if freshener_key:
        where = "Garmin's token endpoint (through the freshener)"
        url, headers = FRESHENER_URL, {"Authorization": f"Bearer {freshener_key}", "X-Garmin-Key": key}
    else:
        where = "Garmin's token endpoint"
        url, headers = TOKEN_PATH, {"Accept": "*/*", "Authorization": f"ApiKey {key}"}
    try:
        response = http.post(url, headers=headers, timeout=TIMEOUT_S)
    except httpx.HTTPError as exc:
        raise PersonalApiError(f"{where} could not be reached ({type(exc).__name__})") from None
    if response.status_code == 401:
        raise KeyRefused("Garmin refused the key (401)")
    if response.status_code != 200:
        raise PersonalApiError(f"{where} answered {response.status_code}")
    token = response.text.strip()
    if token.count(".") != 2:  # a JWT, as plain text
        raise PersonalApiError("Garmin's token endpoint did not answer a token")
    return token


def _http_client() -> httpx.Client:
    return httpx.Client(base_url=BASE_URL, timeout=TIMEOUT_S, follow_redirects=False)


def check_key(key: str) -> None:
    """Exchange ``key`` once to see whether Garmin takes it. Raises as :func:`exchange_token`."""
    with _http_client() as http:
        exchange_token(key, http=http)


class PersonalApiClient:
    """A signed-in Personal API client for one athlete's key, answering the pipeline's client
    methods (the module docstring). Exchanges the key on construction; close it (or use it as a
    context manager) when the pull ends."""

    #: The fields its listing and summary lack that the unofficial client's carried, as dotted paths:
    #: every difference three runs of the side-by-side check found on production (2026-12-09/10),
    #: none of them a value. The fetch keeps a stored row's value at exactly these paths, and takes
    #: ``deviceId`` from a Garmin FIT (``traen.sync.fetch``'s docstring); any other key an answer
    #: leaves out is gone at Garmin too (a cleared RPE), so it is not brought back.
    listing_lacks = frozenset({
        "atpActivity", "courseId", "deviceId", "hasHeatMap", "hasIntensityIntervals", "hasPolyline",
        "hasSplits", "purposeful", "timeZoneId", "userPro", "userRoles", "activityType.isHidden",
        "activityType.restricted", "activityType.trimmable", "activityType.usesConnectedGps",
        "eventType.sortOrder",
    })
    summary_lacks = frozenset({
        "activityTypeDTO.isHidden", "activityTypeDTO.restricted", "activityTypeDTO.trimmable",
        "activityTypeDTO.usesConnectedGps", "eventTypeDTO.sortOrder", "timeZoneUnitDTO.factor",
        "timeZoneUnitDTO.unitId", "timeZoneUnitDTO.unitKey", "metadataDTO.agentApplicationInstallationId",
        "metadataDTO.agentString", "metadataDTO.associatedCourseId", "metadataDTO.associatedWorkoutId",
        "metadataDTO.deviceApplicationInstallationId", "metadataDTO.deviceMetaDataDTO",
        "metadataDTO.diveNumber", "metadataDTO.groupRideUUID", "metadataDTO.hasChartData",
        "metadataDTO.hasHeatMap", "metadataDTO.hasHrTimeInZones", "metadataDTO.hasIntensityIntervals",
        "metadataDTO.hasPolyline", "metadataDTO.hasPowerTimeInZones", "metadataDTO.hasSplits",
        "metadataDTO.isAtpActivity", "metadataDTO.sessionResultType", "metadataDTO.thirdPartyGymEquipment",
    })

    def __init__(self, key: str, *, http: httpx.Client | None = None) -> None:
        self._own_http = http is None
        self._http = http or _http_client()
        try:
            token = exchange_token(key, http=self._http)
        except Exception:
            self.close()
            raise
        self._headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    def close(self) -> None:
        """Close the HTTP client this instance made; one passed in stays its caller's."""
        if self._own_http:
            self._http.close()

    def __enter__(self) -> PersonalApiClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ── transport ────────────────────────────────────────────────────────────

    def _response(
        self, path: str, params: dict | None = None, *, accept: str | None = None, follow: bool = False
    ) -> httpx.Response:
        headers = self._headers if accept is None else {**self._headers, "Accept": accept}
        response = self._http.get(path, params=params, headers=headers, follow_redirects=follow)
        # An HTTPStatusError carries ``.response.status_code``, which the fetch reads for a 404
        # (``traen.sync.fetch._answered_not_found``); its text names the URL and status only.
        response.raise_for_status()
        return response

    def _get(self, path: str, params: dict | None = None) -> Any:
        """Decoded JSON, or None for an empty answer (Garmin answers 204 for a day without HRV)."""
        response = self._response(path, params)
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    # ── activities ───────────────────────────────────────────────────────────

    def get_activities_by_date(self, startdate: str, enddate: str | None = None) -> list[dict]:
        """Every activity whose local start date is in ``[startdate, enddate]``, newest first, as
        the listing rows (``SummarizedActivityDTO``) the unofficial client returned."""
        params: dict[str, Any] = {"startDate": startdate, "limit": LIST_PAGE}
        if enddate:
            params["endDate"] = enddate
        activities: list[dict] = []
        for page in range(LIST_MAX_PAGES):
            params["start"] = page * LIST_PAGE
            rows = self._get("/activitylist-service/activities/search/activities", params) or []
            activities.extend(rows)
            if len(rows) < LIST_PAGE:
                return activities
        raise PersonalApiError(f"the activity listing ran past {LIST_MAX_PAGES} pages")

    def get_activity(self, activity_id: str | int) -> dict | None:
        """The activity's summary (``ActivitySummaryDTO``): the watch's effort and feel, Garmin's
        training effect and load."""
        return self._get(f"/activity-service/activity/{int(activity_id)}")

    def get_activity_weather(self, activity_id: str | int) -> None:
        """Always None: the Personal API has no weather. The fetch stores its definite-empty marker
        (``traen.sync.fetch._fetch_extra``), so the conditions read as unknown."""
        return None

    def download_activity(self, activity_id: str | int) -> bytes:
        """The activity's original file as Garmin stores it, a zip (``traen.sync.fetch.download_fit``
        extracts the FIT). The one call that follows a redirect, in case Garmin hands the file over
        from storage: httpx drops the ``Authorization`` header when a redirect leaves Garmin's host."""
        return self._response(
            f"/download-service/files/activity/{int(activity_id)}",
            accept="application/zip, application/x-zip-compressed, application/octet-stream",
            follow=True,
        ).content

    # ── wellness ─────────────────────────────────────────────────────────────

    def get_user_summary(self, cdate: str) -> dict:
        """The day's user summary (``UserDailySummaryDto``): resting HR, stress, Body Battery,
        ``includesWellnessData``. An empty answer raises, as the unofficial client's did, so the
        day reads as a vendor gap rather than an unworn watch."""
        payload = self._get("/usersummary-service/usersummary/daily", {"calendarDate": cdate})
        if not payload:
            raise PersonalApiError("no user summary in the answer")
        return payload

    def get_sleep_data(self, cdate: str) -> dict:
        """The night's sleep, wrapped as the unofficial client wrapped it, ``{"dailySleepDTO": ...}``: the
        Personal API answers the ``DailySleepDTO`` itself."""
        payload = self._get("/sleep-service/sleep/dailySleep", {"date": cdate})
        return {"dailySleepDTO": payload} if payload else {}

    def get_hrv_data(self, cdate: str) -> dict | None:
        """The night's HRV (``HrvChartDTO``), None when Garmin has none (204), as the unofficial
        client answered."""
        return self._get(f"/hrv-service/hrv/{cdate}")

    def get_body_composition(self, startdate: str, enddate: str | None = None) -> dict:
        """Weight over ``[startdate, enddate]`` in the unofficial client's shape, ``{dateWeightList,
        totalAverage}``: the Personal API's range answer holds each day's entries under
        ``dailyWeightSummaries[].allWeightMetrics`` and the same ``totalAverage``."""
        end = enddate or startdate
        payload = self._get(f"/weight-service/weight/range/{startdate}/{end}", {"includeAll": "true"}) or {}
        entries: list[dict] = []
        for day in payload.get("dailyWeightSummaries") or []:
            metrics = day.get("allWeightMetrics") or ([day["latestWeight"]] if day.get("latestWeight") else [])
            entries.extend(metrics)
        return {"dateWeightList": entries, "totalAverage": payload.get("totalAverage")}

    def get_endurance_score(self, startdate: str, enddate: str | None = None) -> dict:
        """Always empty: the Personal API has no Endurance Score, which the extractor records as
        ``not_available_in_source``; the readings already stored stay."""
        return {}


def key_expires_in_days(expires_on: dt.date | None, today: dt.date) -> int | None:
    """Days from ``today`` to the key's expiry (negative once it has passed), or None unknown."""
    return None if expires_on is None else (expires_on - today).days
