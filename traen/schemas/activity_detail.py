"""Boundary schema for the per-activity detail payload served at /api/activity/{key}.

Built from the Postgres activity mirror
(traen.pages.dashboard.activity_detail). Every section is optional so a
missing section is honestly absent (swim has no streams; a trainer ride without
HR has no TE). Numbers are raw — unit/number formatting happens in the Svelte
layer; only enum-coded domain strings (TE labels/messages) are pre-humanized.
"""
from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from traen.enums import SportName
from traen.schemas.conditions import ObservedConditions
from traen.schemas.fuelling import FuellingComparison
from traen.schemas.session_report import SessionReportView
from traen.schemas.shoes import RecordedShoe
from traen.schemas.streams import StreamCoverage
from traen.schemas.strength import StrengthExecutionSummary, StrengthSetActual
from traen.schemas.validity import GradeContext, HrDropout, HrProvenance, TechnicalReadContext

#: An activity key as a dashboard route names it: a provider activity id (Garmin's digits, a
#: self-report's ``man_…``). Every ``{key}`` route refuses another shape before it reads anything.
_ACTIVITY_KEY = re.compile(r"[A-Za-z0-9_.-]{1,255}")


def is_activity_key(key: str) -> bool:
    """Whether ``key`` has the shape of an activity key (``_ACTIVITY_KEY``)."""
    return _ACTIVITY_KEY.fullmatch(key) is not None


class ActivityIndexEntry(BaseModel):
    """The recent-activities list row (the ``/api/activities`` index entry)."""

    model_config = ConfigDict(extra="forbid")
    key: str
    sport: str
    #: The day it started on the ATHLETE'S calendar (YYYY-MM-DD): what the list dates it
    #: by. Slicing ``started_at`` gave the UTC date (BH-61).
    date: str
    #: When it started, on the athlete's clock with its UTC offset (ISO 8601).
    started_at: str
    #: The row's name: its intervals summary, else its stored title (``ActivityResult.title``: the
    #: athlete's name for a self-report, Garmin's activityName for a synced one). None names it by
    #: its sport.
    title: str | None = None
    duration_min: int | None = None
    distance_km: float | None = None
    load_score: float | None = None
    data_tier: str = "full"
    # Derived from `load_basis` (dashboard/activity_detail.estimated_load_flag)
    # so the badge the Svelte layer renders survived the column change unchanged.
    estimated_load: bool = False
    load_basis: str | None = None  # LoadBasis value; None = not derived yet
    interval_summary: str | None = None
    location_name: str | None = None


class ActivityWeather(BaseModel):
    model_config = ConfigDict(extra="forbid")
    temp_c: float | None = None
    apparent_temp_c: float | None = None
    dew_point_c: float | None = None
    humidity_pct: float | None = None
    wind_speed_ms: float | None = None
    wind_gust_ms: float | None = None
    wind_direction_deg: float | None = None
    wind_direction: str | None = None
    description: str | None = None


class ActivityZones(BaseModel):
    """Time-in-zone maps ({label: minutes}). `garmin_*` are Garmin's own TIZ."""

    model_config = ConfigDict(extra="forbid")
    hr: dict[str, float] | None = None
    power: dict[str, float] | None = None
    garmin_hr: dict[str, float] | None = None
    garmin_power: dict[str, float] | None = None


class ActivityLap(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order: int
    split_type: str | None = None
    lap_trigger: str | None = None
    duration_s: int
    distance_m: float | None = None
    avg_pace: str | None = None
    avg_hr: int | None = None
    max_hr: int | None = None
    avg_power: int | None = None
    max_power: int | None = None
    normalized_power: int | None = None
    avg_cadence: int | None = None
    max_cadence: int | None = None
    elevation_gain_m: float | None = None
    elevation_loss_m: float | None = None
    avg_gct_ms: float | None = None
    avg_vertical_oscillation_cm: float | None = None
    avg_stride_length_cm: float | None = None
    dominant_zone: str | None = None
    zone_hr: dict[str, float] | None = None
    zone_power: dict[str, float] | None = None


class ActivityLength(BaseModel):
    """One pool length (#319): a FIT ``length`` message, served beside the laps.

    ``split_type`` is ``length`` (a traversal of the pool) or ``length_idle``
    (a rest at the wall); an idle row carries duration and position only.
    """

    model_config = ConfigDict(extra="forbid")
    order: int
    split_type: str
    duration_s: int
    distance_m: float | None = None
    avg_pace: str | None = None
    stroke_count: int | None = None
    swim_stroke: str | None = None
    stream_offset_s: int | None = None


class ActivityStreams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step_s: int
    #: When the stream starts, on the athlete's clock with its UTC offset (ISO 8601), as
    #: the payload's ``started_at``.
    start_ts: str
    channels: dict[str, list[float | None]]
    #: Which channels this stream carries, which were derived at read, which it
    #: does not carry (#319). Beside the arrays, never instead of them: an
    #: absent key in `channels` is a stated absence here, not a zero series.
    coverage: StreamCoverage


class PeakEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    effort_type: str  # "power" | "pace"
    duration_seconds: int | None = None
    distance_meters: float | None = None
    value: float  # W (power) or seconds for the distance (pace)


class IntervalAnalysis(BaseModel):
    """interval_summary + the stored interval_analysis passed through verbatim.

    ``detected`` is a producer-defined, already-JSON structure (sets → bouts +
    recoveries with physiology); the front-end renders it defensively.
    """

    model_config = ConfigDict(extra="forbid")
    summary: str | None = None
    detected: Any = None


class BoutRow(BaseModel):
    """One aligned planned-vs-actual work bout (mirror of execution.BoutView)."""

    model_config = ConfigDict(extra="forbid")
    order: int
    set_id: int | None = None
    outcome: str
    planned_name: str | None = None
    planned_duration_s: float | None = None
    planned_distance_m: float | None = None
    planned_intensity: str | None = None
    actual_duration_s: float | None = None
    actual_distance_m: float | None = None
    actual_avg_power_w: float | None = None
    actual_avg_speed_ms: float | None = None
    actual_avg_hr_bpm: float | None = None
    duration_delta_pct: float | None = None
    distance_delta_pct: float | None = None
    target_delta_pct: float | None = None
    within_tolerance: bool = False


class SetRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str | None = None
    planned_count: int = 0
    actual_count: int = 0
    outcomes: list[str] = Field(default_factory=list)


class ZoneRow(BaseModel):
    """One zone's planned and done minutes, in one zone system (``execution.ZoneComparison``)."""

    model_config = ConfigDict(extra="forbid")
    sport: str | None = None  # bike | run | swim
    metric: str | None = None  # power | heart_rate | pace
    zone: str
    planned_min: float | None = None
    actual_min: float | None = None


class ScoreComponent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    value: float
    weight: float


class DeltaRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    metric: str
    label: str
    planned_label: str | None = None
    actual_label: str | None = None
    delta_label: str | None = None


class ActivityExecution(BaseModel):
    """Planned-vs-executed projection for a plan-matched activity."""

    model_config = ConfigDict(extra="forbid")
    session_id: str | None = None
    status: str | None = None
    score: float | None = None
    #: Prescribed fuelling beside the recorded intake (gap 12) — the activity
    #: page's copy of the execution report's comparison; also the second trigger
    #: for the record card's fuelling block.
    fuelling: FuellingComparison | None = None
    components: list[ScoreComponent] = Field(default_factory=list)
    adherence_score: float | None = None
    adherence_verdict: str | None = None
    deltas: list[DeltaRow] = Field(default_factory=list)
    sets: list[SetRow] = Field(default_factory=list)
    zones: list[ZoneRow] = Field(default_factory=list)
    bouts: list[BoutRow] = Field(default_factory=list)
    strength: StrengthExecutionSummary | None = None


class RunningDynamics(BaseModel):
    model_config = ConfigDict(extra="forbid")
    avg_gct_ms: float | None = None
    gct_balance_pct: float | None = None
    avg_vertical_oscillation_cm: float | None = None
    avg_vertical_ratio_pct: float | None = None
    avg_stride_length_cm: float | None = None
    #: What these numbers do and do not license (gap 16). Travels WITH them
    #: rather than in a skill, because a caveat a reader must go and load is a
    #: caveat that does not reach most turns.
    read_context: TechnicalReadContext | None = None


class ActivityHeadline(BaseModel):
    model_config = ConfigDict(extra="forbid")
    duration_s: float | None = None
    moving_duration_s: float | None = None
    distance_km: float | None = None
    avg_pace: str | None = None
    gap_speed_ms: float | None = None
    max_speed_ms: float | None = None
    avg_hr: int | None = None
    max_hr: int | None = None
    avg_power: int | None = None
    weighted_power: int | None = None
    max_power: int | None = None
    intensity_ratio: float | None = None
    load_score: float | None = None
    garmin_load: float | None = None
    hr_pace_decoupling: float | None = None
    aerobic_te: float | None = None
    anaerobic_te: float | None = None
    te_label: str | None = None
    te_label_human: str | None = None
    aerobic_te_message_human: str | None = None
    anaerobic_te_message_human: str | None = None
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
    avg_cadence: float | None = None
    max_cadence: float | None = None
    steps: int | None = None
    moderate_intensity_min: int | None = None
    vigorous_intensity_min: int | None = None
    feel: int | None = None
    workout_rpe: int | None = None
    location_name: str | None = None
    #: Which sensor produced this activity's HR, and what that licenses (gap 8).
    #: The dashboard renders a value the athlete can act on — a strap-vs-watch
    #: difference is the cheapest explanation for a surprising HR reading and it
    #: was previously visible on no surface at all.
    hr_provenance: HrProvenance | None = None
    #: What the gradient-blind decoupling number could not see. Only present when
    #: there IS a decoupling value to qualify.
    grade_context: GradeContext | None = None
    #: A stretch of HR that this activity's own second signal (power, or speed on
    #: a run) contradicts. Absent both when there is no dropout AND when there was
    #: no second signal to adjudicate with — absence is not a clean bill of health.
    hr_dropout: HrDropout | None = None


class SessionLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str | None = None
    title: str | None = None
    date: str | None = None
    status: str | None = None


class ActivityDetailPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str
    activity_uuid: str | None = None
    sport: SportName
    #: The stored title (``ActivityResult.title``): the athlete's name for a self-report, Garmin's
    #: activityName for a synced one. The page titles itself by the linked session's title, then
    #: the intervals summary, then this.
    title: str | None = None
    data_tier: str = "full"
    # Derived from `load_basis` (dashboard/activity_detail.estimated_load_flag)
    # so the badge the Svelte layer renders survived the column change unchanged.
    estimated_load: bool = False
    load_basis: str | None = None  # LoadBasis value; None = not derived yet
    #: The day it started on the athlete's calendar, and when, on their clock with its
    #: UTC offset — as the index entry carries them.
    date: str
    started_at: str
    duration_min: int
    linkage: SessionLink | None = None
    headline: ActivityHeadline
    weather: ActivityWeather | None = None
    zones: ActivityZones = Field(default_factory=ActivityZones)
    laps: list[ActivityLap] = Field(default_factory=list)
    #: The pool lengths (#319) — laps stay laps; empty on every other sport.
    lengths: list[ActivityLength] = Field(default_factory=list)
    streams: ActivityStreams | None = None
    peaks: list[PeakEntry] = Field(default_factory=list)
    intervals: IntervalAnalysis | None = None
    execution: ActivityExecution | None = None
    dynamics: RunningDynamics | None = None
    anomalies: list[str] = Field(default_factory=list)
    session_intent: dict[str, Any] | None = None
    #: The resolved environment of the session (gap 13). TYPED, not
    #: `dict[str, Any]`: an untyped field publishes a generated schema that
    #: accepts arbitrary properties and advertises none of the state contract,
    #: which is the repo's Pydantic invariant broken at a boundary — the same
    #: defect gap 19's review found one boundary over (`list[dict]` on an MCP
    #: tool). `None` only when the raw row could not be read.
    conditions: ObservedConditions | None = None
    generated_by: str | None = None
    strength_sets: list[StrengthSetActual] = Field(default_factory=list)
    # The post-session record (gap 9) and the internal load derived from it.
    # `internal_load` carries its own `statement`, which says the number is not
    # comparable with load_score — a bare figure beside one reads as if it were.
    session_report: SessionReportView | None = None
    internal_load: dict[str, Any] | None = None
    #: The run's shoe and where it came from (WP45, ``traen.shoes.views``); None on every other sport.
    shoe: RecordedShoe | None = None
