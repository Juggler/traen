"""One read pass over the database for the athlete overview.

Everything the sections render is fetched here, once, inside the caller's
athlete scope — the composers in the ``sections_*`` modules are pure functions
of the result, so the renderer can try several depths against the same data
without touching the database again.

What is read — measured data and what the system derives from it:

- the activity mirror (``activity_results``, the peak efforts behind the
  duration curves), the wellness mirror, the sync log;
- the threshold state ONLY through the selection pipeline
  (``get_threshold_state``, candidates included) — never the candidate table —
  and the zone sets the plan's session targets are served in
  (``zones_view.get_current_training_zones``: the names a target uses and their
  bounds), never the pipeline's own zone schemas.

What never is, by design: the declared profile, availability, commitments, goals
and season blocks (``plan_macro``); the plan's weeks and sessions; the
athlete's own words — check-in answers, comments, post-session reports, RPE and
notes, injury records; and the cost ledger. The overview describes what was
measured, not what was declared, planned or said about it.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session, load_only

from traen.analytics.activity_clock import stated_start_time, untimed
from traen.analytics.duration_curve import DurationCurveResult, get_duration_curve
from traen.analytics.sync_health import SyncHealth, check_sync_health
from traen.analytics.threshold_state.models import AnchorId, ThresholdStateResult
from traen.analytics.threshold_state.service import get_threshold_state
from traen.analytics.threshold_state.status import AnchorStanding, anchor_statuses
from traen.analytics.threshold_state.view import ServedZoneSystem, served_zone_systems
from traen.analytics.wellness_view import is_partial_day, wellness_reading
from traen.analytics.zones_view import (
    TransformAnchor,
    get_current_training_zones,
    normalise_as_of,
    transform_anchors,
)
from traen.db.context import current_athlete_id
from traen.db.identity import Athlete
from traen.db.models import (
    ActivityResult,
    PeakEffort,
    RawActivity,
    SyncRun,
    WellnessObservation,
    WellnessStatus,
)
from traen.enums import SportType
from traen.timezone import athlete_day, athlete_today, athlete_zone, zone_label

#: The activity columns the overview reads. The heavy per-activity blobs (laps,
#: interval analysis, weather, Garmin's zone tables) stay unloaded: 2 000+ rows of
#: them would cost seconds and add nothing the summaries print. The athlete's own
#: ratings and notes (``rpe``, ``feel``, ``workout_rpe``, ``athlete_notes``) are
#: deliberately not among them.
ACTIVITY_COLUMNS = (
    ActivityResult.id,
    ActivityResult.raw_activity_id,
    ActivityResult.sport_type,
    ActivityResult.title,
    ActivityResult.started_at,
    ActivityResult.duration_minutes,
    ActivityResult.moving_duration_s,
    ActivityResult.distance_km,
    ActivityResult.avg_hr,
    ActivityResult.max_hr,
    ActivityResult.hr_source,
    ActivityResult.avg_power,
    ActivityResult.weighted_power,
    ActivityResult.max_power_activity,
    ActivityResult.load_score,
    ActivityResult.load_basis,
    ActivityResult.intensity_ratio,
    ActivityResult.zone_distribution,
    ActivityResult.power_zone_distribution,
    ActivityResult.hr_pace_decoupling,
    ActivityResult.strength_sets,
    ActivityResult.peak_power_5s,
    ActivityResult.peak_power_1min,
    ActivityResult.peak_power_5min,
    ActivityResult.peak_power_20min,
    ActivityResult.session_intent,
    ActivityResult.interval_summary,
    ActivityResult.generated_by,
    ActivityResult.data_tier,
    ActivityResult.aerobic_te,
    ActivityResult.anaerobic_te,
    ActivityResult.vo2max,
    ActivityResult.elevation_gain_m,
    ActivityResult.avg_cadence,
    ActivityResult.avg_grade_adjusted_speed_ms,
    ActivityResult.intensity_histogram,
    ActivityResult.max_speed_ms,
    ActivityResult.anomalies,
)

#: The run peak efforts the key-session list reads: a run's fastest 1 km and 3 km.
RUN_PEAK_DISTANCES = (1000.0, 3000.0)


class CurveWindow(BaseModel):
    """One window of the duration curves: a label and its athlete-local days."""

    label: str
    start: dt.date
    end: dt.date


class OverviewData(BaseModel):
    """Everything the overview renders, read once. Internal to the overview."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    subject: str | None
    today: dt.date
    now_local: dt.datetime
    zone_name: str
    activities: list[Any]  # ActivityResult, ACTIVITY_COLUMNS loaded, oldest first
    #: raw ids of the sessions logged on the dashboard or with log_activity (provider "manual").
    manual_raw_ids: set[Any]
    #: raw ids of the sessions imported from the athlete's own pre-device log
    #: (``traen import-activities``: provider "manual", source "import") — a duration each and
    #: a distance where one was logged, no recording behind them.
    imported_raw_ids: set[Any]
    #: raw ids of the hand-logged and imported sessions given no clock time (``activity_clock.untimed``):
    #: stored at local noon as a placeholder, so they have no start or end on the clock.
    untimed_raw_ids: set[Any]
    #: raw activity id -> the source's own activity type (Garmin ``activityType.typeKey``:
    #: virtual_ride, treadmill_running, open_water_swimming …); absent for hand-logged rows.
    source_types: dict[Any, str]
    #: raw ids of activities the source itself marks as typed in by hand (Garmin Connect
    #: ``manualActivity``: a duration and a distance, no device recording behind them).
    source_manual_ids: set[Any]
    #: raw ids of activities the source's event type marks as a race.
    source_race_ids: set[Any]
    #: raw activity id -> its ``activity_key`` (``RawActivity.provider_activity_id``): the durable
    #: handle every activity tool takes, so a row the brief prints leads to ``test_review``.
    activity_keys: dict[Any, str]
    #: activity id -> {distance m: best time s} for each run's fastest 1 km and 3 km.
    run_peaks: dict[Any, dict[float, float]]
    #: (day, metric, value) for every reading (``wellness_view.wellness_reading``) but the day
    #: so far (``wellness_view.is_partial_day``): what every mean and table reads.
    wellness: list[tuple[dt.date, str, float]]
    #: (metric, recorded reason, days, first day) for every fetched day without a value.
    wellness_unobserved: list[tuple[str, str, int, dt.date]]
    #: Every candidate on record, stale and superseded ones too (``threshold_evidence_rows``).
    #: What each anchor stands at is ``anchor_status``, never a selection read off this.
    threshold_history: ThresholdStateResult | None
    #: The zone systems session targets are served in today, one per target anchor
    #: (``ftp``, ``lthr_bike``, ``threshold_pace``, ``lthr_run``, ``css``), each with the
    #: anchor that sets its zones where the pipeline stands behind one — the read
    #: ``thresholds`` publishes too (``threshold_state.view.served_zone_systems``).
    served_zones: list[ServedZoneSystem]
    load_anchors: dict[str, TransformAnchor]
    #: Every anchor's one status today (``threshold_state.status``): the word ``thresholds``,
    #: ``training_load``, ``plan_audit`` and ``training_forecast`` state it in too.
    anchor_status: dict[AnchorId, AnchorStanding]
    curve_windows: list[CurveWindow]
    #: (sport, window label) -> that window's curve; empty when the caller composes no
    #: ``performance`` section, the one section that prints them (:func:`collect`).
    curves: dict[tuple[str, str], DurationCurveResult | None]
    sync_health: SyncHealth | None
    last_sync_completed: dt.datetime | None
    last_sync_window_end: dt.date | None


def curve_windows(today: dt.date, first_day: dt.date | None) -> list[CurveWindow]:
    """Calendar years from the first activity's year, then the recent windows."""
    windows: list[CurveWindow] = []
    if first_day is not None:
        for year in range(first_day.year, today.year + 1):
            end = min(dt.date(year, 12, 31), today)
            label = str(year) if year < today.year else f"{year} YTD"
            windows.append(CurveWindow(label=label, start=dt.date(year, 1, 1), end=end))
    windows.append(CurveWindow(label="last 90 d", start=today - dt.timedelta(days=89), end=today))
    windows.append(CurveWindow(label="last 28 d", start=today - dt.timedelta(days=27), end=today))
    return windows


def _threshold_history(session: Session) -> ThresholdStateResult:
    """Every candidate on record, stale and superseded ones too (the ten newest an anchor, the
    service's most): the evidence list the brief prints. Its SELECTION is not the one any consumer gets — stale
    candidates admitted change what is selected, not only what is listed — so what an anchor
    stands at today is read from ``anchor_statuses`` alone (the toolkit evaluation's item 9;
    the current read that once sat beside this one had no reader left)."""
    return get_threshold_state(
        sports=None,
        anchor_ids=None,
        anchor_families=None,
        as_of=normalise_as_of(None),
        include_candidates=True,
        max_candidates_per_anchor=10,
        include_stale_candidates=True,
        session=session,
        include_execution_flags=False,
    )


def collect(session: Session, *, subject: str | None = None, curves: bool = True) -> OverviewData:
    """Read everything the overview needs for the athlete in scope. ``curves=False`` leaves out
    the duration curves, two reads a calendar year, which only the ``performance`` section
    prints: a caller that composes no such section passes it."""
    zone = athlete_zone()
    today = athlete_today(zone)
    athlete = session.get(Athlete, current_athlete_id())

    activities = list(
        session.execute(
            select(ActivityResult)
            .options(load_only(*ACTIVITY_COLUMNS))
            .order_by(ActivityResult.started_at, ActivityResult.id)
        ).scalars()
    )
    manual_raw_ids: set[Any] = set()
    imported_raw_ids: set[Any] = set()
    untimed_raw_ids: set[Any] = set()
    activity_keys: dict[Any, str] = {}
    for raw_id, key, source, start_time in session.execute(
        select(RawActivity.id, RawActivity.provider_activity_id, RawActivity.raw_data["source"].as_string(),
               stated_start_time()).where(RawActivity.provider == "manual")
    ):
        activity_keys[raw_id] = key
        (imported_raw_ids if source == "import" else manual_raw_ids).add(raw_id)
        if untimed("manual", start_time):
            untimed_raw_ids.add(raw_id)
    source_types: dict[Any, str] = {}
    source_manual_ids: set[Any] = set()
    source_race_ids: set[Any] = set()
    for raw_id, key, type_key, manual, event in session.execute(
        select(
            RawActivity.id,
            RawActivity.provider_activity_id,
            RawActivity.raw_data["activityType"]["typeKey"].as_string(),
            RawActivity.raw_data["manualActivity"].as_string(),
            RawActivity.raw_data["eventType"]["typeKey"].as_string(),
        ).where(RawActivity.provider != "manual")
    ):
        activity_keys[raw_id] = key
        if type_key:
            source_types[raw_id] = type_key
        if manual == "true":
            source_manual_ids.add(raw_id)
        if event == "race":
            source_race_ids.add(raw_id)
    # Every stored row as every wellness read takes it (`wellness_view.wellness_reading`):
    # a value below zero is no reading, whatever status it was stored under. Those are the
    # legacy stress rows at Garmin's -1/-2 "not measured" sentinel, stored as observed until
    # repair R4 rewrites them; this read served them as stress readings in the daily table,
    # the monthly means and the (since retired) handoffs' 7-day and weekly means (bug hunt
    # BH-36). Such a
    # row counts among the unobserved under the status the extractor records for it now.
    readings = [
        wellness_reading(*row)
        for row in session.execute(
            select(
                WellnessObservation.date, WellnessObservation.metric, WellnessObservation.status,
                WellnessObservation.value,
            )
        )
    ]
    # And the day still running is not a day: Garmin takes stress and Body Battery low over
    # the athlete's whole calendar day, so today's are the day so far, and in a 7-day,
    # weekly or monthly mean they read as a day of their own, low every morning (BH-35).
    # No table prints them since the daily table dropped both (D234), so they are left out
    # (`wellness_view.is_partial_day`).
    wellness: list[tuple[dt.date, str, float]] = []
    unobserved: dict[tuple[str, str], tuple[int, dt.date]] = {}
    for r in readings:
        if r.status != WellnessStatus.OBSERVED:
            key = (r.metric.value, r.status.value)
            days, first = unobserved.get(key, (0, r.date))
            unobserved[key] = (days + 1, min(first, r.date))
        elif r.value is not None and not is_partial_day(r.metric, r.date, today):
            wellness.append((r.date, r.metric.value, float(r.value)))
    wellness_unobserved = [
        (metric, status, days, first) for (metric, status), (days, first) in sorted(unobserved.items())
    ]

    run_peaks: dict[Any, dict[float, float]] = {}
    for activity_id, distance, seconds in session.execute(
        select(PeakEffort.activity_result_id, PeakEffort.distance_meters, PeakEffort.value).where(
            PeakEffort.sport_type == SportType.RUN,
            PeakEffort.effort_type == "pace",
            PeakEffort.distance_meters.in_(RUN_PEAK_DISTANCES),
        )
    ):
        run_peaks.setdefault(activity_id, {})[float(distance)] = float(seconds)

    first_day = athlete_day(activities[0].started_at, zone) if activities else None
    windows = curve_windows(today, first_day)
    by_window: dict[tuple[str, str], DurationCurveResult | None] = {}
    for sport in ("bike", "run") if curves else ():
        for window in windows:
            by_window[(sport, window.label)] = get_duration_curve(
                session, sport=sport, lookback_weeks=None, start=window.start, end=window.end
            )

    last_window_end, last_completed = session.execute(
        select(func.max(SyncRun.window_end), func.max(SyncRun.completed_at))
    ).one()

    now_local = dt.datetime.now(dt.timezone.utc).astimezone(zone)
    stored_zone = athlete.timezone if athlete is not None and athlete.timezone else None
    offset = now_local.strftime("%z")
    zone_name = stored_zone or f"{zone_label(zone)} (process zone)"
    return OverviewData(
        subject=subject,
        today=today,
        now_local=now_local,
        zone_name=f"{zone_name}, UTC{offset[:3]}:{offset[3:]}" if offset else zone_name,
        activities=activities,
        manual_raw_ids=manual_raw_ids,
        imported_raw_ids=imported_raw_ids,
        untimed_raw_ids=untimed_raw_ids,
        source_types=source_types,
        source_manual_ids=source_manual_ids,
        source_race_ids=source_race_ids,
        activity_keys=activity_keys,
        run_peaks=run_peaks,
        wellness=wellness,
        wellness_unobserved=wellness_unobserved,
        threshold_history=_threshold_history(session),
        served_zones=served_zone_systems(get_current_training_zones(session), ("bike", "run", "swim")),
        # What the load model scores the next session against, and the zone tables show: the
        # pipeline's anchors now (today's own test included, E-S185), with stale evidence
        # admitted where none is current.
        load_anchors=transform_anchors(session),
        anchor_status=anchor_statuses(session, as_of=normalise_as_of(None)),
        curve_windows=windows,
        curves=by_window,
        sync_health=check_sync_health(session, as_of=today),
        last_sync_completed=last_completed,
        last_sync_window_end=last_window_end,
    )
