"""Execution-report schemas — the canonical completed-vs-planned artifact.

One versioned Pydantic shape per (session, week), assembled at read time by
:mod:`traen.analytics.execution` and consumed unchanged by every surface:
`week_review(detail)` and the dashboard plan payload.

``partial`` and ``modified`` are derived by the assembler's status ladder. There is no
substituted status: matching is sport-strict (``traen.transformers.matching``), so a
session done as another sport is not matched to it.
"""

from __future__ import annotations

import datetime
import enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from traen.schemas.fuelling import FuellingComparison
from traen.schemas.key_part import KeyPartFacts
from traen.schemas.plan_vocabulary import KEY_SESSION_RULE
from traen.schemas.strength import StrengthExecutionSummary


class ExecutionStatus(str, enum.Enum):
    COMPLETED = "completed"
    PARTIAL = "partial"  # a meaningful shortfall (the status ladder: traen.analytics.execution)
    MODIFIED = "modified"  # done, but not as the plan asked (the same ladder)
    MISSED = "missed"
    TODAY = "today"
    PLANNED = "planned"


#: The statuses that count as done.
EXECUTED_STATUSES: frozenset[str] = frozenset({"completed", "partial", "modified"})


class Provenance(str, enum.Enum):
    """How a session's completion was established."""

    GARMIN_MATCHED = "garmin_matched"  # a synced device activity claimed the session
    MANUAL_LOGGED = "manual_logged"  # a self-reported activity row (dashboard tap / log_activity)
    NONE = "none"  # not executed (missed / future)


class MetricDelta(BaseModel):
    """One planned-vs-actual pair for a single metric.

    Either side may be None (e.g. planned load unknown, or an actual-only
    metric like distance on a duration-prescribed session). ``delta`` /
    ``delta_pct`` are populated only when both sides exist.
    """

    model_config = ConfigDict(extra="forbid")

    metric: str  # duration_min | distance_km | load | ...
    planned: float | None = None
    actual: float | None = None
    delta: float | None = None  # actual - planned
    delta_pct: float | None = None  # delta / planned * 100
    # The executed side's load basis (a LoadBasis value), on the `load` metric only:
    # what `actual` was measured with. A run's planned load is a pace forecast, so a
    # run delta compares like with like when this reads `pace` (session stimulus W3b).
    actual_basis: str | None = None


#: ``hr_vs_expected``: below, within or above the expected range, or not comparable.
HrVerdict = Literal["below", "within", "above", "not_comparable"]

#: Where an expected HR range came from: a published correspondence, Coggan's own
#: %-of-threshold-HR column beside his power levels (bikes) or Friel's run pace and HR
#: zones, which share their numbers by design (runs; the doc's W2 item 3, V-A5); or the
#: athlete's own last 90 days, for a ride indoors (``response.own_hr``, WORKLOG D307).
HrBasis = Literal["coggan_fthr", "friel_shared_zones", "own_rides_indoors"]


class HrVsExpected(BaseModel):
    """One matched steady bout's observed HR against its expected range: an observation
    for the session analyst, never a verdict."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    verdict: HrVerdict
    #: The observed mean over the scored portion (minute 3 to the bout's end), bpm.
    observed_mean_bpm: float | None = None
    expected_low_bpm: int | None = None
    #: The upper bound the observed mean is held to: the drift-widened one at the
    #: executed bout's end.
    expected_high_bpm: int | None = None
    zone: str | None = None
    basis: HrBasis | None = None
    #: Why it is not comparable ("conditions-affected: 31 C", "no HR stream").
    reason: str | None = None


class PredictionView(BaseModel):
    """Which prediction a session's planned side was read from (session stimulus W2c):
    the record on the session's latest plan revision issued before the activity started
    (the latest one, with no activity yet). ``planned_class``, the planned load and
    ``hr_vs_expected`` read it, never a recomputation."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    status: Literal["predicted", "not_predicted"]
    #: The revision in force, ``s:<session_id>@<n>``.
    ref: str | None = None
    #: Why it is not predicted; or, beside a prediction, the anchors that changed between
    #: it and the session ("anchors changed since: ftp 250 -> 262"), and whether its load is
    #: not compared. A score is never adjusted for it.
    note: str | None = None
    #: The recorded forecast left work it could not time (``no_duration``), so its planned
    #: load is not compared, and the week's planned load is null.
    load_untimed: bool = False


class BoutView(BaseModel):
    """One aligned planned-vs-actual work bout — a lean, JSON-friendly
    projection of the comparator's BoutComparison."""

    model_config = ConfigDict(extra="forbid")

    order: int  # position in the comparison sequence (1-based)
    set_id: int | None = None
    outcome: str  # on_target | under | over | missed | extra | not_reached
    planned_name: str | None = None
    planned_duration_s: float | None = None
    planned_distance_m: float | None = None
    planned_intensity: str | None = None  # e.g. "100% of threshold_pace", "z4"
    actual_duration_s: float | None = None
    actual_distance_m: float | None = None
    actual_avg_power_w: float | None = None
    actual_avg_speed_ms: float | None = None
    actual_avg_hr_bpm: float | None = None
    duration_delta_pct: float | None = None
    distance_delta_pct: float | None = None
    target_delta_pct: float | None = None
    within_tolerance: bool = False
    #: A matched steady bout with an expected HR (session stimulus W2b): its observed
    #: mean from minute 3 against the expected range. An observation, never a verdict.
    hr_vs_expected: HrVsExpected | None = None


class SetView(BaseModel):
    """Per-set roll-up with the ordered outcome sequence the UI renders as
    dots. ``set_id=None`` collects top-level bouts / EXTRA bouts."""

    model_config = ConfigDict(extra="forbid")

    set_id: int | None = None
    planned_count: int = 0
    actual_count: int = 0
    on_target_count: int = 0
    under_count: int = 0
    over_count: int = 0
    missed_count: int = 0
    extra_count: int = 0
    #: Graded stages above a criterion-terminated protocol's stop point:
    #: prescribed, unexecuted, and deliberately NOT missed (issue #263).
    not_reached_count: int = 0
    mean_duration_delta_pct: float | None = None
    mean_target_delta_pct: float | None = None
    bout_outcomes: list[str] = Field(default_factory=list)


class ComponentScores(BaseModel):
    """Explainable execution scoring — each component 0–100, None when the
    component is not measurable for this session.

    - ``duration``: total time vs prescribed (100 inside ±10%, → 0 at ±50%).
    - ``intensity``: interval sessions — work-bout target fidelity (comparator
      credit); steady-state sessions — zone discipline, read in the prescribed
      work zone's own system (None when the activity cannot be read in it,
      which the ``zones_not_comparable`` flag says): for a target in the low
      domain the fraction of time at or below the target zone's top, for a mid
      or high target the fraction in it (``execution._zone_discipline_score``,
      D246).
    - ``above_target_min`` / ``below_target_min``: a steady session's executed
      minutes above and below that target zone, beside the score.
    - ``structure``: reps completed / pattern held (from the per-set roll-up).
    - ``composite``: weighted mean over the AVAILABLE components; ``weights``
      records the renormalised weights actually applied, so the number is
      auditable.
    """

    model_config = ConfigDict(extra="forbid")

    duration: float | None = None
    intensity: float | None = None
    above_target_min: float | None = None
    below_target_min: float | None = None
    structure: float | None = None
    composite: float | None = None
    weights: dict[str, float] = Field(default_factory=dict)


class ZoneComparison(BaseModel):
    """Planned vs executed time in one intensity zone (minutes), in one zone system.

    A zone is ``(sport, metric, zone)``: the label alone means nothing ("Z2" of run
    pace is 78-88 % of threshold speed, "Z2" of run heart rate 85-90 % of LTHR).
    Planned minutes come from the prescription's flattened bouts, each in the zone
    set of the anchor it names; executed minutes are read in that same system: a
    ride's power zones, an activity's heart-rate zones, a run's speed histogram on
    its pace zones. A planned and an executed figure share a row only when they
    share a system; they used to be compared by label across systems, so a run at
    exactly its prescribed pace could score 0 (bug hunt BH-25). The assembler always
    sets ``sport`` and ``metric``, and a reader that prints or keys a row names its
    system too (:meth:`label`): a power "Z2" and a heart-rate "Z2" can sit in one table.
    """

    model_config = ConfigDict(extra="forbid")

    sport: str | None = None  # bike | run | swim (the zone set's sport)
    metric: str | None = None  # power | heart_rate | pace
    zone: str
    planned_min: float | None = None
    actual_min: float | None = None

    def label(self, *, with_sport: bool = False) -> str:
        """The zone named with its system, as a printer shows it: ``"HR Z2"``, ``"power Z2"``,
        ``"pace Z2"``; with ``with_sport`` (a week's roll-up, which spans sports) ``"run pace Z2"``."""
        metric = ZONE_METRIC_LABELS.get(self.metric or "", self.metric)
        return " ".join(part for part in (self.sport if with_sport else None, metric, self.zone) if part)


#: How a zone system's metric is printed beside a zone label (:meth:`ZoneComparison.label`).
ZONE_METRIC_LABELS: dict[str, str] = {"power": "power", "heart_rate": "HR", "pace": "pace"}


class SessionExecutionReport(BaseModel):
    """The full completed-vs-planned picture for ONE planned session."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    session_id: str  # the planned session's s_ id (traen.plan.match_source)
    date: datetime.date
    weekday: str
    sport: str
    title: str
    purpose: str
    key: bool = Field(default=False, description=f"A key session: {KEY_SESSION_RULE}.")
    status: ExecutionStatus
    provenance: Provenance
    matched_activity_id: str | None = None
    deltas: list[MetricDelta] = Field(default_factory=list)
    # Explainable component scoring (None when nothing is measurable —
    # missed / future / athlete-marked sessions).
    scores: ComponentScores | None = None
    # Planned vs executed time-in-zone (empty when neither side resolves).
    zones: list[ZoneComparison] = Field(default_factory=list)
    # Interval-adherence headline + detail (None/empty when not applicable).
    adherence_score: float | None = None  # 0–100
    adherence_verdict: str | None = None  # as_prescribed | mostly | partial | off_plan
    adherence_applicable: bool = False
    #: Why the comparator did not apply. "steady_state_plan" (no work step at
    #: all), "continuous_prescription" (one continuous effort — no prescribed
    #: repetitions to count, and not a declared test),
    #: "graded_stages_unmeasured" (a declared graded ladder with no per-lap
    #: record — the detected work bouts are the wrong evidence for it, so no
    #: verdict is minted), "no_work_bouts_detected", "no_interval_analysis",
    #: "sport_unsupported:<sport>". A refusal is a
    #: statement, not a hole: those sessions are scored on duration + zone
    #: discipline, and `notes` carries the basis in words.
    adherence_reason: str | None = None
    target_metric: str | None = None  # power | speed
    used_thresholds: bool = False
    sets: list[SetView] = Field(default_factory=list)
    bouts: list[BoutView] = Field(default_factory=list)
    strength: StrengthExecutionSummary | None = None
    #: What was measured of the session's key part (``analytics.key_part``): what a coach judges its
    #: stimulus on. None on a session not done, and on a report built without it (no ``comments`` read handed in).
    key_part: KeyPartFacts | None = None
    #: Prescribed fuelling dose beside the recorded intake (gap 12) — adjacency,
    #: never a verdict: fuelling contributes to no score, no adherence verdict
    #: and no status. Present when either side exists.
    fuelling: FuellingComparison | None = None
    #: Comparator summary notes — the per-rep roll-up when it applied, and the
    #: basis statement when it did not.
    notes: list[str] = Field(default_factory=list)
    # e.g. "no_device_data", "stored_adherence_fallback", "planned_load_unestimated" (its
    # planned load could not be estimated, so the week's is not summed), "zones_not_comparable"
    # (the activity cannot be read in a zone system the prescription names: that system's rows
    # carry no executed minutes, and a steady session prescribed in it has no intensity score).
    flags: list[str] = Field(default_factory=list)
    #: The matched steady bouts' ``hr_vs_expected``, summarised (session stimulus W2b):
    #: "3 of 4 steady bouts above expected HR; 1 within expected HR". None when no matched
    #: bout carries an expected HR. An observation for the session analyst, never a verdict.
    hr_vs_expected: str | None = None
    #: The planned computed class, as recorded when the session was written (W1 item 6,
    #: W2c), beside the executed ``session_intent``'s primary class: a prescription that
    #: contradicted its label (W1) tells apart from an execution that departed from it.
    planned_class: str | None = None
    executed_class: str | None = None
    #: The prediction the planned side was read from (run, bike and swim sessions).
    prediction: PredictionView | None = None
    #: The comparator's own result (``adherence.adherence_to_dict``) every adherence field above
    #: is read from: the recompute against the current plan on the session's own-day anchors, or
    #: the stored column when that failed (``stored_adherence_fallback``). Never serialised: the
    #: in-process readers of a matched activity's adherence take it here, ``activity_detail`` in
    #: the comparator's shape and ``execution_flags`` for its per-set deltas, so no reader shows
    #: the copy the sync stored against whichever session the activity was linked to then.
    comparison: dict[str, Any] | None = Field(default=None, exclude=True)
    #: The reps of the plan this recording shows done as one continuous effort (rule 6b with no
    #: interval analysis stored, ``execution._reps_as_one_effort``), whatever rung decided
    #: ``status``; 0 otherwise. Never serialised: ``execution_flags`` reads it, as
    #: ``execution.reps_as_one_effort``, for a session under its targets.
    reps_as_one_effort: int = Field(default=0, exclude=True)


class UnplannedActivity(BaseModel):
    """An executed activity that matched no planned session this week."""

    model_config = ConfigDict(extra="forbid")

    activity_id: str
    #: The standing commitment this activity is attributed to (gap 22), when one
    #: is. Named rather than dropped: the training happened and its load is real,
    #: and hiding it would make the week's executed volume disagree with CTL. What
    #: it must NOT do is read as the athlete doing unplanned extra training, or as
    #: a plan the coach failed to author.
    commitment_id: str | None = None
    commitment_label: str | None = None
    date: datetime.date
    weekday: str
    sport: str
    minutes: int
    distance_km: float | None = None
    load_score: float | None = None
    interval_summary: str | None = None


class WeekExecutionReport(BaseModel):
    """The completed-vs-planned roll-up for one ISO week."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    iso_week: str
    start_date: datetime.date
    end_date: datetime.date
    counts: dict[str, int] = Field(default_factory=dict)  # ExecutionStatus value → count
    unplanned_count: int = 0
    #: Of `unplanned_count`, how many are attributed standing commitments — the
    #: half of it the coach never chose and cannot change. Reported separately so
    #: "6 unplanned activities" stops reading as six coaching failures.
    commitment_count: int = 0
    # Weekly planned-vs-executed totals. `actual` covers ALL executed
    # activities (matched + unplanned) — the athlete's real week vs the plan.
    duration: MetricDelta
    # The planned side sums each session's recorded forecast (W2c; a strength or other
    # session's own estimate). It is None when any run, bike or swim session of the week
    # is not predicted (`sessions_not_predicted`), or its recorded forecast left work
    # untimed (`sessions_load_untimed`), or any session's estimate could not be computed
    # (`sessions_load_unestimated`): a partial sum is not what was expected.
    load: MetricDelta
    #: Run, bike and swim sessions whose planned side reads "not predicted" (W2c).
    sessions_not_predicted: int = 0
    #: Run, bike and swim sessions whose recorded forecast left work untimed: their planned
    #: load is not compared (`PredictionView.load_untimed`).
    sessions_load_untimed: int = 0
    #: Sessions whose planned load could not be estimated from their stored prescription
    #: (each flagged ``planned_load_unestimated``); None when every one was.
    sessions_load_unestimated: int | None = None
    per_sport_duration: dict[str, MetricDelta] = Field(default_factory=dict)
    # Component-wise means over sessions where each component was measurable
    # (weights empty — means are not re-weighted).
    mean_scores: ComponentScores | None = None
    # Week-level intensity compliance: summed planned zone minutes vs summed
    # executed zone minutes across ALL activities (matched + unplanned), per zone
    # system (`ZoneComparison`): never one label summed across systems.
    zones: list[ZoneComparison] = Field(default_factory=list)
    mean_adherence_score: float | None = None
    sessions: list[SessionExecutionReport] = Field(default_factory=list)
    unplanned: list[UnplannedActivity] = Field(default_factory=list)
    note: str | None = None  # e.g. "no plan for week 2026-W27"
