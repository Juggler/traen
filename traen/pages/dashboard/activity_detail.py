"""Build the per-activity detail payload (and index entry) from the activity tables.

Read-only over ORM rows. Enum-coded domain strings (TE labels/messages) are
humanized here; numbers stay raw for the Svelte layer. A section is populated
only when its data exists — a missing section is honestly absent.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from traen.analytics.efficiency import decoupling_basis, decoupling_pct, served_session_intent
from traen.analytics.streams import read_stream
from traen.analytics.validity import (
    grade_context,
    hr_dropout,
    hr_provenance,
    technical_read_context,
)
from traen.clock_text import clock_seconds, clock_text
from traen.enums import LoadBasis, SportType
from traen.schemas.activity_detail import (
    ActivityDetailPayload,
    ActivityExecution,
    ActivityHeadline,
    ActivityIndexEntry,
    ActivityLap,
    ActivityLength,
    ActivityStreams,
    ActivityWeather,
    ActivityZones,
    BoutRow,
    DeltaRow,
    IntervalAnalysis,
    PeakEntry,
    RunningDynamics,
    ScoreComponent,
    SessionLink,
    SetRow,
    ZoneRow,
)
from traen.schemas.conditions import ObservedConditions
from traen.timezone import athlete_day, athlete_local
from traen.transformers.base import lap_splits, length_splits

if TYPE_CHECKING:
    from traen.analytics.streams import StreamRead
    from traen.db.models import ActivityResult, ActivityStream, PeakEffort
    from traen.schemas.execution import SessionExecutionReport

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


def _conditions(a: "ActivityResult", raw_row) -> "ObservedConditions | None":
    """The resolved conditions (gap 13), replacing the stored `conditions` blob.

    The stored column used to be written by `transformers/garmin.py` for exactly
    two type keys — `{"indoor": true}` on 68 rows while **555 virtual rides**,
    the largest indoor category in the archive, carried nothing. Since
    2026-09-02 the transformer writes it from `NOT_OUTDOOR_TYPE_KEYS`, the same
    set this reader decides from, so the two agree on every row transformed
    since; a row transformed before then keeps the sparse value until a
    `db retransform`. Two answers to one fact is what gap 6 recorded as worse
    than one wrong answer, so the resolved state stays the only one that is
    READ here and nothing consumes the column.
    """
    from traen.analytics.environment import conditions_from_rows

    if raw_row is None:
        return None
    # The MODEL, not a dict. `ActivityDetailPayload.conditions` is typed, so
    # dumping here would round-trip through an untyped shape for nothing and
    # would let the field drift back to `dict[str, Any]` unnoticed.
    return conditions_from_rows(
        weather=a.weather, raw_data=raw_row.raw_data, provider=raw_row.provider
    )


def _zones(a: "ActivityResult") -> ActivityZones:
    return ActivityZones(
        hr=a.zone_distribution or None,
        power=a.power_zone_distribution or None,
        garmin_hr=a.garmin_hr_zones or None,
        garmin_power=a.garmin_power_zones or None,
    )


def shown_pace(pace: str | None, sport: SportType) -> str | None:
    """A stored pace as the dashboard shows it: per km — the column's one unit — for a
    run, per 100 m for a swim, the unit the SPA's "/100m" label already says.

    The payload used to pass the stored string through, so every watch swim (stored per
    km, like every swim pace now) printed ten times slow under that label: "20:00 /100m"
    for a 2:00 swim (the pipeline bug hunt's BH-13). Converted with the shared rounding
    (``clock_text``), so 19:56 per km shows 2:00, never 1:60.
    """
    if pace is None or sport != SportType.SWIM:
        return pace
    seconds = clock_seconds(pace)
    return clock_text(seconds / 10.0) if seconds else None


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


def _intervals(a: "ActivityResult") -> IntervalAnalysis | None:
    if not a.interval_summary and not a.interval_analysis:
        return None
    return IntervalAnalysis(summary=a.interval_summary, detected=a.interval_analysis)


def _headline(a: "ActivityResult", read: "StreamRead | None" = None) -> ActivityHeadline:
    # The grade caveat only exists when there is a decoupling number to qualify,
    # only on a run's speed basis — a ride's Pw:Hr already carries the terrain in
    # the power (audit 2.10) — and only when an altitude channel exists (gap 8).
    # With the derived grade channel (#319) it is a per-half measurement.
    grade = None
    dropout = None
    if read is not None:
        channels = read.payload.channels
        if decoupling_basis(a) == "speed_hr":
            grade = grade_context(channels.get("altitude"), channels.get("grade"))
        # The dropout check needs a SECOND signal to adjudicate against and is
        # silent without one — it never reports "clean" from HR alone (gap 8 §2.6).
        dropout = hr_dropout(
            channels.get("hr"),
            has_hr=a.avg_hr is not None,
            power=channels.get("power"),
            speed=channels.get("speed"),
            step_s=read.payload.step_s,
        )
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
        te_label=a.te_label, te_label_human=humanize_enum(a.te_label),
        aerobic_te_message_human=humanize_enum(a.aerobic_te_message),
        anaerobic_te_message_human=humanize_enum(a.anaerobic_te_message),
        vo2max=a.vo2max, calories=a.calories, bmr_calories=a.bmr_calories,
        water_estimated_ml=a.water_estimated_ml,
        avg_respiration=a.avg_respiration, max_respiration=a.max_respiration,
        min_respiration=a.min_respiration,
        elevation_gain_m=a.elevation_gain_m, elevation_loss_m=a.elevation_loss_m,
        min_elevation_m=a.min_elevation_m, max_elevation_m=a.max_elevation_m,
        avg_elevation_m=a.avg_elevation_m,
        avg_cadence=a.avg_cadence, max_cadence=a.max_cadence, steps=a.steps,
        moderate_intensity_min=a.moderate_intensity_min,
        vigorous_intensity_min=a.vigorous_intensity_min,
        feel=a.feel, workout_rpe=a.workout_rpe, location_name=a.location_name,
        hr_provenance=hr_provenance(a.hr_source, has_hr=a.avg_hr is not None),
        grade_context=grade,
        hr_dropout=dropout,
    )


_DELTA_LABELS = {"duration_min": ("duration", "Duration"),
                 "distance_km": ("distance", "Distance"), "load": ("load", "Load")}


def _num(v: float | None) -> str | None:
    if v is None:
        return None
    return str(int(v)) if float(v).is_integer() else str(round(v, 1))


def _signed(v: float | None) -> str | None:
    if not v:
        return None
    d = round(v, 1)
    if float(d).is_integer():
        d = int(d)
    return f"+{d}" if d > 0 else f"−{abs(d)}"  # Traen minus sign (U+2212)


def _execution(report: "SessionExecutionReport | None") -> ActivityExecution | None:
    if report is None or (
        report.scores is None and not report.bouts and not report.zones
        and report.strength is None
    ):
        return None
    components: list[ScoreComponent] = []
    score = None
    if report.scores is not None:
        score = report.scores.composite
        for name in ("duration", "intensity", "structure"):
            v = getattr(report.scores, name)
            if v is not None:
                components.append(ScoreComponent(name=name, value=v,
                                                 weight=report.scores.weights.get(name, 0.0)))
    deltas: list[DeltaRow] = []
    for d in report.deltas:
        m = _DELTA_LABELS.get(d.metric)
        if m is None or (d.planned is None and d.actual is None):
            continue
        metric, label = m
        deltas.append(DeltaRow(
            metric=metric, label=label,
            planned_label=_num(d.planned), actual_label=_num(d.actual),
            delta_label=_signed(d.delta),
        ))
    name_by_set: dict[int | None, str] = {}
    for b in report.bouts:
        if b.planned_name and b.set_id not in name_by_set:
            name_by_set[b.set_id] = b.planned_name
    sets = [
        SetRow(
            label=(f"{s.planned_count} × {name_by_set[s.set_id]}"
                   if name_by_set.get(s.set_id) and s.planned_count else name_by_set.get(s.set_id)),
            planned_count=s.planned_count, actual_count=s.actual_count, outcomes=s.bout_outcomes,
        )
        for s in report.sets
    ]
    zones = [ZoneRow(sport=z.sport, metric=z.metric, zone=z.zone, planned_min=z.planned_min,
                     actual_min=z.actual_min)
             for z in report.zones]
    # hr_vs_expected (session stimulus W2b) is plan_compare's, for the session analyst; the
    # activity page does not show it yet, so its row leaves it out.
    bouts = [BoutRow(**b.model_dump(exclude={"hr_vs_expected"})) for b in report.bouts]
    return ActivityExecution(
        session_id=report.session_id, status=report.status.value, score=score,
        components=components, adherence_score=report.adherence_score,
        adherence_verdict=report.adherence_verdict, deltas=deltas, sets=sets,
        zones=zones, bouts=bouts, strength=report.strength,
        fuelling=report.fuelling,
    )


def _link(report: "SessionExecutionReport | None") -> SessionLink | None:
    if report is None:
        return None
    return SessionLink(
        session_id=report.session_id, title=report.title,
        date=report.date.isoformat(), status=report.status.value,
    )


#: The bases the dashboard badges "estimated": the flat per-hour constant (every
#: swim's, by rule, and any session with nothing measured), a plan's estimate, and
#: the athlete's own numbers (RPE, a stated load). Derived here from `load_basis`
#: so the boolean the Svelte layer renders survived the column change (audit §2.4)
#: with no web/ change. A measured basis (power, hr, pace) is not estimated, and
#: neither is NULL — "not derived yet" is a different statement from "estimated",
#: and the badge must not claim it.
_ESTIMATED_BASES: frozenset[LoadBasis] = frozenset(
    {LoadBasis.DURATION, LoadBasis.PLANNED, LoadBasis.RPE, LoadBasis.EXPLICIT}
)


def estimated_load_flag(basis: LoadBasis | None) -> bool:
    """The badge: an estimated basis."""
    return basis in _ESTIMATED_BASES


def build_activity_index_entry(
    activity: "ActivityResult", key: str,
) -> ActivityIndexEntry:
    return ActivityIndexEntry(
        key=key, sport=activity.sport_type.value, date=athlete_day(activity.started_at).isoformat(),
        started_at=athlete_local(activity.started_at).isoformat(),
        title=activity.interval_summary or activity.title or None, duration_min=activity.duration_minutes,
        distance_km=activity.distance_km, load_score=activity.load_score,
        data_tier=activity.data_tier, estimated_load=estimated_load_flag(activity.load_basis),
        load_basis=activity.load_basis.value if activity.load_basis else None,
        interval_summary=activity.interval_summary, location_name=activity.location_name,
    )


def build_activity_detail_payload(
    activity: "ActivityResult", *, key: str, stream_row: "ActivityStream | None",
    peaks: "list[PeakEffort]", report: "SessionExecutionReport | None",
    session_report=None, internal_load=None, raw_row=None,
) -> ActivityDetailPayload:
    # Decoded ONCE, completed and described (#319): the headline's caveats, the
    # charts' arrays and the coverage block all read the same payload.
    read = read_stream(stream_row, hr_source=activity.hr_source) if stream_row is not None else None
    return ActivityDetailPayload(
        key=key, activity_uuid=str(activity.id), sport=activity.sport_type.value, title=activity.title,
        data_tier=activity.data_tier, estimated_load=estimated_load_flag(activity.load_basis),
        load_basis=activity.load_basis.value if activity.load_basis else None,
        date=athlete_day(activity.started_at).isoformat(),
        started_at=athlete_local(activity.started_at).isoformat(), duration_min=activity.duration_minutes,
        linkage=_link(report), headline=_headline(activity, read),
        weather=_weather(activity),
        zones=_zones(activity), laps=_laps(activity), lengths=_lengths(activity),
        streams=_streams(stream_row, read),
        peaks=_peaks(peaks), intervals=_intervals(activity), execution=_execution(report),
        dynamics=_dynamics(activity), anomalies=activity.anomalies or [],
        session_intent=served_session_intent(activity),
        conditions=_conditions(activity, raw_row),
        generated_by=activity.generated_by,
        strength_sets=activity.strength_sets or [],
        session_report=session_report,
        internal_load=(
            internal_load.model_dump() | {"statement": internal_load.statement}
            if internal_load is not None else None
        ),
    )
