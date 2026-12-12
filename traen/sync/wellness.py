# traen/sync/wellness.py
"""Wellness ingestion: fetch, extract, persist.

Synchronous SQLAlchemy, scoped to one athlete by row-level security (no
athlete_id filter anywhere: tenancy is implicit).

Three layers:
  1. GarminWellnessFetcher      — thin endpoint wrapper, never raises
  2. extract_observations       — pure function, raw bundle → one observation per metric
  3. ingest_wellness_range      — orchestrator, calls 1+2 and upserts
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from typing import Any, Literal

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.db.errors import loggable_traceback
from traen.db.models import (
    METRIC_ATTRIBUTES,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.timezone import athlete_zone

logger = structlog.get_logger(__name__)

#: How far back an EXPLICIT deep repair (`traen sync --days N`, the dashboard's
#: `?days=`) may pull wellness. Wellness is the per-day-expensive sync axis (five
#: HTTP calls per day) and nothing served reads further back than this: the
#: `wellness` tool's largest window is 365 days, and the baselines it computes
#: need 28 days of context before that (393; the HRV persistence gate's 37-day
#: context loses its last two days on a maximal window, which is immaterial).
#: The activity listing stays unbounded — it is cheap, and history matters
#: there. The 2026-07 full-history backfills (`--days 3650`) are how 9 050
#: all-missing wellness rows per athlete came to exist from 2016, years before
#: either athlete owned a wellness wearable; this bound is why it cannot recur.
WELLNESS_MAX_PULL_DAYS = 400

#: "Worn, no signal" is the honest overnight-HRV status for a night the watch
#: missed. It is NOT honest for a device that has no HRV feature at all: one
#: athlete's overnight HRV read `missing_worn_no_signal` on 3 705 of 3 705 days.
#: Once the stored history shows at least this many NIGHTS the watch was worn
#: (device-tracked sleep observed) with no HRV summary, and no HRV observation
#: anywhere in the lookback, the source is not providing HRV and the day being
#: written is recorded `not_available_in_source` instead. Nights, because that
#: is the evidence that separates the cases: a capable watch reports
#: `lastNightAvg` from the first night it is worn, while resting HR comes from
#: DAYTIME wear — counting days would relabel an athlete who charges a capable
#: watch overnight, exactly when the coach should be asking for night wear.
#: Only the current write is relabelled — history stays as it was recorded —
#: and the first HRV observation ends it. Nights off the wrist neither count
#: nor reset: a night on the charger says nothing about what the device can
#: measure.
HRV_ABSENT_MIN_WORN_NIGHTS = 14
HRV_ABSENT_LOOKBACK_DAYS = 42

#: When a stored day is FINAL, so that a sync may skip it. Garmin keeps changing a
#: day after it ends: stress and Body Battery are whole-day aggregates the watch
#: uploads on its next phone sync, typically the next morning. A day's rows are
#: therefore final only once every one of them was written at least this long after
#: the athlete's local midnight that ended the day: noon the next day. The scheduled
#: syncs fetch yesterday at every run (the trailing edge), so yesterday's last run
#: (18:20 in Copenhagen) settles it. A day that a run reached only earlier (a 02:20
#: fetch, then an outage) stays not final, and the next run whose window holds it
#: fetches it again; the incremental window overlaps the last one by a day
#: (`SyncService.sync`). Before this, yesterday was final at the first run after
#: local midnight, and a mid-day partial followed by a missed day was final forever
#: (bug hunt BH-31).
WELLNESS_SETTLE_HOURS = 12

#: How far back the incremental wellness window reaches for a VENDOR GAP (an endpoint that
#: raised: a 429, a 5xx, a timeout, the Personal API's empty user summary). A gap day is never
#: final (`_final_days`), but it was fetched again only while the window still held it, which is
#: a day or two; after that it stayed a hole until an explicit `days` re-pull. Now the window opens
#: at the oldest day of the athlete's last this-many days that holds a gap
#: (:func:`oldest_vendor_gap`, read by ``SyncService.sync``), so every scheduled run fetches the
#: day again until an answer fills it. Fourteen: three runs a day give a gap some forty tries, which
#: rides out a Garmin outage or throttling of several days, and a day an endpoint fails on for good
#: is given up after two weeks. The reach costs only its days that are not final, five calls each,
#: in practice the gap days; a final day costs one read and no call. At most the thirteen days
#: before the window's own start, 65 calls on top of a run's usual ten. The explicit `days`
#: re-pull and the first-ever window do not use it: they already fetch everything they span.
WELLNESS_GAP_RETRY_DAYS = 14


Outcome = Literal["ok", "exception", "empty"]


@dataclass(frozen=True)
class RawEndpointResult:
    outcome: Outcome
    payload: Any | None = None


@dataclass(frozen=True)
class RawBundle:
    """Raw results for one day from all five endpoints."""

    user_summary: RawEndpointResult
    sleep_data: RawEndpointResult
    hrv_data: RawEndpointResult
    body_composition: RawEndpointResult
    endurance_score: RawEndpointResult


def extract_observations(
    obs_date: date,
    bundle: RawBundle,
) -> list[WellnessObservation]:
    """Map a raw-endpoint bundle to exactly one WellnessObservation row per metric.

    Pure function. No I/O. Always returns eleven rows — every `WellnessMetric`,
    in this deterministic order. `test_every_metric_has_an_extractor` pins the
    correspondence: `hrv_7day_avg` was an enum member, a tool option and an
    adverse-flag name for months with no extractor behind it, so zero rows were
    ever written (agent data pipeline audit §2.12).
    """
    includes_wellness_data = _read_includes_wellness_data(bundle.user_summary)
    extractors: list = [
        (WellnessMetric.OVERNIGHT_HRV, _extract_overnight_hrv, bundle.hrv_data),
        (WellnessMetric.HRV_7DAY_AVG, _extract_hrv_7day_avg, bundle.hrv_data),
        (WellnessMetric.RESTING_HR, _extract_resting_hr, bundle.user_summary),
        (WellnessMetric.SLEEP_DURATION, _extract_sleep_duration, bundle.sleep_data),
        (WellnessMetric.SLEEP_EFFICIENCY, _extract_sleep_efficiency, bundle.sleep_data),
        (WellnessMetric.SLEEP_SCORE, _extract_sleep_score, bundle.sleep_data),
        (WellnessMetric.STRESS_SCORE, _extract_stress_score, bundle.user_summary),
        (WellnessMetric.BODY_BATTERY_HIGH, _extract_body_battery_high, bundle.user_summary),
        (WellnessMetric.BODY_BATTERY_LOW, _extract_body_battery_low, bundle.user_summary),
        (WellnessMetric.WEIGHT, _extract_weight, bundle.body_composition),
        (WellnessMetric.ENDURANCE_SCORE, _extract_endurance_score, bundle.endurance_score),
    ]
    out: list[WellnessObservation] = []
    for metric, fn, raw in extractors:
        value, status, quality, observed_at, source_endpoint = fn(raw, includes_wellness_data)
        unit, source_kind, evidence_tier = METRIC_ATTRIBUTES[metric]
        out.append(
            WellnessObservation(
                date=obs_date,
                metric=metric,
                value=value,
                unit=unit,
                status=status,
                source_kind=source_kind,
                evidence_tier=evidence_tier,
                quality=quality,
                source_endpoint=source_endpoint,
                observed_at=observed_at,
            )
        )
    return out


def _read_includes_wellness_data(result: RawEndpointResult) -> bool | None:
    """Returns True/False if we can determine; None if the endpoint raised."""
    if result.outcome == "exception" or result.payload is None:
        return None
    if not isinstance(result.payload, dict):
        return None
    return bool(result.payload.get("includesWellnessData", True))


def _parse_garmin_ts(ts: str | int | None) -> datetime | None:
    if not ts and ts != 0:
        return None
    # Garmin uses two formats: ISO string "2026-04-06T14:13:04.318" and
    # millisecond epoch integer (e.g. sleepStartTimestampGMT in sleep_data).
    if isinstance(ts, (int, float)):
        try:
            from datetime import timezone as _tz

            return datetime.fromtimestamp(ts / 1000.0, tz=_tz.utc).replace(tzinfo=None)
        except (ValueError, OSError, OverflowError):
            return None
    try:
        return datetime.fromisoformat(ts).replace(tzinfo=None)
    except (TypeError, ValueError):
        return None


def _no_reading(includes_wellness_data: bool | None, endpoint: str):
    """The row for an endpoint that answered with nothing in it.

    "Worn, no signal", unless the day's own user summary says the day holds no wellness
    data at all (``includesWellnessData: false``): then the watch was not worn, and the
    night ending that morning falls inside the unworn calendar day. Sleep and HRV read
    "worn, no signal" on such days while resting HR, stress and Body Battery read "not
    worn", so half the published reason said the watch was worn and failed (bug hunt
    BH-56). A summary that raised (``None``) says nothing either way, and keeps "no signal".
    """
    if includes_wellness_data is False:
        return (
            None,
            WellnessStatus.MISSING_DEVICE_NOT_WORN,
            {"confidence": "low", "includes_wellness_data": False},
            None,
            endpoint,
        )
    return (None, WellnessStatus.MISSING_WORN_NO_SIGNAL, {"confidence": "low"}, None, endpoint)


def _extract_overnight_hrv(raw: RawEndpointResult, includes_wellness_data):
    endpoint = "get_hrv_data"
    if raw.outcome == "exception":
        return (None, WellnessStatus.MISSING_VENDOR_GAP, {"confidence": "low"}, None, endpoint)
    payload = raw.payload if isinstance(raw.payload, dict) else None
    summary = (payload or {}).get("hrvSummary")
    if not isinstance(summary, dict):
        return _no_reading(includes_wellness_data, endpoint)
    value = summary.get("lastNightAvg")
    if value is None:
        return _no_reading(includes_wellness_data, endpoint)

    # Nights backfilled into Garmin carry the summary and no `hrvReadings` key at all:
    # the count is unknown there, not zero. Read as 0, every such night was labelled a
    # "short overnight record" — 156 of one athlete's nights (bug hunt BH-88).
    readings = payload.get("hrvReadings")
    reading_count = len(readings) if isinstance(readings, list) else None
    quality: dict = {
        "hrv_reading_count": reading_count,
        "hrv_status": summary.get("status"),
    }
    notes: list[str] = []
    if reading_count is None:
        quality["confidence"] = "unknown"
    elif reading_count < 30:
        quality["confidence"] = "low"
        notes.append("HRV based on short overnight record (<30 readings)")
    else:
        quality["confidence"] = "high"
    if notes:
        quality["notes"] = notes

    observed_at = _parse_garmin_ts(summary.get("createTimeStamp"))
    return (float(value), WellnessStatus.OBSERVED, quality, observed_at, endpoint)


def _extract_hrv_7day_avg(raw: RawEndpointResult, includes_wellness_data):
    """Garmin's own rolling weekly HRV average (``hrvSummary.weeklyAvg``).

    The vendor's number — the "HRV status" figure the athlete sees on the
    watch — stored as CONTEXT beside the coach-grade signal, which stays the
    served ``hrv_trend`` (a 7-day ln-HRV trend against the athlete's own
    reference band, `traen.analytics.wellness_view`). The status vocabulary
    mirrors the overnight extractor for the shared cases: an endpoint that
    raised is a vendor gap, and no summary at all is the same "worn, no signal"
    hole the nightly value records. A summary that exists but carries no weekly
    average — the first nights of HRV status, before Garmin has a week to
    average — is ``NOT_AVAILABLE_IN_SOURCE``: the source answered, and said no.
    """
    endpoint = "get_hrv_data"
    if raw.outcome == "exception":
        return (None, WellnessStatus.MISSING_VENDOR_GAP, {"confidence": "low"}, None, endpoint)
    payload = raw.payload if isinstance(raw.payload, dict) else None
    summary = (payload or {}).get("hrvSummary")
    if not isinstance(summary, dict):
        return _no_reading(includes_wellness_data, endpoint)
    value = summary.get("weeklyAvg")
    if value is None:
        return (
            None,
            WellnessStatus.NOT_AVAILABLE_IN_SOURCE,
            {
                "confidence": "low",
                "hrv_status": summary.get("status"),
                "notes": [
                    "hrvSummary present without weeklyAvg: fewer than a week of worn nights, "
                    "or HRV status not yet established on this device"
                ],
            },
            None,
            endpoint,
        )
    quality: dict = {"confidence": "high", "hrv_status": summary.get("status")}
    observed_at = _parse_garmin_ts(summary.get("createTimeStamp"))
    return (float(value), WellnessStatus.OBSERVED, quality, observed_at, endpoint)


def _user_summary_extractor(field_name: str, *, sentinel_below: float | None = None):
    """Extract one ``get_user_summary`` field.

    ``sentinel_below``: Garmin encodes "not measured" for some summary fields as a
    NEGATIVE number rather than omitting them — ``averageStressLevel`` is ``-1``
    (and occasionally ``-2``) on a day the watch could not assess stress. Stored
    as an observed value, that sentinel sat in the stress baselines as a real
    reading (52 rows across two athletes, 2019–2026, minimum ``-2``). A value
    below the sentinel bound is recorded as ``MISSING_WORN_NO_SIGNAL``: the
    summary existed, the field did not carry a measurement.
    """
    def _inner(raw: RawEndpointResult, includes_wellness_data):
        endpoint = "get_user_summary"
        if raw.outcome == "exception":
            return (None, WellnessStatus.MISSING_VENDOR_GAP, {"confidence": "low"}, None, endpoint)
        payload = raw.payload if isinstance(raw.payload, dict) else None
        if payload is None:
            return (None, WellnessStatus.UNKNOWN_MISSING_REASON, {"confidence": "low"}, None, endpoint)

        if includes_wellness_data is False:
            return (
                None,
                WellnessStatus.MISSING_DEVICE_NOT_WORN,
                {"confidence": "low", "includes_wellness_data": False},
                None,
                endpoint,
            )

        raw_value = payload.get(field_name)
        if raw_value is None:
            return (
                None,
                WellnessStatus.MISSING_WORN_NO_SIGNAL,
                {"confidence": "low", "includes_wellness_data": True},
                None,
                endpoint,
            )
        if sentinel_below is not None and float(raw_value) < sentinel_below:
            return (
                None,
                WellnessStatus.MISSING_WORN_NO_SIGNAL,
                {
                    "confidence": "low",
                    "includes_wellness_data": True,
                    "notes": [f"{field_name} carried the vendor's not-measured sentinel ({raw_value})"],
                },
                None,
                endpoint,
            )

        observed_at = _parse_garmin_ts(payload.get("lastSyncTimestampGMT"))
        return (
            float(raw_value),
            WellnessStatus.OBSERVED,
            {"confidence": "high", "includes_wellness_data": True},
            observed_at,
            endpoint,
        )

    return _inner


_extract_resting_hr = _user_summary_extractor("restingHeartRate")
# Garmin reports -1 / -2 for "stress not assessed today"; a stress score is 0-100.
_extract_stress_score = _user_summary_extractor("averageStressLevel", sentinel_below=0)
_extract_body_battery_high = _user_summary_extractor("bodyBatteryHighestValue")
_extract_body_battery_low = _user_summary_extractor("bodyBatteryLowestValue")


def _sleep_quality_from_dto(dto: dict, sleep_time_seconds: float | None) -> dict:
    q: dict = {
        "sleep_window_confirmed": dto.get("sleepWindowConfirmed"),
        "sleep_from_device": dto.get("sleepFromDevice"),
        "retro": dto.get("retro"),
        "unmeasurable_seconds": dto.get("unmeasurableSleepSeconds"),
        "awake_count": dto.get("awakeCount"),
    }
    notes: list[str] = []
    is_low = False
    if dto.get("sleepWindowConfirmed") is False:
        is_low = True
        notes.append("sleep window not confirmed")
    if dto.get("sleepFromDevice") is False:
        is_low = True
        notes.append("sleep not from device")
    if (dto.get("unmeasurableSleepSeconds") or 0) > 600:
        is_low = True
        notes.append("unmeasurable sleep >10 min")
    if sleep_time_seconds is not None and sleep_time_seconds < 3 * 3600:
        is_low = True
        notes.append("sleep duration <3h")
    q["confidence"] = "low" if is_low else "high"
    if notes:
        q["notes"] = notes
    return q


def _sleep_bundle_precheck(raw: RawEndpointResult, includes_wellness_data):
    """Returns (dto_or_None, early_return_tuple_or_None)."""
    endpoint = "get_sleep_data"
    if raw.outcome == "exception":
        return None, (None, WellnessStatus.MISSING_VENDOR_GAP, {"confidence": "low"}, None, endpoint)
    payload = raw.payload if isinstance(raw.payload, dict) else None
    dto = (payload or {}).get("dailySleepDTO")
    if not isinstance(dto, dict):
        return None, _no_reading(includes_wellness_data, endpoint)
    return dto, None


def _extract_sleep_duration(raw: RawEndpointResult, includes_wellness_data):
    endpoint = "get_sleep_data"
    dto, early = _sleep_bundle_precheck(raw, includes_wellness_data)
    if early is not None:
        return early
    sleep_sec = dto.get("sleepTimeSeconds")
    if sleep_sec is None:
        return _no_reading(includes_wellness_data, endpoint)
    observed_at = _parse_garmin_ts(dto.get("sleepEndTimestampGMT"))
    return (
        float(sleep_sec) / 60.0,
        WellnessStatus.OBSERVED,
        _sleep_quality_from_dto(dto, float(sleep_sec)),
        observed_at,
        endpoint,
    )


def _extract_sleep_efficiency(raw: RawEndpointResult, includes_wellness_data):
    endpoint = "get_sleep_data"
    dto, early = _sleep_bundle_precheck(raw, includes_wellness_data)
    if early is not None:
        return early
    sleep_sec = dto.get("sleepTimeSeconds")
    if sleep_sec is None:
        return _no_reading(includes_wellness_data, endpoint)
    start_ts = _parse_garmin_ts(dto.get("sleepStartTimestampGMT"))
    end_ts = _parse_garmin_ts(dto.get("sleepEndTimestampGMT"))
    if start_ts is None or end_ts is None:
        return (None, WellnessStatus.MISSING_WORN_NO_SIGNAL, {"confidence": "low"}, None, endpoint)
    window_sec = (end_ts - start_ts).total_seconds()
    if window_sec <= 0:
        return (None, WellnessStatus.UNKNOWN_MISSING_REASON, {"confidence": "low"}, None, endpoint)
    efficiency = min(1.0, float(sleep_sec) / float(window_sec))
    return (
        efficiency,
        WellnessStatus.OBSERVED,
        _sleep_quality_from_dto(dto, float(sleep_sec)),
        end_ts,
        endpoint,
    )


def _extract_sleep_score(raw: RawEndpointResult, includes_wellness_data):
    endpoint = "get_sleep_data"
    dto, early = _sleep_bundle_precheck(raw, includes_wellness_data)
    if early is not None:
        return early
    scores = dto.get("sleepScores") or {}
    overall = scores.get("overall") if isinstance(scores, dict) else None
    value = overall.get("value") if isinstance(overall, dict) else None
    if value is None:
        if dto.get("sleepTimeSeconds") is None:  # no night recorded at all
            return _no_reading(includes_wellness_data, endpoint)
        return (None, WellnessStatus.MISSING_WORN_NO_SIGNAL, {"confidence": "low"}, None, endpoint)
    return (
        float(value),
        WellnessStatus.OBSERVED,
        _sleep_quality_from_dto(dto, dto.get("sleepTimeSeconds")),
        _parse_garmin_ts(dto.get("sleepEndTimestampGMT")),
        endpoint,
    )


def _extract_weight(raw: RawEndpointResult, includes_wellness_data):
    endpoint = "get_body_composition"
    if raw.outcome == "exception":
        return (None, WellnessStatus.MISSING_VENDOR_GAP, {"confidence": "low"}, None, endpoint)
    payload = raw.payload if isinstance(raw.payload, dict) else None
    if payload is None:
        return (None, WellnessStatus.UNKNOWN_MISSING_REASON, {"confidence": "low"}, None, endpoint)

    date_weight_list = payload.get("dateWeightList") or []
    total_average = payload.get("totalAverage") or {}
    total_weight_grams = total_average.get("weight") if isinstance(total_average, dict) else None

    if not date_weight_list and total_weight_grams is None:
        return (
            None,
            WellnessStatus.NOT_AVAILABLE_IN_SOURCE,
            {"confidence": "low", "has_paired_scale": False},
            None,
            endpoint,
        )
    if total_weight_grams is None:
        return (
            None,
            WellnessStatus.MISSING_WORN_NO_SIGNAL,
            {"confidence": "low", "has_paired_scale": True},
            None,
            endpoint,
        )

    return (
        float(total_weight_grams) / 1000.0,
        WellnessStatus.OBSERVED,
        {"confidence": "low", "has_paired_scale": True},
        None,
        endpoint,
    )


def _extract_endurance_score(raw: RawEndpointResult, includes_wellness_data):
    endpoint = "get_endurance_score"
    if raw.outcome == "exception":
        return (None, WellnessStatus.MISSING_VENDOR_GAP, {"confidence": "low"}, None, endpoint)
    payload = raw.payload if isinstance(raw.payload, dict) else None
    value = (payload or {}).get("overallScore")
    if value is None:
        return (None, WellnessStatus.NOT_AVAILABLE_IN_SOURCE, {"confidence": "low"}, None, endpoint)
    quality: dict = {"confidence": "high"}
    if payload.get("classification") is not None:
        quality["classification"] = payload["classification"]
    return (float(value), WellnessStatus.OBSERVED, quality, None, endpoint)


# ---------------------------------------------------------------------------
# GarminWellnessFetcher — never-raising wrapper
# ---------------------------------------------------------------------------


class GarminWellnessFetcher:
    """Thin wrapper around the five Garmin wellness endpoints.

    Every method returns a RawEndpointResult. Exceptions (not BaseException —
    Ctrl-C must abort the sync CLI, not be recorded as a vendor gap) are
    logged at WARNING with exc_info and folded into the result as
    outcome='exception' so the caller always gets a typed result rather
    than a raised exception.
    """

    def __init__(self, client) -> None:
        self._client = client

    def _wrap(self, fn, *args) -> RawEndpointResult:
        try:
            payload = fn(*args)
        except Exception as e:
            fn_name = getattr(fn, "__name__", repr(fn))
            logger.warning("Garmin wellness call %s failed", fn_name, exc_info=loggable_traceback(e))
            return RawEndpointResult(outcome="exception")
        return RawEndpointResult(outcome="ok", payload=payload)

    def fetch_user_summary(self, date_str: str) -> RawEndpointResult:
        return self._wrap(self._client.get_user_summary, date_str)

    def fetch_sleep_data(self, date_str: str) -> RawEndpointResult:
        return self._wrap(self._client.get_sleep_data, date_str)

    def fetch_hrv_data(self, date_str: str) -> RawEndpointResult:
        return self._wrap(self._client.get_hrv_data, date_str)

    def fetch_body_composition(self, date_str: str) -> RawEndpointResult:
        return self._wrap(self._client.get_body_composition, date_str, date_str)

    def fetch_endurance_score(self, date_str: str) -> RawEndpointResult:
        return self._wrap(self._client.get_endurance_score, date_str)

    def fetch_bundle(self, date_str: str) -> RawBundle:
        return RawBundle(
            user_summary=self.fetch_user_summary(date_str),
            sleep_data=self.fetch_sleep_data(date_str),
            hrv_data=self.fetch_hrv_data(date_str),
            body_composition=self.fetch_body_composition(date_str),
            endurance_score=self.fetch_endurance_score(date_str),
        )


# ---------------------------------------------------------------------------
# IngestStats + ingest_wellness_range orchestrator
# ---------------------------------------------------------------------------


@dataclass
class IngestStats:
    days_processed: int = 0
    observations_written: int = 0
    observations_observed: int = 0


def ingest_wellness_range(
    db: Session,
    fetcher: "GarminWellnessFetcher",
    start: date,
    end: date,
    *,
    refetch: bool = False,
    zone: tzinfo | None = None,
) -> IngestStats:
    """Fetch, extract, and upsert wellness observations for each day in [start, end].

    Loops each date, calls fetcher.fetch_bundle → extract_observations →
    _upsert_observation for each row → commit per day. Returns IngestStats, whose
    ``days_processed`` is the days actually fetched.

    Which days are fetched:

    - with ``refetch`` (the explicit re-pull: ``days`` on every surface), every one;
    - otherwise the trailing edge, ``end - 1`` and ``end``, always: the last two days
      are still mutable at Garmin (sleep/HRV land next morning; stress/body-battery are
      end-of-day aggregates), so a morning sync must not freeze "today" at its mid-day
      partials forever;
    - and every other day that is not FINAL (:func:`_final_days`): fewer than eleven
      rows, a vendor gap among them, or a row written before the day settled
      (`WELLNESS_SETTLE_HOURS`). A final day is skipped, so an interrupted sync resumes
      without re-fetching what it already holds (each day is committed atomically).

    Every row a fetch writes is stamped with the fetch's instant (``updated_at``), which
    is what the settle test reads; :func:`_upsert_observation` decides what may be
    overwritten. ``zone`` is the athlete's calendar (default ``athlete_zone()``): Garmin
    keys a day's rows by its calendar date, the athlete's local day, and the day settles
    on that calendar.
    """
    stats = IngestStats()
    total_days = (end - start).days + 1
    zone = zone or athlete_zone()
    edge = end - timedelta(days=1)
    final = set() if refetch else _final_days(db, start, edge - timedelta(days=1), zone)
    current = start
    while current <= end:
        date_str = current.isoformat()
        if current in final:
            current = current + timedelta(days=1)
            continue
        bundle = fetcher.fetch_bundle(date_str)
        written_at = datetime.now(timezone.utc)
        observations = extract_observations(current, bundle)
        _relabel_hrv_absence(db, current, observations)
        stored = {
            row.metric: row
            for row in db.execute(select(WellnessObservation).where(WellnessObservation.date == current)).scalars()
        }

        for obs in observations:
            _upsert_observation(db, obs, stored.get(obs.metric), written_at=written_at)
            stats.observations_written += 1
            if obs.status == WellnessStatus.OBSERVED:
                stats.observations_observed += 1

        db.commit()
        stats.days_processed += 1
        print(f"\r     Wellness {stats.days_processed}/{total_days} days ...", end="", flush=True, file=sys.stderr)
        current = current + timedelta(days=1)

    if stats.days_processed:
        print(file=sys.stderr)
    return stats


def _settles_at(day: date, zone: tzinfo) -> datetime:
    """The naive-UTC instant from which a fetch of ``day`` is final: the athlete's local
    midnight that ends the day, plus `WELLNESS_SETTLE_HOURS` of real time."""
    ended = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone).astimezone(timezone.utc)
    return (ended + timedelta(hours=WELLNESS_SETTLE_HOURS)).replace(tzinfo=None)


def _final_days(db: Session, start: date, last: date, zone: tzinfo) -> set[date]:
    """The days in ``[start, last]`` a sync may skip: all eleven rows stored, none a vendor
    gap, and every one written at or after the day settled (:func:`_settles_at`).

    A vendor gap is never final: the endpoint raised, and the day was not fetched. Before
    this any stored day was skipped, whatever its rows said, so a day Garmin rate-limited
    stayed eleven holes for good, and an explicit re-pull fetched two days of the window it
    was asked for (bug hunt BH-30). How long a scheduled run keeps reaching back for one:
    `WELLNESS_GAP_RETRY_DAYS`. One read over the window; ``updated_at`` comes back as
    naive UTC, the form :func:`_settles_at` returns.
    """
    if last < start:
        return set()
    rows = db.execute(
        select(WellnessObservation.date, WellnessObservation.status, WellnessObservation.updated_at).where(
            WellnessObservation.date >= start, WellnessObservation.date <= last
        )
    ).all()
    held: dict[date, list[tuple[WellnessStatus, datetime]]] = {}
    for day, status, written in rows:
        held.setdefault(day, []).append((status, written))
    return {
        day
        for day, day_rows in held.items()
        if len(day_rows) >= len(WellnessMetric)
        and all(status != WellnessStatus.MISSING_VENDOR_GAP for status, _ in day_rows)
        and min(written for _, written in day_rows) >= _settles_at(day, zone)
    }


def oldest_vendor_gap(db: Session, today: date) -> date | None:
    """The oldest day at most `WELLNESS_GAP_RETRY_DAYS` before ``today`` (the athlete's) that
    holds a vendor gap, or None: where the incremental wellness window opens when it is older
    than the window's own start (the constant says why). One read."""
    return db.execute(
        select(func.min(WellnessObservation.date)).where(
            WellnessObservation.date >= today - timedelta(days=WELLNESS_GAP_RETRY_DAYS),
            WellnessObservation.status == WellnessStatus.MISSING_VENDOR_GAP,
        )
    ).scalar_one()


_HRV_ENDPOINT_METRICS = (WellnessMetric.OVERNIGHT_HRV, WellnessMetric.HRV_7DAY_AVG)


def _hrv_absence_established(db: Session, obs_date: date) -> int | None:
    """Worn-night count when the stored history proves the source provides no HRV.

    Reads the `HRV_ABSENT_LOOKBACK_DAYS` before ``obs_date`` — never the day
    itself, which is the one being written. Returns None (leave the extracted
    status alone) when any HRV observation exists in the lookback, or when
    fewer than `HRV_ABSENT_MIN_WORN_NIGHTS` worn nights lack one.

    A worn night is the sleep row: `sleep_duration` observed with
    ``quality.sleep_from_device`` not False means the watch was on the wrist
    while the athlete slept — the same night the HRV row on that date is
    about, since Garmin keys both by the morning's calendar date. Resting HR
    is the wrong proxy: Garmin computes it from daytime wear, so an athlete
    who charges an HRV-capable watch overnight would read "worn, no HRV" on
    every day and be relabelled as owning a device that cannot measure it,
    when the honest hole — and the coach's ask for night wear — should stand.
    """
    lo = obs_date - timedelta(days=HRV_ABSENT_LOOKBACK_DAYS)
    rows = db.execute(
        select(
            WellnessObservation.date,
            WellnessObservation.metric,
            WellnessObservation.status,
            WellnessObservation.quality,
        ).where(
            WellnessObservation.date >= lo,
            WellnessObservation.date < obs_date,
            WellnessObservation.metric.in_([WellnessMetric.OVERNIGHT_HRV, WellnessMetric.SLEEP_DURATION]),
        )
    ).all()
    hrv_status = {d: s for d, m, s, _ in rows if m == WellnessMetric.OVERNIGHT_HRV}
    if WellnessStatus.OBSERVED in hrv_status.values():
        return None
    absent = (WellnessStatus.MISSING_WORN_NO_SIGNAL, WellnessStatus.NOT_AVAILABLE_IN_SOURCE)
    worn_nights_without_hrv = {
        d
        for d, m, s, q in rows
        if m == WellnessMetric.SLEEP_DURATION
        and s == WellnessStatus.OBSERVED
        and (q or {}).get("sleep_from_device") is not False
        and hrv_status.get(d) in absent
    }
    if len(worn_nights_without_hrv) < HRV_ABSENT_MIN_WORN_NIGHTS:
        return None
    return len(worn_nights_without_hrv)


def _relabel_hrv_absence(db: Session, obs_date: date, observations: list[WellnessObservation]) -> None:
    """Rewrite the day's HRV-endpoint holes to ``not_available_in_source`` when
    the stored history proves the device produces no HRV (see
    `HRV_ABSENT_MIN_WORN_NIGHTS`). In place, on the rows about to be written; a
    day the endpoint raised keeps its vendor-gap status, and a day Garmin
    answered with a summary is never a candidate. The lookback query runs only
    when there is a hole to relabel, so an athlete whose watch reports HRV pays
    nothing for it on an ordinary night.
    """
    holes = [
        o
        for o in observations
        if o.metric in _HRV_ENDPOINT_METRICS and o.status == WellnessStatus.MISSING_WORN_NO_SIGNAL
    ]
    if not holes:
        return
    worn_nights = _hrv_absence_established(db, obs_date)
    if worn_nights is None:
        return
    for obs in holes:
        obs.status = WellnessStatus.NOT_AVAILABLE_IN_SOURCE
        obs.quality = {
            **(obs.quality or {}),
            "hrv_absent_worn_nights": worn_nights,
            "notes": [
                f"no HRV summary on {worn_nights} worn nights in the last {HRV_ABSENT_LOOKBACK_DAYS} days — "
                "the source provides no HRV"
            ],
        }


def _upsert_observation(
    db: Session,
    obs: WellnessObservation,
    existing: WellnessObservation | None,
    *,
    written_at: datetime,
) -> None:
    """Write one fetched observation over ``existing``, the stored row for its (date, metric).

    - No row yet: insert it, whatever it says. A vendor gap included, so the hole is
      visible, and the day is not final until a later answer fills it.
    - An observation replaces the row.
    - A vendor gap (the endpoint raised: a 429, a 5xx, a timeout) writes nothing. A
      transient error on the trailing-edge re-fetch replaced the day's observed values with
      holes, and no later run fetched the day again (bug hunt BH-29).
    - Any other hole (not worn, no signal, not available, unknown reason) replaces a hole,
      never a reading: an answer with nothing in it is no evidence against what the source
      measured earlier. A row stored as observed at a value no extractor accepts today (the
      legacy stress rows at Garmin's -1/-2 "not measured" sentinel, BH-36) is not a reading,
      so a re-fetch still corrects it.

    A write stamps ``updated_at`` with ``written_at``, the fetch's instant on the process
    clock, which is the clock :func:`_final_days` compares it on. A row kept as it was keeps
    its stamp, so a day whose re-fetch failed stays not final. Select-then-update keeps the
    unique constraint as a backstop rather than relying on dialect-specific ON CONFLICT.
    """
    if existing is None:
        obs.updated_at = written_at
        db.add(obs)
        return
    if obs.status == WellnessStatus.MISSING_VENDOR_GAP:
        return
    is_reading = existing.status == WellnessStatus.OBSERVED and existing.value is not None and existing.value >= 0
    if obs.status != WellnessStatus.OBSERVED and is_reading:
        return

    existing.value = obs.value
    existing.status = obs.status
    existing.source_kind = obs.source_kind
    existing.evidence_tier = obs.evidence_tier
    existing.quality = obs.quality
    existing.source_endpoint = obs.source_endpoint
    existing.observed_at = obs.observed_at
    existing.unit = obs.unit
    existing.updated_at = written_at
