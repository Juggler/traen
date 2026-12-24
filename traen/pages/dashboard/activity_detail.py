"""Build the per-activity detail payload (and index entry) from the activity tables.

Read-only over ORM rows. Garmin's training-effect label is humanized
here; numbers stay raw for the Svelte layer. A section is populated
only when its data exists — a missing section is honestly absent.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from traen.analytics.activity_clock import untimed
from traen.analytics.efficiency import decoupling_pct, served_session_intent
from traen.analytics.streams import read_stream
from traen.analytics.swim_pace import per_100m_seconds
from traen.analytics.validity import hr_dropout, hr_provenance, technical_read_context
from traen.clock_text import clock_text
from traen.enums import LoadBasis, SportType
from traen.schemas.activity_detail import (
    ActivityDetailPayload,
    ActivityHeadline,
    ActivityIndexEntry,
    ActivityLap,
    ActivityLength,
    ActivityStreams,
    ActivityWeather,
    ActivityZones,
    PeakEntry,
    RecordedPart,
    RunningDynamics,
)
from traen.schemas.strap_hr import strap_hr_of
from traen.timezone import athlete_day, athlete_local
from traen.transformers.base import lap_splits, length_splits

if TYPE_CHECKING:
    from traen.analytics.streams import StreamRead
    from traen.db.models import ActivityResult, ActivityStream, PeakEffort

# Enum tokens that are NOT part of the human phrase (trailing intensity index).
_DIGITS = set("0123456789")


def humanize_enum(value: str | None) -> str | None:
    """`MAINTAINING_AEROBIC_FITNESS_1` → `Maintaining aerobic fitness`."""
    if not value:
        return None
    words = [w for w in value.split("_") if w and not set(w) <= _DIGITS]
    if not words:
        return None
    text = " ".join(words).lower()
    return text[0].upper() + text[1:]


def _dynamics(a: "ActivityResult") -> RunningDynamics | None:
    present = {
        "avg_gct_ms": a.avg_gct_ms,
        "gct_balance_pct": a.gct_balance_pct,
        "avg_vertical_oscillation_cm": a.avg_vertical_oscillation_cm,
        "avg_vertical_ratio_pct": a.avg_vertical_ratio_pct,
        "avg_stride_length_cm": a.avg_stride_length_cm,
        "avg_cadence": a.avg_cadence,
    }
    if all(v is None for v in present.values()):
        return None
    return RunningDynamics(
        avg_gct_ms=a.avg_gct_ms, gct_balance_pct=a.gct_balance_pct,
        avg_vertical_oscillation_cm=a.avg_vertical_oscillation_cm,
        avg_vertical_ratio_pct=a.avg_vertical_ratio_pct,
        avg_stride_length_cm=a.avg_stride_length_cm,
        # The caveat is built from the SAME mapping that decides the section
        # exists, so a field added above cannot silently escape it (gap 16).
        read_context=technical_read_context(present),
    )


def _weather(a: "ActivityResult") -> ActivityWeather | None:
    if not a.weather:
        return None
    return ActivityWeather.model_validate(a.weather)


def _zones(a: "ActivityResult") -> ActivityZones:
    return ActivityZones(
        hr=a.zone_distribution or None,
        power=a.power_zone_distribution or None,
    )


def shown_pace(pace: str | None, sport: SportType) -> str | None:
    """A stored pace as the dashboard shows it: per km — the column's one unit — for a
    run, per 100 m for a swim, the unit the SPA's "/100m" label already says.

    The payload used to pass the stored string through, so every watch swim (stored per
    km, like every swim pace now) printed ten times slow under that label: "20:00 /100m"
    for a 2:00 swim (the pipeline bug hunt's BH-13). Converted with the shared rounding
    (``clock_text``), so 19:56 per km shows 2:00, never 1:60. The headline's is a swim's one average
    pace (``traen.analytics.swim_pace``), as the overview and the training query serve it.
    """
    if pace is None or sport != SportType.SWIM:
        return pace
    seconds = per_100m_seconds(pace)
    return clock_text(seconds) if seconds else None


def _laps(a: "ActivityResult") -> list[ActivityLap]:
    # Laps only: a pool swim's length rows share the table (#319) and are
    # served under `lengths` — the laps table must not grow 120 rows of 25 m.
    return [
        ActivityLap(
            order=s.split_order, split_type=s.split_type, lap_trigger=s.lap_trigger,
            duration_s=s.duration_seconds, distance_m=s.distance_meters,
            avg_pace=shown_pace(s.avg_pace, a.sport_type), avg_hr=s.avg_hr, max_hr=s.max_hr,
            avg_power=s.avg_power, max_power=s.max_power, normalized_power=s.normalized_power,
            avg_cadence=s.avg_cadence, max_cadence=s.max_cadence,
            elevation_gain_m=s.elevation_gain_m, elevation_loss_m=s.elevation_loss_m,
            avg_gct_ms=s.avg_gct_ms, avg_vertical_oscillation_cm=s.avg_vertical_oscillation_cm,
            avg_stride_length_cm=s.avg_stride_length_cm, dominant_zone=s.dominant_zone,
            zone_hr=s.zone_hr or None, zone_power=s.zone_power or None,
        )
        for s in lap_splits(a.splits)
    ]


def _lengths(a: "ActivityResult") -> list[ActivityLength]:
    return [
        ActivityLength(
            order=s.split_order, split_type=s.split_type, duration_s=s.duration_seconds,
            distance_m=s.distance_meters, avg_pace=shown_pace(s.avg_pace, a.sport_type),
            stroke_count=s.stroke_count,
            swim_stroke=s.swim_stroke, stream_offset_s=s.stream_offset_s,
        )
        for s in length_splits(a.splits)
    ]


def _streams(stream_row: "ActivityStream | None", read: "StreamRead | None") -> ActivityStreams | None:
    if stream_row is None or read is None:
        return None
    return ActivityStreams(
        step_s=read.payload.step_s,
        # On the athlete's clock with its offset, the convention `started_at` beside it
        # carries: a naive UTC string read as local time sat hours off the activity's start.
        start_ts=athlete_local(stream_row.start_ts).isoformat(),
        channels=read.payload.channels,
        coverage=read.coverage,
    )


def _peaks(peaks: "list[PeakEffort]") -> list[PeakEntry]:
    return [
        PeakEntry(effort_type=p.effort_type, duration_seconds=p.duration_seconds,
                  distance_meters=p.distance_meters, value=p.value)
        for p in peaks
    ]


def _start(a: "ActivityResult", raw_row) -> str | None:
    if raw_row is None or untimed(raw_row.provider, (raw_row.raw_data or {}).get("start_time")):
        return None
    return athlete_local(a.started_at).strftime("%H:%M")


def _headline(a: "ActivityResult", read: "StreamRead | None") -> ActivityHeadline:
    channels = read.payload.channels if read is not None else {}
    return ActivityHeadline(
        duration_s=a.duration_minutes * 60,
        moving_duration_s=a.moving_duration_s,
        distance_km=a.distance_km,
        avg_pace=shown_pace(a.avg_pace, a.sport_type),
        gap_speed_ms=a.avg_grade_adjusted_speed_ms,
        max_speed_ms=a.max_speed_ms,
        avg_hr=a.avg_hr, max_hr=a.max_hr,
        avg_power=a.avg_power, weighted_power=a.weighted_power,
        max_power=a.max_power_activity, intensity_ratio=a.intensity_ratio,
        load_score=a.load_score, garmin_load=a.garmin_load,
        hr_pace_decoupling=decoupling_pct(a),
        aerobic_te=a.aerobic_te, anaerobic_te=a.anaerobic_te,
        te_label_human=humanize_enum(a.te_label),
        vo2max=a.vo2max, calories=a.calories, water_estimated_ml=a.water_estimated_ml,
        avg_respiration=a.avg_respiration,
        elevation_gain_m=a.elevation_gain_m, elevation_loss_m=a.elevation_loss_m,
        avg_cadence=a.avg_cadence,
        location_name=a.location_name,
        hr_provenance=hr_provenance(a.hr_source, has_hr=a.avg_hr is not None, strap=strap_hr_of(a.strap_hr)),
        strap_hr=strap_hr_of(a.strap_hr),
        hr_dropout=hr_dropout(
            channels.get("hr"), has_hr=a.avg_hr is not None, power=channels.get("power"),
            speed=channels.get("speed"), step_s=read.payload.step_s,
        ) if read is not None else None,
    )


#: The bases the dashboard badges "estimated": the flat per-hour constant (every
#: swim's, by rule, and any session with nothing measured), a plan's estimate,
#: the athlete's own numbers (RPE, a stated load), and power over an estimated FTP
#: (D311). Derived here from `load_basis` so the boolean the Svelte layer renders
#: survived the column change (audit §2.4) with no web/ change. A measured basis (power, hr, pace) is not estimated, and
#: neither is NULL — "not derived yet" is a different statement from "estimated",
#: and the badge must not claim it.
_ESTIMATED_BASES: frozenset[LoadBasis] = frozenset(
    {LoadBasis.DURATION, LoadBasis.PLANNED, LoadBasis.RPE, LoadBasis.EXPLICIT, LoadBasis.POWER_CURVE}
)


def estimated_load_flag(basis: LoadBasis | None) -> bool:
    """The badge: an estimated basis."""
    return basis in _ESTIMATED_BASES


def build_activity_index_entry(
    activity: "ActivityResult", key: str, session_id: str | None = None,
) -> ActivityIndexEntry:
    return ActivityIndexEntry(
        key=key, sport=activity.sport_type.value, date=athlete_day(activity.started_at).isoformat(),
        started_at=athlete_local(activity.started_at).isoformat(),
        title=activity.interval_summary or activity.title or None, duration_min=activity.duration_minutes,
        distance_km=activity.distance_km, load_score=activity.load_score,
        estimated_load=estimated_load_flag(activity.load_basis),
        load_basis=activity.load_basis.value if activity.load_basis else None,
        interval_summary=activity.interval_summary, location_name=activity.location_name,
        session_id=session_id,
    )


def build_activity_detail_payload(
    activity: "ActivityResult", *, key: str, stream_row: "ActivityStream | None",
    peaks: "list[PeakEffort]", session_id: str | None = None, parts: "list[RecordedPart] | None" = None,
    session_report=None, internal_load=None, raw_row=None,
) -> ActivityDetailPayload:
    # Decoded ONCE, completed and described (#319): the headline's heart-rate check, the
    # charts' arrays and the coverage block read the same payload.
    read = read_stream(stream_row, hr_source=activity.hr_source) if stream_row is not None else None
    return ActivityDetailPayload(
        key=key, sport=activity.sport_type.value, title=activity.title,
        estimated_load=estimated_load_flag(activity.load_basis),
        load_basis=activity.load_basis.value if activity.load_basis else None,
        date=athlete_day(activity.started_at).isoformat(),
        started_at=athlete_local(activity.started_at).isoformat(), start=_start(activity, raw_row),
        duration_min=activity.duration_minutes,
        session_id=session_id, interval_summary=activity.interval_summary, headline=_headline(activity, read),
        weather=_weather(activity),
        zones=_zones(activity), laps=_laps(activity), lengths=_lengths(activity),
        streams=_streams(stream_row, read),
        peaks=_peaks(peaks), parts=parts or [],
        dynamics=_dynamics(activity),
        session_intent=served_session_intent(activity),
        strength_sets=activity.strength_sets or [],
        session_report=session_report,
        internal_load=(
            internal_load.model_dump() | {"statement": internal_load.statement}
            if internal_load is not None else None
        ),
    )
