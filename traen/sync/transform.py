"""One raw row's transform: delete what the raw carried before, derive its ``TransformerResult`` in
memory, and write the result row and its children.

:meth:`traen.sync.service.SyncService._transform_raw` runs them in that order, inside the caller's
savepoint and under the raw row's lock (``SyncService._lock_raw``): :func:`delete_results_for_raw`,
:func:`derive_with_fit`, :func:`write_result`. The retransform dry run reads what
:func:`derive_with_fit` derives, through ``SyncService.derive``, and persists nothing, so the two can
never derive differently. :func:`swim_clock` is a recorded swim's clock as its load reads it, which
the supersession steps (``supersede``, ``session_reports``) judge a recording's span by.
"""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from traen.db.models import (
    ATHLETE_FLAGGED,
    ActivityResult,
    ActivitySplit,
    ActivityStream,
    PeakEffort,
    RawActivity,
)
from traen.enums import SportType
from traen.hr_quality.detector import detect
from traen.hr_quality.series import series_from_fit
from traen.hr_quality.service import layer_input, record_findings
from traen.schemas.streams import encode_stream
from traen.sync.activity_flags import flagged
from traen.transformers.base import RICH_FIELDS, TransformerResult
from traen.transformers.fit_parser import parse_fit
from traen.transformers.garmin import GarminTransformer
from traen.transformers.manual import ManualTransformer


class FitParseError(ValueError):
    """Stored FIT bytes are invalid and must be downloaded again."""


def delete_results_for_raw(db: Session, raw_id) -> bool:
    """Delete every result this raw currently carries, children first (the
    child FKs are non-nullable with no cascade), and say whether there was one.
    By RAW id, on purpose: a result id read before a lock wait names a row a
    concurrent transform may already have replaced, while the raw id names
    whatever is there now."""
    existing_ids = (
        db.execute(select(ActivityResult.id).where(ActivityResult.raw_activity_id == raw_id))
        .scalars()
        .all()
    )
    if not existing_ids:
        return False
    db.execute(delete(ActivitySplit).where(ActivitySplit.activity_result_id.in_(existing_ids)))
    db.execute(delete(PeakEffort).where(PeakEffort.activity_result_id.in_(existing_ids)))
    db.execute(delete(ActivityStream).where(ActivityStream.activity_result_id.in_(existing_ids)))
    db.execute(delete(ActivityResult).where(ActivityResult.id.in_(existing_ids)))
    return True


def derive_with_fit(
    db: Session,
    raw: RawActivity,
    athlete_metrics: dict,
    zone_sets,
    *,
    transformer: GarminTransformer,
    manual_transformer: ManualTransformer,
) -> tuple[TransformerResult | None, object]:
    """:meth:`SyncService.derive`, and the parsed FIT it read (None without one), which the detector reads after it."""
    if raw.provider == "manual":
        if raw.superseded_by is not None:
            return None, None
        # No anchors: a self-report's load reads none, a swim's included.
        return manual_transformer.transform(raw.raw_data), None
    fit_data = None
    if raw.fit_data:
        try:
            fit_data = parse_fit(raw.fit_data)
        except ValueError as exc:
            raise FitParseError(str(exc)) from exc
    # The recording's standing heart-rate corrections (WP47): every transform reads them here, a sync's, a
    # retransform's and the dry run's alike, so none can drop one. None without a correction.
    hr_layer = layer_input(db, raw) if fit_data is not None else None
    tr = transformer.transform(
        raw.raw_data,
        athlete_metrics,
        fit_data,
        zone_sets=zone_sets,
        detail_data=raw.detail_data,
        weather_data=raw.weather_data,
        hr_layer=hr_layer,
    )
    return tr, fit_data


def swim_clock(activity: ActivityResult, raw: RawActivity | None) -> float | None:
    """A recorded swim's clock in minutes, as its load reads it; None for every other sport,
    which supersession judges on the timer alone."""
    if activity.sport_type != SportType.SWIM or raw is None:
        return None
    from traen.transformers.garmin import recorded_swim_minutes

    return recorded_swim_minutes(raw.raw_data, raw.detail_data)


def write_result(db: Session, raw: RawActivity, tr: TransformerResult, fit_data) -> ActivityResult:
    """Write one raw's derived result: the row, its heart-rate findings, its stream, splits and peak efforts."""
    activity = _result_row(raw, tr, _anomalies(db, raw, tr))
    db.add(activity)
    db.flush()

    _record_hr_findings(db, raw, tr, fit_data)
    _add_stream(db, activity, tr)
    _add_splits(db, activity, tr)
    _add_peak_efforts(db, activity, tr)
    return activity


def _anomalies(db: Session, raw: RawActivity, tr: TransformerResult) -> list | None:
    """The transformer's anomalies, and the athlete's flag when the recording carries one."""
    # The athlete's flag on a glitched recording (`ActivityFlag`): read here, under
    # the raw's lock, because every transform passes this line, a sync's, a
    # retransform's and a manual write's alike, so none can drop the anomaly.
    anomalies = tr.anomalies
    if flagged(db, raw):
        anomalies = [*(anomalies or []), ATHLETE_FLAGGED]
    return anomalies


def _result_row(raw: RawActivity, tr: TransformerResult, anomalies: list | None) -> ActivityResult:
    """The result row, every column from the transformer's result."""
    return ActivityResult(
        raw_activity_id=raw.id,
        sport_type=tr.sport_type,
        title=tr.title,
        started_at=tr.started_at,
        duration_minutes=tr.duration_minutes,
        distance_km=tr.distance_km,
        avg_hr=tr.avg_hr,
        max_hr=tr.max_hr,
        avg_power=tr.avg_power,
        weighted_power=tr.weighted_power,
        avg_pace=tr.avg_pace,
        load_score=tr.load_score,
        intensity_ratio=tr.intensity_ratio,
        zone_distribution=tr.zone_distribution,
        power_zone_distribution=tr.power_zone_distribution,
        hr_pace_decoupling=tr.hr_pace_decoupling,
        hr_source=tr.hr_source,
        conditions=tr.conditions,
        anomalies=anomalies,
        peak_power_5s=tr.peak_power_5s,
        peak_power_1min=tr.peak_power_1min,
        peak_power_5min=tr.peak_power_5min,
        peak_power_20min=tr.peak_power_20min,
        session_intent=tr.session_intent,
        interval_analysis=tr.interval_analysis,
        interval_summary=tr.interval_summary,
        intensity_histogram=tr.intensity_histogram,
        rpe=tr.rpe,
        athlete_notes=tr.athlete_notes,
        strength_sets=tr.strength_sets,
        # Manual raws carry the reporting surface ("mcp" / "dashboard");
        # Garmin rows stay "sync".
        generated_by="sync" if raw.provider == "garmin" else raw.generated_by,
        data_tier=tr.data_tier,
        load_basis=tr.load_basis,
        hr_load_score=tr.hr_load_score,
        hr_load_model=tr.hr_load_model,
        hr_layer=tr.hr_layer,
        **{name: getattr(tr, name) for name in RICH_FIELDS},
    )


def _record_hr_findings(db: Session, raw: RawActivity, tr: TransformerResult, fit_data) -> None:
    """The heart-rate detector's findings over the device's own reading (WP47)."""
    # The heart-rate detector (WP47) over the device's own reading: its findings are kept once each,
    # so a retransform writes nothing new. It raises findings only; nothing here applies a correction.
    if fit_data is not None:
        record_findings(db, raw, detect(series_from_fit(fit_data, tr.sport_type)))


def _add_stream(db: Session, activity: ActivityResult, tr: TransformerResult) -> None:
    """The downsampled stream, captured while the FIT is in hand."""
    # Downsampled stream — captured while the FIT is in hand.
    if tr.stream_payload is not None and tr.stream_start is not None:
        db.add(
            ActivityStream(
                activity_result_id=activity.id,
                step_s=tr.stream_payload.step_s,
                start_ts=tr.stream_start,
                payload=encode_stream(tr.stream_payload),
            )
        )


def _add_splits(db: Session, activity: ActivityResult, tr: TransformerResult) -> None:
    """The result's splits, one row per lap or length the transformer found."""
    # Save splits
    for split in tr.splits:
        db_split = ActivitySplit(
            activity_result_id=activity.id,
            split_order=split.split_order,
            duration_seconds=split.duration_seconds,
            distance_meters=split.distance_meters,
            avg_hr=split.avg_hr,
            max_hr=split.max_hr,
            avg_power=split.avg_power,
            avg_cadence=split.avg_cadence,
            avg_pace=split.avg_pace,
            elevation_gain_m=split.elevation_gain_m,
            split_type=split.split_type,
            lap_trigger=split.lap_trigger,
            max_power=split.max_power,
            zone_hr=split.zone_hr,
            zone_power=split.zone_power,
            dominant_zone=split.dominant_zone,
            stream_offset_s=split.stream_offset_s,
            elevation_loss_m=split.elevation_loss_m,
            avg_gct_ms=split.avg_gct_ms,
            avg_vertical_oscillation_cm=split.avg_vertical_oscillation_cm,
            avg_stride_length_cm=split.avg_stride_length_cm,
            max_cadence=split.max_cadence,
            normalized_power=split.normalized_power,
            stroke_count=split.stroke_count,
            swim_stroke=split.swim_stroke,
        )
        db.add(db_split)


def _add_peak_efforts(db: Session, activity: ActivityResult, tr: TransformerResult) -> None:
    """The result's peak efforts, with no offset where no stream was scanned."""
    # Save peak efforts. `start_offset_s` is absent for any transformer path
    # that had no stream to scan (a summary-only sync, a manual log), and
    # absent must stay NULL: 0 is a real offset meaning "started immediately",
    # and a reader must be able to tell unknown prior work from fresh.
    for pe in tr.peak_efforts:
        effort = PeakEffort(
            activity_result_id=activity.id,
            sport_type=tr.sport_type,
            effort_type=pe["effort_type"],
            duration_seconds=pe.get("duration_seconds"),
            distance_meters=pe.get("distance_meters"),
            value=pe["value"],
            recorded_at=tr.started_at,
            start_offset_s=pe.get("start_offset_s"),
        )
        db.add(effort)
