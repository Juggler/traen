"""The side-by-side check (WORKLOG D219): does Garmin's Personal API hand traen what the unofficial
sign-in stored?

While ``personal_api.PERSONAL_API_LIVE`` is off, an athlete's stored key feeds only this check. It
reads the last ``COMPARE_DAYS`` through the key and holds each answer against what the unofficial
pull stored for the same thing: the activity listing (which activities, and each row's fields, less
the keys Garmin's listing flips on its own, ``traen.sync.fetch._VOLATILE_LISTING_KEYS``), each
activity's summary, each original FIT file by its hash, and each settled wellness day as the rows
traen derives from it (value and status per metric, through the same extractors). It writes nothing.

The report is counts and the NAMES of fields that differ, never a value, so it can go to the Job's
log. Two differences are expected and listed apart, since the Personal API lacks them: the
activity weather and the Endurance Score (``personal_api``'s docstring). Which activities each side
holds is judged only on the window's inner days (``EDGE_DAYS``), and a call that fails is counted
under ``errors`` rather than as a difference, so a throttled run reads apart from a mapping bug. A
field on one side only is named with the side that lacks it. ``device_from_fit`` counts the
activities whose FIT serial number is the listing's ``deviceId``, which the Personal API's listing
lacks (the first run on production, 2026-12-09).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import math
from collections import Counter
from typing import Any

import fitparse
import httpx
import structlog
from sqlalchemy import func, select

from traen.db.models import RawActivity, WellnessMetric, WellnessObservation
from traen.db.session import open_session
from traen.garmin import personal_api, store
from traen.sync.fetch import _transform_relevant, activity_date
from traen.sync.garmin_client import download_fit
from traen.sync.wellness import GarminWellnessFetcher, _relabel_hrv_absence, extract_observations
from traen.timezone import athlete_today, athlete_zone

logger = structlog.get_logger(__name__)

#: How many days back the check reads. Two weeks hold a dozen activities and every metric's
#: settled days, about a hundred calls, small beside Garmin's unpublished limits.
COMPARE_DAYS = 14
#: Wellness days younger than this are still changing at Garmin (``traen.sync.wellness``'s
#: ``WELLNESS_SETTLE_HOURS``), so their stored rows are not a fair reference.
SETTLED_AFTER_DAYS = 2
#: What the Personal API does not offer, so a difference there is expected, not a finding.
EXPECTED_MISSING_METRICS = frozenset({WellnessMetric.ENDURANCE_SCORE.value})
#: How deep :func:`differing_paths` names a nested field ("summaryDTO.directWorkoutRpe").
PATH_DEPTH = 2
#: Garmin lists by the device's local start date, traen dates an activity on the athlete's calendar,
#: and an activity can reach Garmin after the slot's sync: so which activities each side holds is
#: judged only on the days strictly inside the window, never its first day or today.
EDGE_DAYS = 1
#: The wellness calls the check counts as failed when they raise; the Endurance Score's is not one
#: (the Personal API answers it empty by design).
_WELLNESS_CALLS = ("user_summary", "sleep_data", "hrv_data", "body_composition")


#: How a field on one side only is named: the official answer (``a``) lacks it, or the stored one does.
NOT_IN_OFFICIAL, NOT_STORED = " (not in official)", " (not stored)"


def differing_paths(a: Any, b: Any, prefix: str = "", depth: int = PATH_DEPTH) -> set[str]:
    """The dotted names of the fields where the official answer ``a`` and the stored ``b`` differ:
    a key on one side only, named with :data:`NOT_IN_OFFICIAL` or :data:`NOT_STORED`, or a value
    unequal, named bare. Dicts are walked ``depth`` levels; below that, and for lists, the whole
    value is compared. Numbers compare as numbers (``1`` equals ``1.0``)."""
    if isinstance(a, dict) and isinstance(b, dict) and depth > 0:
        out: set[str] = set()
        for key in set(a) | set(b):
            name = f"{prefix}{key}"
            if key not in a:
                out.add(name + NOT_IN_OFFICIAL)
            elif key not in b:
                out.add(name + NOT_STORED)
            else:
                out |= differing_paths(a[key], b[key], f"{name}.", depth - 1)
        return out
    return set() if _same(a, b) else {prefix.rstrip(".") or "(whole)"}


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b  # True is not 1
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
    return a == b


def compare_recent(*, days: int = COMPARE_DAYS, client=None, today: dt.date | None = None) -> dict:
    """The check's report for the athlete in scope, or ``{"skipped": why}``. ``client`` is a
    signed-in Personal API client (tests pass a fake); by default the stored key signs one in."""
    with open_session() as s:
        creds = store.get_credentials(s)
    if creds is None or creds["api_key"] is None:
        return {"skipped": "no key stored"}
    if personal_api.PERSONAL_API_LIVE:
        return {"skipped": "the key is the sync's route already"}
    zone = athlete_zone()
    today = today or athlete_today(zone)
    start = today - dt.timedelta(days=days)
    own = client is None
    if own:
        client = personal_api.PersonalApiClient(creds["api_key"])
    try:
        report = {
            "window": {"from": start.isoformat(), "to": today.isoformat()},
            "activities": _compare_activities(client, start, today, zone),
            "wellness": _compare_wellness(client, start, today - dt.timedelta(days=SETTLED_AFTER_DAYS)),
        }
    finally:
        if own:
            client.close()
    report["clean"] = _clean(report)
    return report


def _compare_activities(client, start: dt.date, end: dt.date, zone) -> dict:
    official = {
        str(row["activityId"]): row
        for row in client.get_activities_by_date(start.isoformat(), end.isoformat())
        if row.get("activityId") is not None
    }
    # An activity is ingested on or after its day; two days' margin covers any zone. Only the hash
    # of each FIT is read, in SQL, not the file.
    since = dt.datetime.combine(start - dt.timedelta(days=2), dt.time(), tzinfo=dt.UTC)
    fit_hash = func.encode(func.sha256(RawActivity.fit_data), "hex")
    with open_session() as s:
        rows = s.execute(
            select(RawActivity.provider_activity_id, RawActivity.raw_data, RawActivity.detail_data, fit_hash).where(
                RawActivity.provider == "garmin", RawActivity.ingested_at >= since
            )
        ).all()
    stored = {
        key: (raw, detail, digest)
        for key, raw, detail, digest in rows
        if (day := activity_date(raw, zone)) is not None and start <= day <= end
    }

    inner_from, inner_to = start + dt.timedelta(days=EDGE_DAYS), end - dt.timedelta(days=EDGE_DAYS)

    def inner(raw: dict) -> bool:
        day = activity_date(raw, zone)
        return day is not None and inner_from <= day <= inner_to

    common = sorted(set(official) & set(stored))
    listing = Counter()
    listing_equal = 0
    detail = Counter()
    detail_equal = detail_compared = 0
    fit_equal = fit_compared = 0
    device_equal = device_compared = 0
    errors = Counter()
    for key in common:
        raw, details, digest = stored[key]
        diff = differing_paths(_transform_relevant(official[key]), _transform_relevant(raw))
        listing.update(diff)
        listing_equal += not diff
        if details:
            try:
                ours = client.get_activity(key) or {}
            except (httpx.HTTPError, personal_api.PersonalApiError):
                errors["summary"] += 1
            else:
                diff = differing_paths(ours, details)
                detail.update(diff)
                detail_compared += 1
                detail_equal += not diff
        if digest:
            try:
                data = download_fit(client, key)
            except (httpx.HTTPError, personal_api.PersonalApiError):
                errors["fit"] += 1
            else:
                fit_compared += 1
                fit_equal += data is not None and hashlib.sha256(data).hexdigest() == digest
                if data is not None and raw.get("deviceId") is not None:
                    device_compared += 1
                    device_equal += _fit_serial(data) == str(raw["deviceId"])
    return {
        "official": len(official),
        "stored": len(stored),
        "only_official": sum(1 for key, row in official.items() if key not in stored and inner(row)),
        "only_stored": sum(1 for key, (raw, _, _) in stored.items() if key not in official and inner(raw)),
        "listing": {"compared": len(common), "equal": listing_equal, "fields": dict(listing.most_common(30))},
        "summary": {"compared": detail_compared, "equal": detail_equal, "fields": dict(detail.most_common(30))},
        "fit": {"compared": fit_compared, "equal": fit_equal},
        "device_from_fit": {"compared": device_compared, "equal": device_equal},
        "errors": dict(errors),
    }


def _fit_serial(data: bytes) -> str | None:
    """The recording device's serial number (``file_id.serial_number``) as text, or None. Garmin's
    listing names the device as ``deviceId``; the Personal API's does not, so whether the FIT's
    serial is that same number decides whether the device can come from the file."""
    try:
        for message in fitparse.FitFile(io.BytesIO(data)).get_messages("file_id"):
            serial = message.get_value("serial_number")
            return None if serial is None else str(serial)
    except Exception:  # an unreadable file names no device
        return None
    return None


def _compare_wellness(client, start: dt.date, last: dt.date) -> dict:
    fetcher = GarminWellnessFetcher(client)
    metrics = Counter()
    days = rows = equal = failed_days = 0
    current = start
    while current <= last:
        bundle = fetcher.fetch_bundle(current.isoformat())
        days += 1
        if any(getattr(bundle, call).outcome == "exception" for call in _WELLNESS_CALLS):
            failed_days += 1  # a throttled or failed call is not a difference: the day is skipped
            current += dt.timedelta(days=1)
            continue
        observations = extract_observations(current, bundle)
        with open_session() as s:  # reads only: the relabel and the stored rows
            _relabel_hrv_absence(s, current, observations)
            stored = {
                metric: (status, value)
                for metric, status, value in s.execute(
                    select(WellnessObservation.metric, WellnessObservation.status, WellnessObservation.value).where(
                        WellnessObservation.date == current
                    )
                )
            }
        for obs in observations:
            ref = stored.get(obs.metric)
            if ref is None:
                continue
            rows += 1
            if obs.status == ref[0] and _same_value(obs.value, ref[1]):
                equal += 1
            else:
                metrics[WellnessMetric(obs.metric).value] += 1
        current += dt.timedelta(days=1)
    expected = {m: n for m, n in metrics.items() if m in EXPECTED_MISSING_METRICS}
    return {
        "days": days,
        "failed_days": failed_days,
        "rows": rows,
        "equal": equal,
        "metrics": {m: n for m, n in metrics.items() if m not in EXPECTED_MISSING_METRICS},
        "expected_missing": expected,
    }


def _same_value(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return a is b
    return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-6)


def _clean(report: dict) -> bool:
    """Whether the two routes agreed on everything but what the Personal API lacks: the same
    activities, every listing row, summary and FIT equal, every settled wellness row equal, with
    something compared on both sides and no call failed (a run that compared nothing proves
    nothing)."""
    acts, well = report["activities"], report["wellness"]
    return (
        acts["listing"]["compared"] > 0
        and well["rows"] > 0
        and not acts["errors"]
        and well["failed_days"] == 0
        and acts["only_official"] == 0
        and acts["only_stored"] == 0
        and acts["listing"]["equal"] == acts["listing"]["compared"]
        and acts["summary"]["equal"] == acts["summary"]["compared"]
        and acts["fit"]["equal"] == acts["fit"]["compared"]
        and not well["metrics"]
    )
