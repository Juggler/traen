"""Boundary schema for one activity's recording: a done session's page carries it
(``SessionView.recording``) and an activity's own page, at /api/activity/{key}, is it.

Built from the Postgres activity mirror
(traen.pages.dashboard.activity_detail). Every section is optional so a
missing section is honestly absent (swim has no streams; a trainer ride without
HR has no TE). Numbers are raw — unit/number formatting happens in the Svelte
layer; only Garmin's training-effect label is pre-humanized.
"""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from traen.enums import SportName
from traen.schemas.session_report import SessionReportView
from traen.schemas.shoes import RecordedShoe
from traen.schemas.strap_hr import StrapHr
from traen.schemas.streams import StreamCoverage
from traen.schemas.strength import StrengthSetActual
from traen.schemas.validity import HrDropout, HrProvenance, TechnicalReadContext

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
    # Derived from `load_basis` (dashboard/activity_detail.estimated_load_flag)
    # so the badge the Svelte layer renders survived the column change unchanged.
    estimated_load: bool = False
    load_basis: str | None = None  # LoadBasis value; None = not derived yet
    interval_summary: str | None = None
    location_name: str | None = None
    #: The planned session it completes: what the row opens, since the session's screen shows the
    #: recording whole. None for an unplanned activity, whose own page it opens.
    session_id: str | None = None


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
    """Time-in-zone maps ({label: minutes})."""

    model_config = ConfigDict(extra="forbid")
    hr: dict[str, float] | None = None
    power: dict[str, float] | None = None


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


class PartTarget(BaseModel):
    """What the plan asked of a part, its intensity in the unit of the stream channel it is judged on."""

    model_config = ConfigDict(extra="forbid")
    #: The repeat the step belongs to: parts that share it are one set.
    set_id: int | None = None
    name: str | None = None
    duration_s: float | None = None
    distance_m: float | None = None
    #: ``power`` (W), ``speed`` (m/s) or ``hr`` (bpm); None for a step with no intensity target.
    channel: str | None = None
    #: A point target, or a band's bounds (``high`` None: open-topped).
    value: float | None = None
    low: float | None = None
    high: float | None = None


class RecordedPart(BaseModel):
    """One part of a recording, as the done session's chart and table draw it
    (``traen.pages.dashboard.recording_parts``, from the session's segment map)."""

    model_config = ConfigDict(extra="forbid")
    id: str
    #: An effort; the stretch before the first or after the last; or the whole recording as one effort.
    kind: Literal["before", "effort", "after", "whole"]
    #: Its place in the stream, seconds from its start; None for a planned effort that was not done.
    start_s: int | None = None
    end_s: int | None = None
    duration_s: int | None = None
    distance_m: float | None = None
    avg_power: int | None = None
    avg_hr: int | None = None
    avg_speed_ms: float | None = None
    #: The comparator's: on_target, under, over, missed, not_reached or extra; None where nothing is compared.
    outcome: str | None = None
    target: PartTarget | None = None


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
    te_label_human: str | None = None
    vo2max: float | None = None
    calories: int | None = None
    water_estimated_ml: int | None = None
    avg_respiration: float | None = None
    elevation_gain_m: float | None = None
    elevation_loss_m: float | None = None
    avg_cadence: float | None = None
    location_name: str | None = None
    #: Which sensor produced this activity's HR, and what that licenses (gap 8).
    #: The dashboard renders a value the athlete can act on — a strap-vs-watch
    #: difference is the cheapest explanation for a surprising HR reading and it
    #: was previously visible on no surface at all.
    hr_provenance: HrProvenance | None = None
    #: How much of a run its chest strap measured, and its figures there: the screen says the minutes, and with too
    #: few for an average of the run (``avg_hr`` None) shows these for them.
    strap_hr: StrapHr | None = None
    #: A stretch of HR that this activity's own second signal (power, or speed on
    #: a run) contradicts: the screen says it under the trace. Absent both when there is no dropout AND
    #: when there was no second signal to adjudicate with: absence is not a clean bill of health.
    hr_dropout: HrDropout | None = None


class ActivityDetailPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str
    sport: SportName
    #: The stored title (``ActivityResult.title``): the athlete's name for a self-report, Garmin's
    #: activityName for a synced one. The page titles itself by the intervals summary, then this.
    title: str | None = None
    interval_summary: str | None = None
    # Derived from `load_basis` (dashboard/activity_detail.estimated_load_flag)
    # so the badge the Svelte layer renders survived the column change unchanged.
    estimated_load: bool = False
    load_basis: str | None = None  # LoadBasis value; None = not derived yet
    #: The day it started on the athlete's calendar, and when, on their clock with its
    #: UTC offset — as the index entry carries them.
    date: str
    started_at: str
    #: The clock time it started ("07:05"); None for a self-report given none, whose ``started_at`` is
    #: only its day.
    start: str | None = None
    duration_min: int
    #: The planned session it completes, whose screen shows this recording; None when unplanned.
    session_id: str | None = None
    headline: ActivityHeadline
    weather: ActivityWeather | None = None
    zones: ActivityZones = Field(default_factory=ActivityZones)
    laps: list[ActivityLap] = Field(default_factory=list)
    #: The pool lengths (#319) — laps stay laps; empty on every other sport.
    lengths: list[ActivityLength] = Field(default_factory=list)
    streams: ActivityStreams | None = None
    peaks: list[PeakEntry] = Field(default_factory=list)
    parts: list[RecordedPart] = Field(default_factory=list)
    dynamics: RunningDynamics | None = None
    session_intent: dict[str, Any] | None = None
    strength_sets: list[StrengthSetActual] = Field(default_factory=list)
    # The post-session record (gap 9) and the internal load derived from it.
    # `internal_load` carries its own `statement`, which says the number is not
    # comparable with load_score — a bare figure beside one reads as if it were.
    session_report: SessionReportView | None = None
    internal_load: dict[str, Any] | None = None
    #: The run's shoe and where it came from (WP45, ``traen.shoes.views``); None on every other sport.
    shoe: RecordedShoe | None = None
