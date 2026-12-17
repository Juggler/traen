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

The key is every athlete's one route since WORKLOG D272: the unofficial sign-in, its token
freshener and the side-by-side check that proved this route (the same activities, every FIT byte
for byte and every settled wellness reading equal, over two weeks of real data, D233) are gone. An
athlete with no key stored is not connected.

**The token relay** (WORKLOG D290). Since 2026-12-04 Garmin's token endpoint answers an empty 500 to
a valid key sent from many cloud hosts, while home connections and Google's servers still get a
token, and the data endpoints keep answering a token wherever it came from (Garmin forum thread
449469); traen's Scaleway hosts were refused from 2026-12-16 15:34 UTC. So an athlete may deploy a
Google Apps Script web app in their own Google account (``web/src/lib/garmin-token-relay.gs``,
which the Profile card hands over): traen posts the key to it, it asks Garmin's token endpoint and
answers Garmin's status and, on a 200, the token. :func:`obtain_token` asks the relay first when one
is stored, and Garmin directly when there is none or the relay itself failed. A token lasts 24
hours, so the pull keeps it (``traen.garmin.store``) and asks again only near its end.
"""

from __future__ import annotations

import base64
import binascii
import datetime as dt
import json
import re
from typing import Any
from urllib.parse import urlsplit

import httpx

BASE_URL = "https://personal.connectapi.garmin.com"
TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"
#: Where the athlete creates a key (Garmin's Personal API page names it).
CREATE_KEY_URL = "https://connect.garmin.com/app/settings/personalApiToken"

#: Per-request timeout. Garmin's official client uses 30 s.
TIMEOUT_S = 30.0
#: A Google Apps Script web app's address, the only place a relay may be: a consumer account's
#: (``/macros/s/<id>/exec``) or a Google Workspace domain's (``/a/macros/<domain>/s/<id>/exec``).
RELAY_URL_PATTERN = re.compile(
    r"^https://script\.google\.com/(?:macros|a/macros/[A-Za-z0-9.-]{1,253})/s/[A-Za-z0-9_-]{10,200}/exec$"
)
#: Where Apps Script hands a web app's answer over (a 302 from the ``/exec`` address): the one host
#: the relay's redirect may lead to.
RELAY_ANSWER_HOST = "script.googleusercontent.com"
#: What the relay script says it is, in every answer, so a page that is not it (Google's sign-in
#: page, a script deployed for its owner only) is told apart from Garmin's answer.
RELAY_NAME = "traen-garmin-token-relay"
#: Per relay request (the POST, then its answer's GET). Apps Script starts a cold script in seconds
#: and then asks Garmin; the bound keeps a key save that tries the relay and then Garmin directly
#: (2 x 25 s + 30 s) inside the Profile card's two-minute wait.
RELAY_TIMEOUT_S = 25.0
#: Activities asked for per listing page, and the most pages one listing reads before it fails
#: loudly rather than loop (a server that never answers a short page).
LIST_PAGE = 100
LIST_MAX_PAGES = 100


class PersonalApiError(RuntimeError):
    """A Personal API call failed in a way the pipeline should see as a failure."""


class KeyRefused(PersonalApiError):
    """Garmin's token endpoint refused the key (401): wrong, expired or deleted. Nothing else will
    work until the athlete stores a new one."""


class RelayError(PersonalApiError):
    """The relay itself failed: unreachable, or answering something other than the relay script's
    answer. Garmin was not asked, or its answer did not come back."""


class RelayNotPublic(RelayError):
    """Google asked for a sign-in before it would run the relay (a 401 or 403, or a redirect to its
    sign-in page): the web app is deployed for signed-in users only, not for anyone."""


#: Where Google sends a caller that must sign in first.
GOOGLE_SIGN_IN_HOST = "accounts.google.com"


def exchange_token(key: str, *, http: httpx.Client) -> str:
    """The 24-hour access token for ``key``. Raises :class:`KeyRefused` on a 401, and
    :class:`PersonalApiError` on any other failure (the status code only, never a body: an
    error page may echo the request)."""
    try:
        response = http.post(
            TOKEN_PATH, headers={"Accept": "*/*", "Authorization": f"ApiKey {key}"}, timeout=TIMEOUT_S
        )
    except httpx.HTTPError as exc:
        raise PersonalApiError(f"Garmin's token endpoint could not be reached ({type(exc).__name__})") from None
    if response.status_code == 401:
        raise KeyRefused("Garmin refused the key (401)")
    if response.status_code != 200:
        raise PersonalApiError(f"Garmin's token endpoint answered {response.status_code}")
    token = response.text.strip()
    if token.count(".") != 2:  # a JWT, as plain text
        raise PersonalApiError("Garmin's token endpoint did not answer a token")
    return token


def exchange_token_via_relay(key: str, relay_url: str, *, http: httpx.Client) -> str:
    """The 24-hour access token for ``key``, asked of Garmin by the athlete's relay (the module
    docstring). Raises :class:`KeyRefused` when Garmin answered the relay 401,
    :class:`PersonalApiError` for any other answer of Garmin's, and :class:`RelayError` when the
    relay failed. Follows one redirect, and only to :data:`RELAY_ANSWER_HOST`; never quotes an
    answer (an error page may echo the request)."""
    if not RELAY_URL_PATTERN.match(relay_url):
        raise RelayError("the relay's address is not a Google Apps Script web app's")
    try:
        response = http.post(relay_url, json={"key": key}, timeout=RELAY_TIMEOUT_S, follow_redirects=False)
        if response.is_redirect:
            target = urlsplit(response.headers.get("location", ""))
            if target.hostname == GOOGLE_SIGN_IN_HOST:
                raise RelayNotPublic("the relay asked for a sign-in: it is not deployed for anyone")
            if target.scheme != "https" or target.hostname != RELAY_ANSWER_HOST:
                raise RelayError("the relay sent traen elsewhere")
            response = http.get(target.geturl(), timeout=RELAY_TIMEOUT_S, follow_redirects=False)
    except (httpx.HTTPError, ValueError) as exc:  # ValueError: a Location urlsplit cannot read
        raise RelayError(f"the relay could not be reached ({type(exc).__name__})") from None
    if response.status_code in (401, 403):
        raise RelayNotPublic(f"the relay answered {response.status_code}: it is not deployed for anyone")
    if response.status_code != 200:
        raise RelayError(f"the relay answered {response.status_code}")
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict) or body.get("relay") != RELAY_NAME:
        raise RelayError("the relay's address answers something other than traen's script")
    status = body.get("status")
    if status == 401:
        raise KeyRefused("Garmin refused the key (401)")
    if status != 200:
        shown = status if isinstance(status, int) else "nothing"
        raise PersonalApiError(f"Garmin's token endpoint answered {shown} to the relay")
    token = body.get("token")
    if not isinstance(token, str) or token.strip().count(".") != 2:
        raise PersonalApiError("Garmin's token endpoint did not answer the relay a token")
    return token.strip()


def obtain_token(key: str, *, relay_url: str | None = None, http: httpx.Client | None = None) -> str:
    """A fresh 24-hour token for ``key``: through the relay when one is stored, else from Garmin
    directly; and directly too when the relay itself failed (:class:`RelayError`), so a broken relay
    costs nothing while Garmin answers traen's host. A key Garmin refused is refused either way.
    Raises as :func:`exchange_token`; when both routes failed, the message names both."""
    with _http_client() if http is None else _Borrowed(http) as client:
        if relay_url:
            try:
                return exchange_token_via_relay(key, relay_url, http=client)
            except RelayError as relay_failed:
                try:
                    return exchange_token(key, http=client)
                except KeyRefused:
                    raise
                except PersonalApiError as direct_failed:
                    raise PersonalApiError(f"{relay_failed}; directly, {direct_failed}") from None
        return exchange_token(key, http=client)


class _Borrowed:
    """A caller's HTTP client as a context manager that leaves it open."""

    def __init__(self, http: httpx.Client) -> None:
        self._http = http

    def __enter__(self) -> httpx.Client:
        return self._http

    def __exit__(self, *exc: object) -> None:
        return None


def token_expires_at(token: str) -> dt.datetime | None:
    """When the token stops working, read from its JWT ``exp`` claim (UTC), or None when it carries
    none that can be read. Nothing is verified: traen only uses it to know when to ask again."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return dt.datetime.fromtimestamp(int(claims["exp"]), dt.UTC)
    except (IndexError, ValueError, KeyError, TypeError, OverflowError, OSError, binascii.Error):
        return None


def _http_client() -> httpx.Client:
    return httpx.Client(base_url=BASE_URL, timeout=TIMEOUT_S, follow_redirects=False)


def check_key(key: str, *, relay_url: str | None = None) -> str:
    """Ask for a token once to see whether Garmin takes ``key``, and answer it. Raises as
    :func:`obtain_token`."""
    return obtain_token(key, relay_url=relay_url)


def check_relay(key: str, relay_url: str) -> str:
    """Ask the relay alone for a token for ``key``, and answer it. Raises as
    :func:`exchange_token_via_relay`."""
    with _http_client() as http:
        return exchange_token_via_relay(key, relay_url, http=http)


class PersonalApiClient:
    """A signed-in Personal API client for one athlete's key, answering the pipeline's client
    methods (the module docstring). Takes ``token`` when the caller holds one still valid, else
    asks for one on construction (:func:`obtain_token`, through ``relay_url`` when given); the token
    it reads with is :attr:`token`. Close it (or use it as a context manager) when the pull ends."""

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

    def __init__(
        self, key: str, *, http: httpx.Client | None = None, token: str | None = None, relay_url: str | None = None
    ) -> None:
        self._own_http = http is None
        self._http = http or _http_client()
        if token is None:
            try:
                token = obtain_token(key, relay_url=relay_url, http=self._http)
            except Exception:
                self.close()
                raise
        self.token = token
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
