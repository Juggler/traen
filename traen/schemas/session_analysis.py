"""The session toolkit's result shapes (epic #318, #320 and #321).

Seven reads over one executed activity — toolkit I's ``session_context``,
``session_structure``, ``session_series`` and ``session_stats``, and toolkit
II's ``session_kinetics`` (the shape of one channel inside one segment, and on
a rest's HR what it recovered between two reps — the MCP pivot folded the
former ``session_recovery`` into it), ``session_compare`` (segment against
segment, in one session or across two) and ``session_history`` (the comparable
past sessions by structure signature) — each returning one of the models here.
They are deterministic, typed, and
carry provenance; none contains a coaching judgment (#307): a kinetics verdict
is a named rule applied to a number, printed beside it. Every result carries the stream's
:class:`~traen.schemas.streams.StreamCoverage` block — which channels the read
could and could not take values from.

**Segment ids are the addressing scheme**, and every tool takes them::

    warmup | cooldown | steady | rep:N | rest:N | work:N | recovery:N | unmatched:N | t:START-END

``rep:N`` is the executed bout the comparator (``traen.analytics.adherence``)
aligned to the plan's N-th prescribed work step, ``rest:N`` the recovery that
follows it; ``unmatched:N`` a detected bout the comparator paired with no
prescribed step. With no plan the detector's bouts are ``work:N`` and the gaps
between them ``recovery:N`` (``recovery:M`` is also the gap after
``unmatched:M``); a session with no detected bouts is one ``steady`` segment;
``warmup`` and ``cooldown`` are the stretches before the first and after the
last bout. ``t:START-END`` names any span in seconds from the stream's start
(END exclusive); a span past the session's ``total_s`` is refused. N is
1-based and stable for the stored rows: the same activity, plan and anchors
always yield the same map.

Every model forbids extra fields. The models are outputs — a tool publishes
them — so their nullable fields need no strict-mode treatment; the INPUT
grammar (the stat spec) lives in ``stat_vocabulary.py``.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from traen.schemas.plan_vocabulary import KEY_SESSION_RULE
from traen.schemas.streams import StreamCoverage

_CFG = ConfigDict(extra="forbid")

#: The ``flagged`` field of the three reads of one recording
#: (``traen.analytics.flagged_recording.FLAGGED_SUBJECT_NOTE``).
_FLAGGED = "Present only when this recording is flagged as a glitch: how to read its values."

# ── the addressing grammar ──────────────────────────────────────────────────
# The id grammar itself (the matcher, the span and validation helpers) lives in
# ``traen.schemas.segment_id``; import it from there. These are the segments it names.

SegmentKind = Literal["warmup", "cooldown", "steady", "rep", "rest", "work", "recovery", "unmatched"]

#: Where a segment's offsets came from. ``bout`` / ``recovery`` — the stored
#: ``interval_analysis`` (the comparator's evidence); ``lap`` — a recorded lap
#: (the graded-ladder path, or a lapped swim); ``length`` — a run of pool
#: lengths (#319); ``bout_bounds`` — the stretch before the first / after the
#: last bout, or between two detector sets; ``stream_bounds`` — the whole stored stream; ``activity_bounds``
#: — the activity's duration, when no stream exists. A caller's own
#: ``t:START-END`` span is resolved to offsets and is never a segment.
SegmentSource = Literal["bout", "recovery", "lap", "length", "bout_bounds", "stream_bounds", "activity_bounds"]


# ── the prescribed side of a segment ────────────────────────────────────────

TargetKind = Literal["power", "speed", "heart_rate"]

#: The stream channel each resolved target kind is judged on.
TARGET_KIND_CHANNEL: dict[str, str] = {"power": "power", "speed": "speed", "heart_rate": "hr"}


#: How the anchor set a session is scored on admitted an anchor that is not fresh
#: (``zones_view.TransformStatus`` without ``fresh``; E-S192): the one word a reader needs
#: before trusting a target or an outcome resolved on it. Emitted only when not fresh.
AnchorAdmission = Literal["stale_admitted", "provisional_estimate"]
_ADMISSION = (
    "Present only when the anchor is not fresh: stale_admitted (past its staleness band, used as no fresh "
    "one exists) or provisional_estimate (estimated from ordinary sessions, not a test). Absent: fresh."
)


class ResolvedTarget(BaseModel):
    """A prescribed intensity resolved to the channel's own unit through the
    comparator's anchor rule (``intensity_of`` → the athlete's anchor as of the
    session's day, via ``traen.intensity_resolver``), on the set the rep's outcome is
    scored on (E-S192)."""

    model_config = _CFG

    kind: TargetKind = Field(description="What the anchor resolves to: power (W), speed (m/s) or heart_rate (bpm).")
    channel: str = Field(description="The stream channel the target is judged on (power / speed / hr).")
    basis: Literal["percent_of_anchor", "zone", "offset"] = Field(description="Which form the prescription took.")
    value: float | None = Field(default=None, description="The point target (percent / offset forms).")
    low: float | None = Field(default=None, description="The band's lower bound (zone form).")
    high: float | None = Field(default=None, description="The band's upper bound (zone form; None = open-topped).")
    anchor: str = Field(description="The pipeline's name for the anchor used (ftp, lthr_run, threshold_speed, css).")
    anchor_value: float = Field(description="The anchor's value the session was scored on, in the pipeline's unit.")
    anchor_status: AnchorAdmission | None = Field(default=None, description=_ADMISSION)


class PrescribedTarget(BaseModel):
    """What the plan prescribed for the step a segment was aligned to — the
    structured fields of the authoring contract, never prose."""

    model_config = _CFG

    step_name: str = Field(description="The step's name as authored.")
    intent: str = Field(description="warmup | work | recovery | cooldown | technique.")
    set_id: int | None = Field(default=None, description="The repeat the step belongs to (None outside a repeat).")
    rep_index: int | None = Field(default=None, description="1-based index among the plan's work steps (work only).")
    duration_s: float | None = None
    distance_m: float | None = None
    intensity_zone: str | None = None
    intensity_percent: float | None = None
    intensity_of: str | None = Field(default=None, description="The anchor the prescription names, as authored.")
    intensity_offset: str | None = Field(
        default=None, description="A swim offset off the anchor, as authored (e.g. +5s/100m off css)."
    )
    rpe_min: int | None = None
    rpe_max: int | None = None
    cadence_min: float | None = None
    cadence_max: float | None = None
    recovery_style: str | None = Field(default=None, description="A rest's authored style (easy_spin, jog, …).")
    resolution: Literal["resolved", "no_target", "no_anchor"] = Field(
        description=(
            "resolved: the intensity resolved to the channel's unit; no_target: the step carries no intensity "
            "target (an RPE-only or open step); no_anchor: the set the session was scored on holds no value for "
            "the anchor it names, or no zone set for it — no target, never one the outcome was not scored on."
        )
    )
    resolved: ResolvedTarget | None = None


class BoutSummary(BaseModel):
    """The detected bout (or recovery) a segment came from, as the comparator saw it."""

    model_config = _CFG

    duration_s: int
    distance_m: float | None = None
    avg_power: float | None = None
    #: The mean heart rate over the bout's own seconds. On a short bout (a stride) it is for
    #: display only: heart rate lags the effort, so it mostly reads the step before.
    avg_hr: float | None = None
    avg_speed: float | None = None


class Segment(BaseModel):
    """One addressable part of the session."""

    model_config = _CFG

    id: str = Field(description="The segment id every other tool takes (rep:3, rest:3, warmup, …).")
    kind: SegmentKind
    index: int | None = Field(default=None, description="N for the N-suffixed kinds.")
    start_s: int = Field(ge=0, description="Offset from the stream's start, seconds.")
    end_s: int = Field(ge=0, description="End offset, seconds, exclusive.")
    duration_s: int = Field(ge=0)
    source: SegmentSource
    lap: int | None = Field(
        default=None,
        description="split_order of the recorded lap this segment coincides with, if any.",
    )
    bout: BoutSummary | None = Field(default=None, description="The detected bout / recovery it came from, if any.")
    outcome: str | None = Field(
        default=None,
        description=(
            "The comparator's verdict for an aligned rep (on_target | under | over) "
            "or 'extra' for an unmatched bout."
        ),
    )
    target: PrescribedTarget | None = Field(default=None, description="The prescribed step it was aligned to, if any.")
    lengths: int | None = Field(default=None, description="Pool lengths in the segment (swim length grouping only).")


class MissingStep(BaseModel):
    """A prescribed work step no executed segment was aligned to."""

    model_config = _CFG

    outcome: str = Field(
        description="The comparator's verdict: missed, or not_reached (a criterion-terminated ladder).",
    )
    target: PrescribedTarget


class PlannedRef(BaseModel):
    """The planned session an activity resolved to (the read-side claim resolution of ``week_review``)."""

    model_config = _CFG

    session_id: str = Field(description="The plan-session id (s_…).")
    iso_week: str
    date: str | None = Field(
        default=None,
        description="The planned session's day (ISO date) — the activity's own day unless the match moved it.",
    )
    title: str
    purpose: str
    sport: str
    workout_type: str | None = None
    match_inferred: bool = Field(description="Linked on read (same day + sport) rather than by the sync transform.")
    session_revision: int | None = Field(
        default=None,
        description="The planned session's revision the prescription was read at; None only on a legacy row.",
    )


class Alignment(BaseModel):
    """Which evidence the segment map rests on, and what the comparator said."""

    model_config = _CFG

    basis: Literal["comparator", "comparator_laps", "bouts_only", "lengths", "laps", "none"] = Field(
        description=(
            "comparator: reps aligned to the plan by the adherence comparator over the detected bouts; "
            "comparator_laps: a graded ladder judged on the recorded laps; bouts_only: detected bouts with no "
            "plan alignment (no plan, or the comparator did not apply); lengths: pool lengths grouped into reps; "
            "laps: work laps of a lapped swim; none: no structure — one steady segment."
        )
    )
    applicable: bool = Field(description="Whether the comparator applied.")
    reason: str | None = Field(default=None, description="The comparator's reason when it did not apply.")
    verdict: str | None = None
    adherence_score: float | None = None
    target_metric: str | None = None
    notes: list[str] = Field(default_factory=list, description="The comparator's own summary notes, verbatim.")
    anchors_as_of: str = Field(
        description="The session's day on the athlete's calendar: its targets and reps read the anchors it was "
                    "scored on, from before that day's own activities.",
    )


class SessionStructure(BaseModel):
    """The segment map of one activity — the answer to ``session_structure``."""

    model_config = _CFG

    activity_key: str
    flagged: str | None = Field(default=None, description=_FLAGGED)
    date: str = Field(description="The session's day on the athlete's calendar.")
    sport: str
    total_s: int = Field(
        description="Seconds the offsets run over (the stream's extent, or the duration with no stream).",
    )
    planned: PlannedRef | None = Field(
        default=None,
        description="None when no planned session resolved to this activity.",
    )
    alignment: Alignment
    segments: list[Segment]
    missing: list[MissingStep] = Field(
        default_factory=list, description="Prescribed work steps with no executed segment (missed / not reached)."
    )
    coverage: StreamCoverage

    def segment(self, segment_id: str) -> Segment | None:
        return next((s for s in self.segments if s.id == segment_id), None)


# ── the series read ─────────────────────────────────────────────────────────


class SeriesWindow(BaseModel):
    model_config = _CFG

    ids: list[str] = Field(description="The segment ids the window was built from, as asked.")
    start_s: int
    end_s: int


class SegmentMarker(BaseModel):
    """A segment boundary inside a series window — the chart's markers."""

    model_config = _CFG

    id: str
    start_s: int
    end_s: int


class SessionSeries(BaseModel):
    """Resampled channel arrays over one window — the answer to ``session_series``."""

    model_config = _CFG

    activity_key: str
    date: str
    sport: str
    window: SeriesWindow
    step_s: int = Field(description="Seconds per served point.")
    smooth_s: int | None = Field(default=None, description="The smoothing window as requested, if any.")
    smooth_s_applied: int | None = Field(
        default=None,
        description=(
            "The centred window actually applied: the odd multiple of step_s at or above the request "
            "(a centred window has a point on each side); None when no smoothing was asked."
        ),
    )
    points: int = Field(description="Points per channel.")
    t_s: list[int] = Field(description="Each point's start offset from the stream's start, seconds.")
    channels: dict[str, list[float | None]] = Field(
        description="Channel → values, null where no sample fell in a point.",
    )
    units: dict[str, str] = Field(description="Channel → unit.")
    not_carried: list[str] = Field(
        description="Requested channels this stream does not carry (no series served, never zeros).",
    )
    segments: list[SegmentMarker] = Field(description="Every structure segment overlapping the window, clipped to it.")
    coverage: StreamCoverage


# ── the stats read ──────────────────────────────────────────────────────────

StatStatus = Literal[
    "ok",
    "not_carried",
    "no_samples",
    "insufficient_n",
    "no_target",
    "no_anchor",
    "target_not_on_channel",
    "outside_window",
    "undefined_zero_mean",
]


class Band(BaseModel):
    model_config = _CFG

    low: float | None = None
    high: float | None = None
    basis: Literal["percent_of_anchor", "zone", "offset", "explicit"]


class StatValue(BaseModel):
    """One statistic over one segment x channel."""

    model_config = _CFG

    stat: str = Field(description="The spec's key: the member plus its parameter, e.g. 'value_at(120)'.")
    status: StatStatus = Field(
        description=(
            "ok: computed; not_carried: the stream has no such channel; no_samples: no observed value in the "
            "window; insufficient_n: fewer samples than the statistic needs; no_target / no_anchor: time_in_band "
            "asked for the prescribed target and the segment has none / it does not resolve; "
            "target_not_on_channel: the target resolves on a different channel than the one asked; "
            "outside_window: value_at's t_s lies past the segment's end; undefined_zero_mean: cv over a "
            "zero mean."
        )
    )
    value: float | None = Field(
        default=None,
        description="The number (unit as labelled); seconds for the time_* members.",
    )
    values: list[float | None] | None = Field(default=None, description="quartile_means: the four quarter means.")
    counts: list[int] | None = Field(default=None, description="quartile_means: samples per quarter (n is their sum).")
    unit: str | None = Field(
        default=None,
        description="The value's unit ('%' for cv and the shares; 'unit/min' for slopes).",
    )
    fraction: float | None = Field(default=None, description="time_*: the share of OBSERVED samples that qualified.")
    band: Band | None = Field(
        default=None,
        description="time_in_band: the band that was counted, in the channel's unit.",
    )
    n: int = Field(description="Observed samples the statistic was computed over.")
    note: str | None = None


class StatRow(BaseModel):
    """Every requested statistic for one segment x channel, with the window and n they share."""

    model_config = _CFG

    segment: str
    channel: str
    start_s: int
    end_s: int
    step_s: int = Field(description="The stored bin width the samples come at.")
    bins: int = Field(description="Bins inside the window.")
    n: int = Field(description="Bins carrying a value.")
    unit: str = Field(description="The channel's unit.")
    stats: list[StatValue]


class SessionStats(BaseModel):
    """The answer to ``session_stats`` — only what was asked, per segment x channel."""

    model_config = _CFG

    activity_key: str
    flagged: str | None = Field(default=None, description=_FLAGGED)
    date: str
    sport: str
    rows: list[StatRow]
    not_carried: list[str] = Field(description="Requested channels the stream does not carry.")
    anchors_as_of: str = Field(description="The session's day, whose scored-on anchors resolve the targets.")
    coverage: StreamCoverage


# ── toolkit II: kinetics ────────────────────────────────────────────────────

KineticsStatus = Literal["ok", "not_carried", "no_samples", "insufficient_n"]

#: The verdict of a shape rule. Strings, not a nullable bool, so
#: ``indeterminate`` is a stated outcome rather than an absent key. ``not_applicable``
#: is a rest: the plateau rule reads a rep's climb, and a rest is read by its
#: recovery block instead (the MCP pivot's merge of ``session_recovery``).
PlateauVerdict = Literal["true", "false", "indeterminate", "not_applicable"]


class KineticsPoint(BaseModel):
    """A value and when it was observed — seconds from the segment's start, at the bin's centre."""

    model_config = _CFG

    value: float
    at_s: float = Field(description="Seconds after the segment's start, at the centre of the stored bin.")
    note: str | None = None


class KineticsTimeToPct(BaseModel):
    """When the value first covered ``pct`` % of the rise from the start value to the plateau."""

    model_config = _CFG

    pct: int
    at_s: float | None = Field(default=None, description="First bin centre at which it had; null when flat.")
    status: Literal["ok", "flat"] = Field(
        description="flat: the rise is below MIN_RISE_PCT of the plateau, so the times mean nothing."
    )


class KineticsOvershoot(BaseModel):
    """How far, before the tail, the value went PAST the plateau in the direction of the rise."""

    model_config = _CFG

    value: float = Field(ge=0, description="The largest excess beyond the plateau value; 0 when none.")
    at_s: float | None = Field(default=None, description="When the largest excess was observed; null when none.")


class KineticsFit(BaseModel):
    """The optional mono-exponential fit — never a replacement for the model-free numbers."""

    model_config = _CFG

    model: Literal["mono_exponential"] = "mono_exponential"
    tau_s: float | None = None
    baseline: float | None = Field(default=None, description="The fitted value at the segment's start.")
    asymptote: float | None = Field(default=None, description="The fitted value the curve approaches.")
    rmse: float | None = None
    fit_quality: Literal["good", "fair", "poor", "flat"] = Field(
        description="rmse against the fitted rise, banded by FIT_GOOD_RMSE_FRACTION / FIT_FAIR_RMSE_FRACTION."
    )
    tau_at_bound: bool = Field(
        default=False,
        description=(
            "tau landed at the search range's edge: the window is short against tau (a straight climb fits a "
            "very slow exponential), so the asymptote is an extrapolation, whatever fit_quality says."
        ),
    )
    n: int
    rule: str = Field(description="The model and the bands that decided fit_quality, printed.")
    note: str | None = None


class KineticsMeasures(BaseModel):
    """The pure part of a kinetics read: what one channel did inside one window.

    Everything is computed on the stored bins inside the window at their stored
    step; every time is a bin centre in seconds from the window's start, so a
    time is resolved no finer than the bin (``resolution_note`` says so).
    """

    model_config = _CFG

    channel: str
    unit: str
    step_s: int
    bins: int = Field(description="Stored bins inside the window.")
    n: int = Field(description="Bins carrying a value.")
    status: KineticsStatus
    start: KineticsPoint | None = Field(default=None, description="The first observed bin.")
    end: KineticsPoint | None = Field(default=None, description="The last observed bin.")
    end_minus_start: float | None = None
    plateau_value: float | None = Field(
        default=None, description="Mean over the observed bins in the tail (the last PLATEAU_TAIL_FRACTION)."
    )
    plateau_tail_from_s: float | None = Field(default=None, description="Where the tail starts.")
    plateau_tail_s: float | None = None
    plateau_n: int = Field(default=0, description="Observed bins in the tail.")
    late_slope_per_min: float | None = Field(
        default=None, description="Least-squares slope over the tail, unit per minute."
    )
    late_slope_unit: str | None = None
    plateau_from_s: float | None = Field(
        default=None,
        description=(
            "The earliest bin centre from which every later suffix of the window at least as long as the tail "
            "has |slope| within the plateau bound — at most plateau_tail_from_s whenever plateau_reached is "
            "true, and null exactly when the tail itself is not flat (plateau_reached false / indeterminate) "
            "or the segment is a rest (not_applicable)."
        ),
    )
    plateau_from_rule: str | None = None
    plateau_reached: PlateauVerdict
    decided_by: str = Field(
        description="The rule and the numbers it compared — printed, never a word about the athlete."
    )
    rise: float | None = Field(default=None, description="plateau_value − start.value (signed).")
    rise_pct_of_plateau: float | None = None
    onset_lag_s: float | None = Field(
        default=None, description="First bin centre at which the value had moved ONSET_FRACTION of the rise."
    )
    time_to_pct: list[KineticsTimeToPct] = Field(default_factory=list)
    overshoot: KineticsOvershoot | None = None
    fit: KineticsFit | None = Field(default=None, description="Only when fit=true was asked.")
    constants: dict[str, float] = Field(default_factory=dict, description="The named engineering constants applied.")
    resolution_note: str | None = None


# ── toolkit II: recovery across a rest (carried by session_kinetics) ────────

RecoveryStatus = Literal["ok", "not_carried", "no_samples"]


class RecoveryDrop(BaseModel):
    """HR at ``after_s`` seconds into the rest, and the drop from the preceding rep's end value."""

    model_config = _CFG

    after_s: int
    at_s: float | None = Field(
        default=None,
        description="The centre of the bin read for after_s (the rest's bin containing it, else its last).",
    )
    value: float | None = None
    drop: float | None = Field(default=None, description="rep_end.value − value; positive when HR fell.")
    status: Literal["ok", "no_samples", "outside_window", "not_carried", "no_end_value"]


class RecoveryDuration(BaseModel):
    model_config = _CFG

    observed_s: int
    prescribed_s: float | None = None
    delta_s: float | None = Field(default=None, description="observed − prescribed.")
    status: Literal["ok", "no_target", "no_prescribed_duration"]


class RestRecovery(BaseModel):
    """What HR did across one rest — the block ``session_kinetics`` attaches when it
    reads a rest's ``hr`` (it was the ``session_recovery`` read until the MCP pivot).

    The rest's window, bins, step and coverage are the kinetics envelope's own; this
    block carries what is about the rest between two reps, and its own
    ``resolution_note`` — how a drop is read, which the envelope's note does not say.
    """

    model_config = _CFG

    status: RecoveryStatus
    preceding_rep: str | None = Field(
        default=None, description="The rep the rest follows (rep:N / work:N / unmatched:N)."
    )
    rep_end: KineticsPoint | None = Field(
        default=None, description="The rep's last OBSERVED bin; the note says when the last bin was a gap."
    )
    hrr: list[RecoveryDrop]
    nadir: KineticsPoint | None = Field(
        default=None, description="The lowest value in the rest, at_s from the rest's start."
    )
    next_rep: str | None = None
    next_rep_start: KineticsPoint | None = Field(default=None, description="The next rep's first observed bin.")
    duration: RecoveryDuration
    resolution_note: str | None = Field(default=None, description="How the drops were read off the stored bins.")


class SessionKinetics(KineticsMeasures):
    """The answer to ``session_kinetics`` — the measures plus the segment they were taken over.

    On a rest (``rest:N`` / ``recovery:N``) ``plateau_reached`` is ``not_applicable``
    and, on ``hr``, ``recovery`` carries what HR did across it.
    """

    activity_key: str
    date: str
    sport: str
    segment: SegmentMarker
    target: PrescribedTarget | None = Field(default=None, description="The segment's prescribed step, if any.")
    recovery: RestRecovery | None = Field(
        default=None, description="A rest read on hr: the drop from the rep before it, the nadir, the next rep.",
    )
    coverage: StreamCoverage


# ── toolkit II: compare ─────────────────────────────────────────────────────


class CompareSide(BaseModel):
    """One side of a comparison: the segment, its target, its anchors that day and its stats."""

    model_config = _CFG

    activity_key: str
    date: str
    sport: str
    segment: SegmentMarker
    kind: str | None = Field(default=None, description="The segment's kind; null for a t:START-END span.")
    target: PrescribedTarget | None = None
    outcome: str | None = None
    anchors_as_of: str = Field(description="The session's own day, whose scored-on anchors resolve its targets.")
    anchors: dict[str, float] = Field(
        description="The anchors the session was scored on that day, by the names thresholds gives them."
    )
    anchor_status: dict[str, AnchorAdmission] | None = Field(
        default=None, description="Each of anchors that is not fresh, by name. " + _ADMISSION,
    )
    not_carried: list[str]
    rows: list[StatRow]
    coverage: StreamCoverage


class StatDelta(BaseModel):
    """``b − a`` for one statistic on one channel; both sides' statuses travel with it."""

    model_config = _CFG

    channel: str
    stat: str
    unit: str | None = None
    a: float | None = None
    b: float | None = None
    delta: float | None = None
    a_values: list[float | None] | None = None
    b_values: list[float | None] | None = None
    delta_values: list[float | None] | None = None
    a_status: str
    b_status: str
    status: Literal["ok", "unavailable"]


class MatchedPowerSide(BaseModel):
    model_config = _CFG

    mean_hr: float | None = None
    n: int = Field(description="Bins whose power fell inside the matched band and carried an HR value.")
    status: Literal["ok", "insufficient_n", "no_samples", "not_carried", "no_reference"] = Field(
        description=(
            "no_reference: this side carries power and HR but side a's reference power does not exist "
            "(a lacks a power stream, or has no power sample in its segment)."
        )
    )


class MatchedPowerHr(BaseModel):
    """Mean HR over the bins where power sat within ±MATCHED_POWER_TOLERANCE_PCT of side a's mean power."""

    model_config = _CFG

    reference_power: float | None = Field(default=None, description="Side a's mean power over its observed bins.")
    tolerance_pct: float
    band: Band | None = None
    a: MatchedPowerSide
    b: MatchedPowerSide
    delta: float | None = Field(default=None, description="b.mean_hr − a.mean_hr when both are ok.")
    status: Literal["ok", "unavailable"]
    rule: str


class SessionCompare(BaseModel):
    """The answer to ``session_compare``."""

    model_config = _CFG

    same_session: bool
    a: CompareSide
    b: CompareSide
    channels: list[str]
    deltas: list[StatDelta]
    hr_at_matched_power: MatchedPowerHr
    anchors_differ: list[str] = Field(
        description="Anchor names whose value in force differs between the two sides' days (empty in one session)."
    )


# ── toolkit II: history ─────────────────────────────────────────────────────

SignatureBasis = Literal["plan", "intent", "none"]

#: The signature string's field count — ``sport|basis:label|structure|Nx|work=band|rest=band|target=mode``.
SIGNATURE_FIELDS = 7


class StructureSignature(BaseModel):
    """The structure signature — the pure key two sessions match on.

    ``sport`` and, from the PLAN when the activity resolved to one: the
    ``workout_type`` as the label, the flattened work-step count, the band of
    the median work-step duration (or distance), the band of the median rest
    between work steps, and the first work step's targeting mode. Unplanned:
    the ``session_intent`` primary label and the detector's structure, with
    the count and bands taken from the stored bouts (a continuous session's
    ``work`` band is its whole duration). The bands are named engineering
    ladders (``signature.py``), not physiological classes.
    """

    model_config = _CFG

    sport: str
    basis: SignatureBasis
    label: str = Field(description="plan: general_info.workout_type; intent: session_intent.primary.")
    structure: str = Field(description="plan: intervals | continuous | no_work; intent: the detector's label.")
    work_steps: int
    work_band: str
    rest_band: str
    targeting: str = Field(
        description="plan: percent:<anchor> | zone:<anchor> | offset:<anchor> | rpe | none; intent: none."
    )
    string: str = Field(description="The printed form every result carries and the signature selector takes.")


class HistoryWindow(BaseModel):
    model_config = _CFG

    from_date: str
    to_date: str
    months: int


class HistoryAnchors(BaseModel):
    model_config = _CFG

    as_of: str
    values: dict[str, float] = Field(
        description="The anchors the session was scored on that day, named as thresholds names them, in its "
                    "canonical units."
    )
    status: dict[str, AnchorAdmission] | None = Field(
        default=None, description="Each of values that is not fresh, by name. " + _ADMISSION,
    )


class HistorySummary(BaseModel):
    """One line built from session_stats over the match's rep segments — the numbers beside it."""

    model_config = _CFG

    segments: list[str]
    reps: int
    output_channel: str | None = None
    output_unit: str | None = None
    output_mean: float | None = None
    output_n: int = 0
    hr_mean: float | None = None
    hr_n: int = 0
    in_band_s: float | None = None
    in_band_share: float | None = None
    in_band_status: str
    line: str


class HistoryMatch(BaseModel):
    """One comparable past session."""

    model_config = _CFG

    activity_key: str
    id: str
    date: str
    iso_week: str
    sport: str
    title: str | None = None
    minutes: int
    load: float | None = None
    days_before: int | None = Field(default=None, description="Days before the subject session (activity_key form).")
    signature: str
    basis: SignatureBasis
    planned: PlannedRef | None = None
    intent: dict[str, Any] | None = Field(default=None, description="session_intent's primary and structure.")
    anchors: HistoryAnchors
    conditions: dict[str, Any] = Field(description="The environment resolver's ObservedConditions, verbatim.")
    has_stream: bool
    summary: HistorySummary


class SessionHistory(BaseModel):
    """The answer to ``session_history``."""

    model_config = _CFG

    subject_activity_key: str | None = Field(default=None, description="The subject (activity_key form).")
    subject_date: str | None = None
    as_of: str | None = Field(default=None, description="The pinned day (signature form).")
    signature: StructureSignature
    window: HistoryWindow
    candidates: int = Field(description="Activities of the sport inside the window that were signed.")
    matched: int = Field(description="Of those, how many carry the signature (before the bound).")
    matches: list[HistoryMatch] = Field(description="Newest first, at most max_matches.")
    truncated: bool
    max_matches: int
    not_carried: list[str]
    flagged_left_out: list[str] | None = Field(
        default=None,
        description="The activity_keys of recordings flagged as a glitch left out before signing (WP34); "
        "absent when there are none.",
    )


# ── the context read ────────────────────────────────────────────────────────

#: Where a section of the context came from, named for the READ, so a caller can go
#: back to the same surface: ``plan_week`` = the week's planned sessions,
#: ``activities`` = the activity mirror, ``activity_stream`` = the stored stream,
#: ``wellness`` = the wellness observations, ``session_report`` = the post-session
#: record, ``interactions`` = the athlete's session comments, ``session_history`` =
#: the comparable past sessions the ``comparables`` slot is filled from, ``clock`` =
#: the athlete day the read was pinned to.
ProvenanceKind = Literal[
    "plan_week",
    "activities",
    "activity_stream",
    "wellness",
    "session_report",
    "interactions",
    "session_history",
    "clock",
]


class BriefProvenance(BaseModel):
    """One read a section drew on: which surface (``kind``), which revision (``ref``), as of
    when (``as_of``), and an optional one-line ``note``."""

    model_config = _CFG

    kind: ProvenanceKind
    ref: str = Field(min_length=1, description="Revision-bearing reference: '2026-W38@3', 'activity_results:<key>', "
                                               "'session_comments:<session id>'.")
    as_of: dt.date = Field(description="The athlete-calendar day the read was taken for.")
    note: str | None = Field(default=None, description="Optional one-line note about the read.")


#: A start time as the context serves it: the athlete's clock, with the offset, so an ISO
#: reader takes the instant it is. The naive UTC clock face it served read as local time,
#: one to two hours early in Copenhagen (bug hunt BH-38).
_STARTED_AT = ("The start on the athlete's clock, ISO 8601 with its UTC offset; absent for a self-report given no "
               "clock time.")


class ContextActivity(BaseModel):
    """The executed activity's identity, load and conditions. Its device facts (HR,
    power, intervals, sensor, RPE column, anomalies) are ``activity_detail``'s."""

    model_config = _CFG

    activity_key: str
    flagged: str | None = Field(default=None, description=_FLAGGED)
    date: str
    started_at: str | None = Field(default=None, description=_STARTED_AT)
    sport: str
    title: str | None = None
    minutes: int
    distance_km: float | None = None
    load: float | None = None
    load_basis: str | None = None
    # Kept beside the identity (a recorded deviation from the pivot's trim): the
    # comparables each carry their conditions, and activity_detail serves the stored
    # weather numbers, not this resolved state — without it the subject would be the
    # one session in the read whose conditions are unknown. The SAME read as each
    # comparable's (``history.conditions_of``); never the stored ``conditions``
    # column, which gap 13 retired as a read (``{"indoor": true}`` or nothing).
    conditions: dict[str, Any] = Field(
        description="The environment resolver's ObservedConditions: the weather, or the named reason there is none.",
    )
    provenance: list[BriefProvenance]


class ContextPlanned(BaseModel):
    """The matched planned session with its purpose and its whole prescription."""

    model_config = _CFG

    session_id: str
    iso_week: str
    session_revision: int | None = Field(
        default=None, description="The session's revision the prescription was read at; None only on a legacy row."
    )
    day: str
    date: str
    title: str
    purpose: str
    sport: str
    workout_type: str | None = None
    difficulty: int | None = None
    key: bool = Field(description=f"A key session: {KEY_SESSION_RULE}.")
    estimated_minutes: float | None = None
    match_inferred: bool
    # The whole sport-specific prescription (D275): it carried only general_info and
    # session_structure, so a strength session lost its blocks, an `other` session all of
    # it, and every sport its description and fuelling dose.
    prescription: dict[str, Any] = Field(
        description="The session's whole prescription, verbatim: description, general_info, session_structure or "
        "a strength session's blocks, fuelling; an other session's activity_type, effort and duration_minutes.",
    )
    provenance: list[BriefProvenance]


class ContextOtherSession(BaseModel):
    model_config = _CFG

    session_id: str | None = None
    sport: str
    title: str
    purpose: str
    estimated_minutes: float | None = None
    executed: bool
    matched_activity_key: str | None = None


class ContextOtherActivity(BaseModel):
    model_config = _CFG

    activity_key: str
    sport: str
    started_at: str | None = Field(default=None, description=_STARTED_AT)
    minutes: int
    load: float | None = None
    matched_session_id: str | None = None


class ContextDay(BaseModel):
    """The day around the session: the other planned sessions and the other executed activities."""

    model_config = _CFG

    date: str
    weekday: str
    other_planned: list[ContextOtherSession]
    other_activities: list[ContextOtherActivity]
    provenance: list[BriefProvenance]


class SportLoad(BaseModel):
    model_config = _CFG

    sport: str
    sessions: int
    minutes: int
    load: float | None = Field(
        default=None, description="Sum of load_score over the sessions that carry one; None when none does."
    )
    sessions_without_load: int


class ContextPriorLoad(BaseModel):
    """Executed load per sport over the hours before the session started."""

    model_config = _CFG

    hours: int
    from_utc: str
    to_utc: str
    by_sport: list[SportLoad]
    total_load: float | None = None
    provenance: list[BriefProvenance]


class WellnessMetricValue(BaseModel):
    model_config = _CFG

    metric: str
    observed_value: float | None = None
    chronic_median: float | None = None
    z_chronic: float | None = None
    deviation_chronic: str | None = None


class ContextEvening(BaseModel):
    """The last session to end the evening before a morning, and that night's habitual sleep onset
    (``evening_finish.evening_before``, WORKLOG D237)."""

    model_config = _CFG

    activity_key: str
    sport: str
    workout_type: str | None = Field(default=None, description="The linked planned session's workout type.")
    minutes: int
    ended_at: str = Field(description="Its end on the athlete's clock, with the offset: its start plus the longer "
                          "of its minutes and its elapsed time.")
    habitual_onset: str | None = Field(
        default=None, description="The night's habitual sleep onset, HH:MM on the athlete's clock: the median sleep "
        "start of the 28 nights before, a recorded illness's left out; absent with fewer than 14.",
    )


class ContextWellnessDay(BaseModel):
    """One day's block of metrics, each against the athlete's chronic median."""

    model_config = _CFG

    date: str
    status: Literal["observed", "not_observed"]
    metrics: list[WellnessMetricValue] = Field(default_factory=list)
    statuses: dict[str, int] = Field(
        default_factory=dict,
        description="Recorded observation statuses of the block's metrics on the day, counted.",
    )
    note: str | None = None
    evening_before: ContextEvening | None = Field(
        default=None,
        description="The last session to end from the day before's noon to the night's sleep start, a log with no "
        "clock time left out; absent when none.",
    )


class ContextIllness(BaseModel):
    """A recorded illness in the 28 days to the session's day, the brief's window: its id and days, no text."""

    model_config = _CFG

    id: str
    first_day: str
    last_day: str = Field(description="Its last day with symptoms; open while it runs; not stated when undated.")
    days_before: int | None = Field(
        default=None, description="Days from its last day to the session's, when it closed before that day.",
    )
    activities_since: int | None = Field(
        default=None, description="Activities on the days after its last day and before the session's, when it "
        "closed before.",
    )


class ContextWellness(BaseModel):
    """The overnight readings around the session: the morning of it and the morning after."""

    model_config = _CFG

    morning_of: ContextWellnessDay = Field(
        description="The overnight readings of the session's day: HRV, resting HR, sleep duration.",
    )
    morning_after: ContextWellnessDay = Field(description="The same readings on the day after.")
    illnesses: list[ContextIllness] = Field(
        default_factory=list, description="The recorded illnesses in the 28 days to the session's day.",
    )
    illnesses_note: str | None = Field(default=None, description="Present when illness could not be read.")
    provenance: list[BriefProvenance]


class ContextComment(BaseModel):
    model_config = _CFG

    id: int
    created_at: str
    body: str


#: Where a rating the record does not hold came from (``efficiency.EffortSource`` without the record's own).
_EFFORT_SOURCE = "athlete_log (a self-report's own log) or watch (the watch's prompt)."


class ContextAthleteWords(BaseModel):
    """What the athlete said about this session, verbatim, from every channel that holds it."""

    model_config = _CFG

    session_report: dict[str, Any] | None = Field(
        default=None,
        description="The post-session record, as shown; its fuelling block carries the matched session's "
        "prescribed dose first, as `prescribed`, when the session prescribes one.",
    )
    # The ratings the record does not hold, as week_review(detail)'s `report` serves them
    # (`efficiency.effort_beyond_record`, D275): the watch's or a self-report's log.
    rpe: float | None = Field(default=None, description="1-10, where the record holds no session_rpe.")
    rpe_source: str | None = Field(default=None, description=_EFFORT_SOURCE)
    watch_rpe: float | None = Field(default=None, description="The watch's 1-10 rating, where it differs from the "
                                    "rating that wins.")
    feel: int | None = Field(default=None, description="1-5, where the record holds no feel.")
    feel_source: str | None = Field(default=None, description=_EFFORT_SOURCE)
    athlete_notes: str | None = Field(default=None, description="Notes stored on the activity row itself.")
    comments: list[ContextComment] = Field(description="Comments on the matched planned session, oldest first.")
    provenance: list[BriefProvenance]


class ContextComparables(BaseModel):
    """The last comparable sessions — filled from ``session_history`` (#321): the
    subject's structure signature, the window searched, and the newest
    ``CONTEXT_COMPARABLES`` matches, each with the anchors in force that day, its
    conditions and a one-line stats summary. ``status`` stays two-valued so an
    empty ``sessions`` under ``carried`` reads "no comparable session in the
    window", never "not looked".
    """

    model_config = _CFG

    status: Literal["not_carried", "carried"]
    note: str
    signature: str | None = None
    window: HistoryWindow | None = None
    candidates: int = 0
    matched: int = 0
    sessions: list[HistoryMatch] = Field(default_factory=list)
    truncated: bool = False
    provenance: list[BriefProvenance] = Field(default_factory=list)
    #: The count sentence for recordings flagged as a glitch left out of the window (WP34); absent when none.
    flagged_left_out: str | None = None


class SessionContext(BaseModel):
    """Everything the analyst needs before touching a stream — the answer to ``session_context``."""

    model_config = _CFG

    activity_key: str
    as_of: str = Field(description="The athlete-calendar day the read was pinned to.")
    activity: ContextActivity
    planned: ContextPlanned | None = Field(
        default=None,
        description="None when no planned session resolved to this activity.",
    )
    planned_note: str | None = Field(default=None, description="Why `planned` is None, when it is.")
    day: ContextDay
    prior_load: ContextPriorLoad
    wellness: ContextWellness
    athlete_words: ContextAthleteWords
    comparables: ContextComparables
    coverage: StreamCoverage
    reads: list[BriefProvenance] = Field(description="Every read composed, once, in section order.")
    not_carried: list[str] = Field(description="What this read leaves to other reads, named.")
