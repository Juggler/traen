"""The pull's first step: list Garmin's activities, download what is not stored yet (the FIT, the
detail, the weather) and upsert the raw rows; and the wellness range.

:meth:`traen.sync.service.SyncService.sync` owns the three windows (its docstring says why there are
three) and calls :func:`sync_activities` with the listing window and :func:`sync_wellness_range` with
the wellness window. Nothing here transforms: a raw row whose payload changed in a way the transform
can see is left ``processed = False`` for the service's transform loop.

Through Garmin's Personal API (WORKLOG D233, the one route since D272) the listing and the summary
lack fields the unofficial client's carried: Garmin's bookkeeping flags, which nothing here reads,
and the listing's ``deviceId``, which a retest's device condition and the data access read. A client that names them
(``listing_lacks``, ``summary_lacks``) has each stored row keep its value at exactly those paths
(:func:`keep_stored`), so a stored row loses nothing and an unchanged one is not rewritten, while a
key the answer leaves out anywhere else is gone at Garmin too and stays gone. A row with no
``deviceId`` takes it from a Garmin-made FIT's serial number (:func:`garmin_fit_serial`), Garmin's
unit id for its own devices (equal on 7 of 9 activities on production, 2026-12-10); a file another
maker wrote (an app, a platform) names its own serial, so such a row keeps no device.
"""

from __future__ import annotations

import io
import sys
import zipfile
from datetime import date, timedelta, tzinfo

import fitparse
import structlog
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from traen.db.models import RawActivity
from traen.sync.wellness import GarminWellnessFetcher, ingest_wellness_range
from traen.timezone import athlete_day
from traen.transformers.garmin import parse_start_time_gmt

logger = structlog.get_logger(__name__)

# Keys Garmin's activity LISTING returns inconsistently for an unchanged session.
# Measured 2026-08-09 by re-listing 45 days and diffing against the stored mirror:
# these nine differed on 36 of 45 already-stored activities while nothing about the
# sessions had changed. Nothing in the codebase reads any of them.
#
# This matters only because the listing window is now wide. Treating a flip here as
# a real change would mark ~36 activities unprocessed and force that many FIT
# re-parses on the first sync after deploy, per athlete, for nothing.
#
# A DENYLIST, deliberately: omitting a volatile key costs one wasted re-transform,
# whereas an allowlist that omitted a REAL key would silently serve stale results.
_VOLATILE_LISTING_KEYS = frozenset(
    {
        "isAtpActivity",
        "isFavorite",
        "isPR",
        "isElevationCorrected",
        "isPurposeful",
        "isManualActivity",
        "isAutoCalcCalories",
        "isDecoDive",
        "isParent",
    }
)


def _transform_relevant(payload: dict) -> dict:
    """The part of a listing payload a change to which is worth re-transforming."""
    return {k: v for k, v in payload.items() if k not in _VOLATILE_LISTING_KEYS}


def activity_date(raw: dict, zone: tzinfo) -> date | None:
    """The activity's day on the athlete's calendar, from a raw Garmin listing row (best-effort).

    ``startTimeGMT`` is parsed by the transformer's own parser and converted through the
    athlete's ``zone`` — the conversion ``SyncService._activity_day`` and ``sync_health`` use —
    so the mutable edge below and every day-keyed read agree on the day. Its first ten
    characters were the UTC date: the edge was a day short for a session after local midnight
    east of UTC, and a day long for every evening session west of it (bug hunt BH-89). A row
    with no readable GMT start falls back to the device's ``startTimeLocal`` as written, which
    is already a calendar date.
    """
    gmt = raw.get("startTimeGMT")
    if gmt:
        try:
            return athlete_day(parse_start_time_gmt(str(gmt)), zone)
        except ValueError:
            pass
    try:
        return date.fromisoformat(str(raw.get("startTimeLocal") or "")[:10])
    except ValueError:
        return None


# Give up re-downloading an activity's FIT after this many failed attempts. Needed
# because the listing window is now WIDE: an activity Garmin simply has no FIT for
# (a third-party push) stays in view of every future sync, and without a ceiling it
# would be re-requested three times a day forever. A typed-in Connect entry answered
# with no file is put at the ceiling at once (`sync_activities`).
MAX_FIT_ATTEMPTS = 5
# How long after an activity's ingest a FAILED detail or weather fetch is retried
# (see `sync_activities`). Two weeks of syncs is some forty attempts, past any
# rate-limit episode or outage on record; then a failure stores the `{}` marker and
# the activity stops being asked about, as a 404 does at once.
DETAIL_RETRY_DAYS = 14

def _answered_not_found(exc: BaseException) -> bool:
    """True when Garmin answered 404: a definite "nothing there", where a 429, a 5xx or a
    timeout says nothing about the activity. Walks the exception's explicit causes, since a
    wrapper may raise from the HTTP error; never an implicit ``__context__``, which would let a
    404 handled on the way read as the answer to a different failure. The two mistakes are not
    equal: a 404 missed is retried until ``DETAIL_RETRY_DAYS``, a 404 imagined stores ``{}`` and
    an old activity is never asked again."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if getattr(getattr(current, "response", None), "status_code", None) == 404:
            return True
        current = current.__cause__
    return False


def download_fit(client, activity_id: str | int) -> bytes | None:
    """An activity's original ``.fit`` bytes, or None when Garmin holds no file for it.

    Garmin serves the original upload as a zip (``PersonalApiClient.download_activity``), so the
    first ``.fit`` member is the file. An answer that is no zip, or a zip with no ``.fit`` (an entry
    typed into Garmin Connect), is None, which the caller reads as "no stream data"."""
    raw = client.download_activity(str(activity_id))
    if not raw:
        return None
    buf = io.BytesIO(raw)
    if not zipfile.is_zipfile(buf):
        return None
    with zipfile.ZipFile(buf) as zf:
        fit_names = [n for n in zf.namelist() if n.lower().endswith(".fit")]
        return zf.read(fit_names[0]) if fit_names else None


def keep_stored(new: dict, stored: dict | None, paths: frozenset[str]) -> dict:
    """``new`` with ``stored``'s value at each dotted path in ``paths`` that ``new`` lacks (one or
    two levels). A value both hold is ``new``'s, and a path whose parent ``new`` lacks is left out."""
    if not stored or not paths:
        return new
    merged = dict(new)
    for path in paths:
        head, _, leaf = path.partition(".")
        if not leaf:
            if head not in merged and head in stored:
                merged[head] = stored[head]
            continue
        inner, held = merged.get(head), stored.get(head)
        if isinstance(inner, dict) and isinstance(held, dict) and leaf not in inner and leaf in held:
            merged[head] = {**inner, leaf: held[leaf]}
    return merged


def garmin_fit_serial(data: bytes) -> int | None:
    """The recording device's serial number (``file_id.serial_number``) when Garmin made the file
    (``file_id.manufacturer``), else None: Garmin's ``deviceId`` for its own devices."""
    try:
        for message in fitparse.FitFile(io.BytesIO(data)).get_messages("file_id"):
            serial = message.get_value("serial_number")
            made_by_garmin = message.get_value("manufacturer") == "garmin"
            return serial if made_by_garmin and isinstance(serial, int) else None
    except Exception:  # an unreadable file names no device
        return None
    return None


def _fetch_extra(garmin_client, method: str, activity_id, retry_spent: bool) -> dict | None:
    """One rich-sync fetch (``get_activity``, the detail, or ``get_activity_weather``): the
    payload; ``{}`` for a definite empty answer (None, a 404) or a failure past the retry
    bound; None for any other failure, which leaves the stored column as it is
    (``_upsert_raw_activity``). A client without the method fails like any other call."""
    try:
        return getattr(garmin_client, method)(activity_id) or {}
    except Exception as exc:
        if _answered_not_found(exc):
            return {}
        logger.warning("%s failed for %s", method, activity_id, exc_info=True)
        return {} if retry_spent else None


def sync_activities(db: Session, garmin_client, start: date, end: date, *, zone: tzinfo) -> tuple[int, int, int]:
    """Sync activities in a date range, downloading FIT files for ones not
    already stored. Activities already present with a FIT are skipped, so an
    interrupted sync resumes without re-downloading everything — and so a
    WIDE listing window (see :meth:`SyncService.sync`) costs no extra downloads at all.

    Returns ``(listed, new_count, fit_failures)``. ``fit_failures`` counts the activities whose file
    should have arrived and did not: a download that raised, or an answer with no file. A session
    typed into Garmin Connect (the listing's ``manualActivity``) may have no file at all, so an
    answer with none (empty, or a 404) is no failure there, and its ``fit_attempts`` goes to the
    ceiling at once: it is asked once, never again."""
    lacks = (
        getattr(garmin_client, "listing_lacks", frozenset()),
        getattr(garmin_client, "summary_lacks", frozenset()),
    )
    print(f"     Fetching activity list: {start} -> {end} ...", end="", flush=True, file=sys.stderr)
    activities = garmin_client.get_activities_by_date(start.isoformat(), end.isoformat())
    total = len(activities)
    print(f" {total} activities found", file=sys.stderr)

    # Pre-load which activities already hold their FIT bytes so a resumed
    # sync skips re-downloading them. Activities stored without a FIT
    # (volume-only, or a failed/missing download) are left for a retry so a
    # late FIT can still arrive — but only until MAX_FIT_ATTEMPTS, since the
    # wide listing window keeps them in view indefinitely.
    existing = {
        row.provider_activity_id: row
        for row in db.execute(
            select(
                RawActivity.provider_activity_id,
                RawActivity.fit_data.isnot(None).label("has_fit"),
                RawActivity.detail_data.isnot(None).label("has_detail"),
                RawActivity.weather_data.isnot(None).label("has_weather"),
                RawActivity.fit_attempts,
                # On the database's clock, the one that stamped `ingested_at`.
                (RawActivity.ingested_at < func.now() - timedelta(days=DETAIL_RETRY_DAYS)).label(
                    "retry_spent"
                ),
            )
            .where(RawActivity.provider == "garmin")
        ).all()
    }

    count = 0
    skipped = 0
    fit_failures = 0
    for i, raw in enumerate(activities, 1):
        activity_id = raw.get("activityId")
        stored = existing.get(str(activity_id)) if activity_id else None
        activity_day = activity_date(raw, zone)
        mutable = activity_day is not None and activity_day >= end - timedelta(days=2)
        fit_bytes = None
        fit_attempted = fit_settled = False
        detail_data = None
        weather_data = None
        if activity_id:
            exhausted = stored is not None and stored.fit_attempts >= MAX_FIT_ATTEMPTS
            if (stored is None or not stored.has_fit) and not exhausted:
                print(f"     Downloading FIT {i}/{total} ...\r", end="", flush=True, file=sys.stderr)
                fit_attempted = True
                typed_in = raw.get("manualActivity") is True
                answered = True  # Garmin answered: with a file, or with none
                try:
                    fit_bytes = download_fit(garmin_client, activity_id)
                except Exception as exc:
                    answered = _answered_not_found(exc)
                    if not (typed_in and answered):
                        logger.warning("Failed to download FIT for activity %s", activity_id, exc_info=True)
                fit_settled = typed_in and answered and fit_bytes is None
                if fit_bytes is None and not fit_settled:
                    fit_failures += 1
            else:
                skipped += 1
            # Rich-sync: per-activity detail (feel/RPE) + weather. Each is
            # individually best-effort — a manual club swim without either
            # must never fail the sync. A DEFINITE empty answer (None, or a
            # 404) stores `{}`, the "fetched, nothing there" marker: it
            # satisfies has_detail/has_weather, so the wide listing window
            # never asks again (the transformer reads `{}` as absent) — an
            # old activity Garmin keeps 404-ing on would otherwise be
            # re-asked three times a day for six weeks, and Garmin
            # rate-limits. A fetch that RAISES (a 429, a 5xx, a timeout) says
            # nothing about the activity, so it leaves the column as it was
            # and the next sync asks again, until DETAIL_RETRY_DAYS after the
            # activity's ingest; only then does a failure store the marker.
            # It stored `{}` at once, so the watch RPE, feel and weather of an
            # activity first fetched past the 2-day `mutable` edge were never
            # retried (bug hunt BH-64). Recent activities are re-fetched on the
            # `mutable` path regardless of the marker.
            retry_spent = stored is not None and bool(stored.retry_spent)
            if stored is None or not stored.has_detail or mutable:
                detail_data = _fetch_extra(garmin_client, "get_activity", activity_id, retry_spent)
            if stored is None or not stored.has_weather or mutable:
                weather_data = _fetch_extra(garmin_client, "get_activity_weather", activity_id, retry_spent)

        created = _upsert_raw_activity(
            db, raw, fit_bytes, detail_data, weather_data, fit_attempted=fit_attempted, fit_settled=fit_settled,
            lacks=lacks,
        )
        if created:
            count += 1

    if total > 0:
        print(f"     Activities: {count} new, {skipped} already stored", file=sys.stderr)
    return total, count, fit_failures


def _upsert_raw_activity(
    db: Session,
    raw_data: dict,
    fit_bytes: bytes | None,
    detail_data: dict | None = None,
    weather_data: dict | None = None,
    *,
    fit_attempted: bool = False,
    fit_settled: bool = False,
    lacks: tuple[frozenset[str], frozenset[str]] = (frozenset(), frozenset()),
) -> bool:
    """Insert a RawActivity if it doesn't exist. Returns True if created.

    Dedupe by provider_activity_id within the current athlete's RLS scope;
    the per-athlete (athlete_id, provider, provider_activity_id) unique
    constraint is the matching backstop, so another athlete carrying the
    same provider id can never fail this athlete's insert.
    If the activity already exists but has no FIT data and fit_bytes is
    provided, updates the existing record with the FIT data and marks it
    for reprocessing; missing detail/weather payloads are backfilled the
    same way.

    ``fit_attempted`` records that a FIT download was tried for this row, so
    a fruitless attempt increments ``fit_attempts`` and eventually stops
    being retried (see MAX_FIT_ATTEMPTS); ``fit_settled``, that it was a typed-in
    entry Garmin holds no file for, takes ``fit_attempts`` to the ceiling at once.

    ``lacks`` names the paths the listing and the summary lack (the module
    docstring): the stored row keeps them, and a ``deviceId`` comes from the FIT.
    """
    raw_id = raw_data.get("activityId")
    if not raw_id:
        # Its start, never its name: an activity's name is the athlete's text.
        logger.warning("Skipping activity with missing activityId (started %s)", raw_data.get("startTimeGMT"))
        return False
    provider_id = str(raw_id)
    # Query only lightweight columns — fit_data is deferred.
    existing = db.execute(
        select(
            RawActivity.id,
            RawActivity.raw_data,
            (RawActivity.fit_data.isnot(None)).label("has_fit"),
            RawActivity.detail_data,
            RawActivity.weather_data,
            RawActivity.fit_attempts,
        ).where(
            RawActivity.provider == "garmin",
            RawActivity.provider_activity_id == provider_id,
        )
    ).one_or_none()
    listing_lacks, summary_lacks = lacks
    if existing:
        raw_data = keep_stored(raw_data, existing.raw_data, listing_lacks)
        if detail_data:
            detail_data = keep_stored(detail_data, existing.detail_data, summary_lacks)
    if "deviceId" in listing_lacks and raw_data.get("deviceId") is None and fit_bytes:
        if (serial := garmin_fit_serial(fit_bytes)) is not None:
            raw_data = {**raw_data, "deviceId": serial}
    if existing:
        values: dict = {}
        # `material` gates the re-transform (a FIT re-parse), NOT the write. The
        # mirror always stores Garmin's latest payload; only a change the
        # transform can actually see is worth paying to reprocess.
        material = False
        if fit_bytes and not existing.has_fit:
            values["fit_data"] = fit_bytes
            material = True
        if raw_data != existing.raw_data:
            values["raw_data"] = raw_data
            material = material or _transform_relevant(raw_data) != _transform_relevant(
                existing.raw_data or {}
            )
        # A payload lands and re-transforms. The empty marker `{}` ("fetched,
        # nothing there") lands only where nothing is stored yet, changes
        # nothing the transform can see, and never replaces a real payload —
        # a mutable-edge re-fetch that comes back empty must not erase what
        # an earlier fetch found.
        if detail_data is not None and detail_data != existing.detail_data:
            if detail_data or not existing.detail_data:
                values["detail_data"] = detail_data
                material = material or bool(detail_data)
        if weather_data is not None and weather_data != existing.weather_data:
            if weather_data or not existing.weather_data:
                values["weather_data"] = weather_data
                material = material or bool(weather_data)
        if fit_attempted and fit_bytes is None:
            values["fit_attempts"] = MAX_FIT_ATTEMPTS if fit_settled else (existing.fit_attempts or 0) + 1
        if values:
            if material:
                values["processed"] = False
            db.execute(update(RawActivity).where(RawActivity.id == existing.id).values(**values))
            db.commit()
        return False

    raw = RawActivity(
        provider="garmin",
        provider_activity_id=provider_id,
        raw_data=raw_data,
        fit_data=fit_bytes,
        detail_data=detail_data,
        weather_data=weather_data,
        generated_by="sync",
        ingested_at=func.clock_timestamp(),
        fit_attempts=(MAX_FIT_ATTEMPTS if fit_settled else 1) if (fit_attempted and fit_bytes is None) else 0,
    )
    db.add(raw)
    db.commit()
    return True


def sync_wellness_range(
    db: Session, garmin_client, start: date, end: date, *, refetch: bool = False, zone: tzinfo
) -> tuple[int, int]:
    """Sync daily wellness data for each day in range.

    Returns ``(days_processed, observations_observed)``: the days actually
    fetched, and what they observed. The observed count is what distinguishes
    "the athlete rested" from "the watch stopped reporting": a run that fetches
    days and observes nothing is the signature of a silently dead feed, which
    `traen.analytics.sync_health` keys on.

    This is the per-day-expensive axis (five endpoint calls per day), which is
    why :meth:`SyncService.sync` keeps it on the narrow incremental window while the cheap
    activity listing reaches much further back. ``refetch`` (an explicit
    ``days``) fetches every day of the range; otherwise a final day is skipped
    (``ingest_wellness_range``)."""
    total_days = (end - start).days + 1
    print(f"     Wellness: {start.isoformat()} -> {end.isoformat()} ({total_days} days)", file=sys.stderr)
    fetcher = GarminWellnessFetcher(garmin_client)
    stats = ingest_wellness_range(db, fetcher, start, end, refetch=refetch, zone=zone)
    print(
        f"     Wellness complete: {stats.days_processed} days, "
        f"{stats.observations_observed}/{stats.observations_written} observed",
        file=sys.stderr,
    )
    # Baselines are computed on-read by traen.analytics.wellness_view (Phase 2
    # decision: pure compute_one_baseline, no stored baseline rows needed).
    return stats.days_processed, stats.observations_observed
