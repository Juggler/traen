from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from traen.enums import HrLoadModel, HrSource, LoadBasis, SportType

if TYPE_CHECKING:
    from traen.schemas.streams import StreamPayload
    from traen.transformers.fit_parser import FitData


# Canonical rich-field names: DB columns == TransformerResult fields == this
# tuple. The service and CLI iterate it; keep it in lockstep with
# traen/db/models.py (rich-sync, 2026-07).
RICH_FIELDS: tuple[str, ...] = (
    "garmin_load", "aerobic_te", "anaerobic_te", "te_label",
    "aerobic_te_message", "anaerobic_te_message", "vo2max",
    "calories", "bmr_calories", "water_estimated_ml",
    "avg_respiration", "max_respiration", "min_respiration",
    "elevation_gain_m", "elevation_loss_m", "min_elevation_m",
    "max_elevation_m", "avg_elevation_m",
    "avg_gct_ms", "gct_balance_pct", "avg_vertical_oscillation_cm",
    "avg_vertical_ratio_pct", "avg_stride_length_cm",
    "avg_grade_adjusted_speed_ms", "avg_cadence", "max_cadence",
    "max_power_activity", "max_speed_ms", "moving_duration_s", "steps",
    "moderate_intensity_min", "vigorous_intensity_min", "location_name",
    "garmin_hr_zones", "garmin_power_zones", "split_summaries",
    "feel", "workout_rpe", "weather",
)


#: ``ActivityResult.data_tier``, what a session's numbers were read from: the one vocabulary, each tier with
#: its meaning. Every transformer writes one of these (``TransformerResult`` refuses any other: the Garmin
#: transform ``full`` from a FIT, ``partial`` or ``volume_only`` from a summary; the manual one ``manual``),
#: and the training query's dictionary states them from here.
DATA_TIERS: dict[str, str] = {
    "full": "a second-by-second recording",
    "partial": "a summary with heart rate",
    "volume_only": "duration and distance only",
    "manual": "logged by the athlete (a self-report or an import), no recording",
}


#: The `split_type` values a POOL LENGTH row carries (#319). `length` is a
#: traversal of the pool (FIT `length_type` active), `length_idle` a rest at the
#: wall (idle). Both are stored as `ActivitySplit` rows after the laps, with
#: `split_order` continuing the lap sequence, and every reader that iterates
#: splits AS LAPS must go through :func:`lap_splits` — a length is not a lap,
#: and a swim's 120 lengths would otherwise be offered as 120 stages, 120 race
#: splits, or 120 rows in the laps table.
LENGTH_SPLIT_TYPE = "length"
LENGTH_IDLE_SPLIT_TYPE = "length_idle"
LENGTH_SPLIT_TYPES: frozenset[str] = frozenset({LENGTH_SPLIT_TYPE, LENGTH_IDLE_SPLIT_TYPE})


def is_length_split(split_type: str | None) -> bool:
    return split_type in LENGTH_SPLIT_TYPES


def lap_splits(splits):
    """The laps among ``splits`` (ORM rows or :class:`SplitResult`), order kept."""
    return [s for s in (splits or []) if not is_length_split(s.split_type)]


def length_splits(splits):
    """The pool lengths among ``splits`` (ORM rows or :class:`SplitResult`), order kept."""
    return [s for s in (splits or []) if is_length_split(s.split_type)]


@dataclass
class SplitResult:
    """One lap/interval from the transformer — or one pool length (#319), told
    apart by ``split_type`` (see ``LENGTH_SPLIT_TYPES``)."""

    split_order: int
    duration_seconds: int
    distance_meters: float | None = None
    avg_hr: int | None = None
    max_hr: int | None = None
    avg_power: int | None = None
    avg_cadence: int | None = None
    avg_pace: str | None = None
    elevation_gain_m: float | None = None
    split_type: str | None = None
    lap_trigger: str | None = None
    max_power: int | None = None
    zone_hr: dict | None = None
    zone_power: dict | None = None
    dominant_zone: str | None = None
    # Start index of this split in the wall-clock (gap-filled) per-second stream.
    # Laps carry timer time (excludes pauses) while the stream is padded to wall
    # clock, so cumulative lap durations drift from stream positions on paused
    # rides; this offset (derived from the lap start timestamp) keeps bout windows
    # aligned. None when unknown (no timestamps) -> consumers fall back to
    # cumulative duration.
    stream_offset_s: int | None = None
    # rich-sync per-lap additions (FIT lap message)
    elevation_loss_m: float | None = None
    avg_gct_ms: float | None = None
    avg_vertical_oscillation_cm: float | None = None
    avg_stride_length_cm: float | None = None
    max_cadence: int | None = None
    normalized_power: int | None = None
    # Pool-length rows only (#319): FIT `total_strokes` for the length and the
    # stroke enum name (`freestyle` … `drill` / `mixed` / `im`). None on laps
    # and on idle lengths — a rest has no stroke, and 0 would read as a kick set.
    stroke_count: int | None = None
    swim_stroke: str | None = None


@dataclass
class TransformerResult:
    """The output of a transformer before DB persistence."""

    sport_type: SportType
    started_at: datetime
    duration_minutes: int
    title: str | None = None
    distance_km: float | None = None
    avg_hr: int | None = None
    max_hr: int | None = None
    avg_power: int | None = None
    weighted_power: int | None = None
    avg_pace: str | None = None
    load_score: float | None = None
    intensity_ratio: float | None = None
    zone_distribution: dict | None = None
    power_zone_distribution: dict | None = None
    hr_pace_decoupling: float | None = None
    # FIT-derived, so NOT a RICH_FIELD (those are read straight off `normalized`,
    # i.e. Garmin's JSON). None when there was no FIT to read.
    hr_source: HrSource | None = None
    # What a run's chest strap measured of it (``schemas.strap_hr.StrapHr``, dumped), None where the recording says
    # nothing of a strap. Beside it ``avg_hr`` and ``max_hr`` are the strap's, None below ``MIN_HR_COVERAGE``.
    strap_hr: dict | None = None
    conditions: dict | None = None
    anomalies: list[str] | None = None
    splits: list[SplitResult] = field(default_factory=list)
    peak_power_5s: int | None = None
    peak_power_1min: int | None = None
    peak_power_5min: int | None = None
    peak_power_20min: int | None = None
    session_intent: dict | None = None
    intensity_histogram: dict | None = None
    interval_analysis: dict | None = None
    interval_summary: str | None = None
    peak_efforts: list[dict] = field(default_factory=list)
    data_tier: str = "full"  # one of DATA_TIERS (__post_init__)
    # Which model produced load_score (LoadBasis); None only when no load was
    # derived at all. Every load branch of a transformer sets the member it took.
    load_basis: LoadBasis | None = None
    # A run's HR-based load beside its pace-first load_score: the session's
    # internal load (session stimulus W3b, D3). None for other sports.
    hr_load_score: float | None = None
    # Which HR formula produced the row's HR figure (W3f, D6; HrLoadModel); None
    # when the row has no HR figure.
    hr_load_model: HrLoadModel | None = None
    # Self-reported fields (manual transformer; Garmin leaves them None — its
    # device RPE/feel arrive via the RICH_FIELDS workout_rpe/feel instead).
    rpe: int | None = None
    athlete_notes: str | None = None
    # Structured manual strength execution. Garmin leaves this unset; when a
    # device later supersedes a strength self-report, sync carries these sets
    # onto the Garmin result so the richer athlete input survives.
    strength_sets: list[dict] | None = None
    # ── Garmin-native rich stats (see RICH_FIELDS) ──
    garmin_load: float | None = None
    aerobic_te: float | None = None
    anaerobic_te: float | None = None
    te_label: str | None = None
    aerobic_te_message: str | None = None
    anaerobic_te_message: str | None = None
    vo2max: float | None = None
    calories: int | None = None
    bmr_calories: int | None = None
    water_estimated_ml: int | None = None
    avg_respiration: float | None = None
    max_respiration: float | None = None
    min_respiration: float | None = None
    elevation_gain_m: float | None = None
    elevation_loss_m: float | None = None
    min_elevation_m: float | None = None
    max_elevation_m: float | None = None
    avg_elevation_m: float | None = None
    avg_gct_ms: float | None = None
    gct_balance_pct: float | None = None
    avg_vertical_oscillation_cm: float | None = None
    avg_vertical_ratio_pct: float | None = None
    avg_stride_length_cm: float | None = None
    avg_grade_adjusted_speed_ms: float | None = None
    avg_cadence: float | None = None
    max_cadence: float | None = None
    max_power_activity: int | None = None
    max_speed_ms: float | None = None
    moving_duration_s: float | None = None
    steps: int | None = None
    moderate_intensity_min: int | None = None
    vigorous_intensity_min: int | None = None
    location_name: str | None = None
    garmin_hr_zones: dict | None = None
    garmin_power_zones: dict | None = None
    split_summaries: list | None = None
    feel: int | None = None
    workout_rpe: int | None = None
    weather: dict | None = None
    # Downsampled stream captured while the FIT is in hand (stream_builder).
    stream_payload: "StreamPayload | None" = None
    stream_start: datetime | None = None

    def __post_init__(self) -> None:
        if self.data_tier not in DATA_TIERS:
            raise ValueError(f"data_tier {self.data_tier!r} is none of DATA_TIERS ({', '.join(DATA_TIERS)})")


class BaseTransformer(ABC):
    """Abstract interface for provider-specific activity transformers."""

    @abstractmethod
    def normalize(self, raw_data: dict) -> dict:
        """Map provider-specific fields to our standard field names."""

    @abstractmethod
    def compute(
        self,
        normalized: dict,
        athlete_metrics: dict,
        fit_data: FitData | None = None,
        zone_sets: list | None = None,
    ) -> dict:
        """Derive computed fields: Load Score, Intensity Ratio, zone distribution, decoupling."""

    @abstractmethod
    def flag(self, normalized: dict, computed: dict) -> list[str]:
        """Flag anomalies in the data."""

    def normalize_extras(self, detail_data: dict | None, weather_data: dict | None) -> dict:
        """Provider-specific fields that live outside the summary payload
        (per-activity detail + weather endpoints). Default: nothing."""
        return {}

    def transform(
        self,
        raw_data: dict,
        athlete_metrics: dict,
        fit_data: FitData | None = None,
        zone_sets: list | None = None,
        detail_data: dict | None = None,
        weather_data: dict | None = None,
    ) -> TransformerResult:
        """Full pipeline: normalize → extras → compute → flag → result."""
        normalized = self.normalize(raw_data)
        normalized.update(self.normalize_extras(detail_data, weather_data))
        computed = self.compute(normalized, athlete_metrics, fit_data, zone_sets=zone_sets)
        anomalies = self.flag(normalized, computed)
        rich = {name: normalized.get(name) for name in RICH_FIELDS}

        return TransformerResult(
            sport_type=normalized["activity_type"],
            started_at=normalized["started_at"],
            duration_minutes=normalized["duration_minutes"],
            title=normalized.get("title"),
            distance_km=normalized.get("distance_km"),
            # The provider's, unless the recording's own seconds answered for it (None included).
            avg_hr=computed.get("avg_hr", normalized.get("avg_hr")),
            max_hr=computed.get("max_hr", normalized.get("max_hr")),
            avg_power=normalized.get("avg_power"),
            weighted_power=computed.get("weighted_power"),
            avg_pace=normalized.get("avg_pace"),
            load_score=computed.get("load_score"),
            intensity_ratio=computed.get("intensity_ratio"),
            zone_distribution=computed.get("zone_distribution"),
            power_zone_distribution=computed.get("power_zone_distribution"),
            hr_pace_decoupling=computed.get("hr_pace_decoupling"),
            hr_source=computed.get("hr_source"),
            strap_hr=computed.get("strap_hr"),
            conditions=normalized.get("conditions"),
            anomalies=anomalies if anomalies else None,
            splits=computed.get("splits", []),
            peak_power_5s=computed.get("peak_power_5s"),
            peak_power_1min=computed.get("peak_power_1min"),
            peak_power_5min=computed.get("peak_power_5min"),
            peak_power_20min=computed.get("peak_power_20min"),
            session_intent=computed.get("session_intent"),
            intensity_histogram=computed.get("intensity_histogram"),
            interval_analysis=computed.get("interval_analysis"),
            interval_summary=computed.get("interval_summary"),
            peak_efforts=computed.get("peak_efforts", []),
            data_tier=computed.get("data_tier", "full"),
            load_basis=computed.get("load_basis"),
            hr_load_score=computed.get("hr_load_score"),
            hr_load_model=computed.get("hr_load_model"),
            stream_payload=computed.get("stream_payload"),
            stream_start=computed.get("stream_start"),
            **rich,
        )
