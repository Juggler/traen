"""Pydantic output models for the `plan_audit` tool."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from traen.analytics.audit.baselines import DistanceReference, PreviousWeekBasis
from traen.analytics.threshold_state.models import AnchorUse
from traen.plan.validation import SubmissionBlocker

_CFG = ConfigDict(extra="forbid")

#: THE flag vocabulary — every code an audit section may raise (issue #357), and every
#: code ``plan_audit`` publishes (the MCP pivot's D4). One registry, enforced where the
#: flags are BUILT: ``AuditFlag.code`` is this type, so a section that raises a code
#: missing here fails at construction rather than drifting past a list nobody re-reads.
#: Of the load-change checks only the running spike is here, the one the evidence supports
#: (Frandsen et al. 2025); the other three judge a session against its own structure or
#: its anchor. None of them is a gate. Grouped by the section that owns each code. (The
#: week audit's own codes went with it in the 2026-10 cleanup; the sections' thirteen
#: doctrine flags, which the published audit never served, in WP30 step 6.)
FlagCode = Literal[
    # ramp
    "LONG_RUN_SPIKE",
    # anchors
    "STALE_ANCHOR_TARGETS",
    # prescription (session stimulus W1a): a declared workout_type the structure contradicts;
    # (W2a) heart rate targeted on short reps or above threshold
    "WORKOUT_TYPE_MISMATCH", "HR_TARGET_UNSUITABLE",
]


#: WHICH exposures a section's numbers — and its messages — are counted over.
#:
#: The sections gave different answers, and none of them used to say so
#: (issue #268). That silence is what let a coach read a real time-budget
#: warning as a commute artefact, and read a rhythm gap between *authored* rides
#: as an athlete who had not been on a bike for a week:
#:
#: * ``authored_only`` — sessions the coach wrote, and nothing else. Spacing and
#:   recovery: a standing commitment is not a session, has no prescription, and
#:   cannot satisfy a spacing or a quality rule.
#: * ``authored_and_commitments`` — authored sessions PLUS every declared
#:   commitment occurrence. The ramp, because it compares planned volume against
#:   a 28-day EXECUTED baseline that already contains every commute ride.
#: * ``recorded_then_authored`` — the recorded activities before the athlete's
#:   today, then the authored sessions from today on. The training days in a row
#:   alone (``RecoverySection.max_consecutive_training_days_scope``): a run of
#:   days reaches back past the plan, into what was done.
#:
#: None of these is a coaching rule and none of them changed with this label —
#: the arithmetic is gap 22's and #259's. What changed is that each section now
#: states which one it is on.
ExposureScope = Literal["authored_only", "authored_and_commitments", "recorded_then_authored"]


class AuditFlag(BaseModel):
    """One advisory coaching finding — a judgment the COACH owns. Blocks nothing.

    The axis that keeps the findings apart is **whose call is it**:

    * a flag (this type) — the COACH's. A long-run spike, a label its structure
      contradicts, a heart-rate target that cannot measure the work, a stale
      anchor: history and structure, weighed against the athlete in front of you.
    * a contradiction of something the ATHLETE declared about their own life (the
      hours a date holds): never a flag, because accepting it does not create the
      time (issue #259). No code scores one since WP29 step 6c.
    * a :class:`~traen.plan.validation.SubmissionBlocker` — the STORE's. A
      refusal a put WILL raise on this content.

    Nothing is listed twice. A finding that lands in the wrong list is worse
    than a missing one: it tells its reader they may settle something that is
    not theirs to settle.
    """

    model_config = _CFG
    code: FlagCode
    severity: Literal["info", "warning"]
    message: str
    session_ids: list[str] = Field(default_factory=list)
    #: The dates of the sessions the flag names, a drafted one without an id too. Read by the session
    #: write's answer (``traen.coach.dose``'s ``audit_flags``); left out of plan_audit's dump.
    dates: list[dt.date] = Field(default_factory=list, exclude=True)


class PlannedRunDistance(BaseModel):
    """The planned run of a week with the longest estimated distance (``forecast.distance.estimate_distance``):
    its date and id (None for a drafted one), its km unrounded, the rungs that read it and the speed book's
    window when they read laps."""

    model_config = _CFG
    date: dt.date
    session_id: str | None = None
    km: float
    method: str
    window_days: int | None = None
    #: Whether it is also the week's longest run by minutes, the run the spike by minutes is about.
    longest_by_minutes: bool = True


class SpikeDistance(BaseModel):
    """The running spike's distance basis (E-S07's construct, E-S210): the week's farthest planned run by
    its estimate against the 30-day longest by distance. ``planned`` is None when the week's longest run
    by minutes has no estimate: ``missing`` says which run and why (``no estimate for the 2026-12-13 run (an
    open step)``)."""

    model_config = _CFG
    planned: PlannedRunDistance | None = None
    missing: str | None = None
    reference: DistanceReference = Field(default_factory=DistanceReference)


class SportRamp(BaseModel):
    """Planned-vs-history load facts for one sport, on the RAMP's exposure scope.

    ``planned_minutes``, ``planned_tss`` and ``session_count`` are TOTAL
    EXPOSURE — authored sessions plus every declared commitment occurrence — and
    that is deliberate (gap 22): they are held against a 28-day executed
    baseline which already contains every commute ride, so counting them on one
    side only made every week read as a volume drop in proportion to how much of
    the athlete's riding is commuting. What was missing is the SPLIT, which is
    how one authored ride reads as eleven sessions with nothing saying why
    (issue #268). Each total therefore carries its two halves beside it.
    """

    model_config = _CFG
    sport: str
    planned_minutes: float
    planned_tss: float
    session_count: int
    # The two halves of `planned_minutes`, and of `session_count`. They sum
    # exactly; neither is a correction of the total.
    authored_minutes: float = 0.0
    commitment_minutes: float = 0.0
    authored_session_count: int = 0
    commitment_occurrence_count: int = 0
    #: The part of `commitment_minutes` the athlete declared CONSUMES training
    #: time — the only part availability charges the day for. NOT the same
    #: quantity as `DayAvailability.commitment_minutes`, which is that
    #: budget-consuming subset for one date; this is the sport's whole week.
    #: Zero beside a large `commitment_minutes` is the ordinary commute case,
    #: and it is what says an over-budget day is authored training.
    commitment_minutes_on_budget: float = 0.0
    prev_week_minutes: float | None = None
    #: The same split for the previous week. Both weeks carry commitments or neither
    #: does — otherwise the comparison reads a step change on whichever week the
    #: commitment happened to be declared in. No ratio of the two (E-S20, WORKLOG D227).
    prev_week_authored_minutes: float | None = None
    prev_week_commitment_minutes: float | None = None
    #: The sport's executed weekly average over 28 days, as context. Deliberately
    #: never divided into the planned week: that ratio is the ACWR (G5, card 14).
    baseline_weekly_minutes_28d: float | None = None
    #: On a week after today (``baseline_planned_days`` set): the executed weekly average of the 28 days ending
    #: today, beside the projected one above, which holds the plan (E-S137; WORKLOG D243).
    executed_weekly_minutes_28d: float | None = None
    longest_planned_minutes: float | None = None
    longest_executed_minutes_30d: float | None = None
    #: Set on a week after today, whose baseline is projected (E-S137): how many of the 28
    #: days are planned, assumed done as written, and the longest authored planned run in
    #: the 30-day window. The 28-day average and the spike reference then hold them; the
    #: executed longest above stops at today.
    baseline_planned_days: int | None = None
    longest_planned_minutes_30d: float | None = None
    #: Completed executed ISO weeks (of the 52 before the audited week, or before today's
    #: week, whichever is earlier) with more minutes than planned.
    weeks_higher_in_52: int | None = None
    # ── read by the session write's answer (``traen.coach.dose``), left out of plan_audit's dump ──
    #: The 30-day longest the spike is measured against: executed, or projected on a week after
    #: today (the executed longest above, or the longest planned run of the window if longer).
    longest_minutes_30d: float | None = Field(default=None, exclude=True)
    #: The day of the executed longest above; of equal ones the oldest.
    longest_executed_day_30d: dt.date | None = Field(default=None, exclude=True)
    #: The day of ``longest_planned_minutes_30d``, on a projected baseline.
    longest_planned_day_30d: dt.date | None = Field(default=None, exclude=True)
    #: The previous week's minutes read as ``RampSection.prev_week_basis`` says (every recorded
    #: activity before today, the plan after it), not its stored plan: a week with no stored
    #: session the athlete trained in has them (``baselines.previous_week``).
    prev_week_done_minutes: float | None = Field(default=None, exclude=True)
    #: ``planned_tss`` by what each part stands on: ``power``, ``hr``, ``pace``, ``rpe``, ``open``
    #: (a bout with no target, read at the open default), ``flat`` (a swim's or strength
    #: session's flat rate) and ``commitment`` (a commitment's declared load); E-S100.
    planned_load_by_basis: dict[str, float] = Field(default_factory=dict, exclude=True)
    #: The run's spike by distance beside the minutes (:class:`SpikeDistance`); None for another sport, or
    #: when the audit was handed no planned distances.
    spike_distance: SpikeDistance | None = Field(default=None, exclude=True)


class RampSection(BaseModel):
    model_config = _CFG
    #: Total exposure: authored sessions AND declared commitment occurrences.
    exposure_scope: ExposureScope = "authored_and_commitments"
    total_planned_minutes: float
    total_planned_tss: float
    #: The two halves of `total_planned_minutes`, so the total never has to be
    #: reverse-engineered from the per-sport rows.
    total_authored_minutes: float = 0.0
    total_commitment_minutes: float = 0.0
    prev_week_total_minutes: float | None = None
    sports: list[SportRamp] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    # ── read by the session write's answer (``traen.coach.dose``), left out of plan_audit's dump ──
    #: How each sport's ``prev_week_done_minutes`` was read (``baselines.previous_week``).
    prev_week_basis: PreviousWeekBasis | None = Field(default=None, exclude=True)
    #: The authored sessions whose load is estimated at low confidence for a reason other than a
    #: swim's flat rate (``SessionEstimate.doubtful``), of ``authored_sessions``.
    low_confidence_sessions: int = Field(default=0, exclude=True)
    authored_sessions: int = Field(default=0, exclude=True)
    #: Those sessions' reasons (``SessionEstimate.reason``, split at commas, the swim flat rate left
    #: out), each counted once per session.
    low_confidence_reasons: dict[str, int] = Field(default_factory=dict, exclude=True)
    #: The swims whose only low-confidence reason is the flat rate, not counted above.
    flat_rate_swims: int = Field(default=0, exclude=True)


class ZoneMinutes(BaseModel):
    model_config = _CFG
    zone: str
    minutes: float


class SportDistribution(BaseModel):
    model_config = _CFG
    sport: str
    zones: list[ZoneMinutes] = Field(default_factory=list)
    low_minutes: float = 0.0
    mid_minutes: float = 0.0
    high_minutes: float = 0.0
    unresolved_minutes: float = 0.0
    #: Of the minutes above, those resolved by the RPE or open fallback (the distribution's ladder,
    #: steps 3 and 4). Read by the session write's answer; left out of plan_audit's dump.
    fallback_minutes: float = Field(default=0.0, exclude=True)


class DistributionSection(BaseModel):
    """Planned time-in-zone for the week's endurance sessions."""

    model_config = _CFG
    #: Authored sessions only: time-in-zone is resolved from a prescription's
    #: intensity targets, and a standing commitment has none to resolve.
    exposure_scope: ExposureScope = "authored_only"
    sports: list[SportDistribution] = Field(default_factory=list)
    low_share: float | None = None  # of resolved run/bike/swim minutes
    mid_share: float | None = None
    high_share: float | None = None
    excluded_minutes: float = 0.0  # strength/other planned minutes (no zones)
    confidence: Literal["ok", "low"] = "ok"
    notes: list[str] = Field(default_factory=list)


class PrescriptionRow(BaseModel):
    """One run, bike or swim session's prescription analysis, compact (session stimulus
    W1a). What the session prescribes under the app's conventions — its expected
    stimulus — never what it does to the athlete. The full analysis is
    ``traen.analytics.prescription.PrescriptionAnalysis``; this row is its readout, kept
    near 250 characters because the weekly reads the audit twice per run."""

    model_config = _CFG
    session_id: str | None = None
    day: str
    workout_type: str | None = None
    #: The class the structure computes to under the band reader's rules; None when
    #: nothing could be read (``resolution`` says why).
    computed: str | None = None
    resolution: Literal["clean", "approximate", "unresolved"]
    check: Literal["compatible", "mismatch", "not_checkable", "not_checked"]
    #: The effective intensity and what set it: "hard by structure", "quality by label",
    #: "easy by both" (the stricter of the label's and the structure's word).
    effective: str
    #: Minutes per domain and per label band, and the three-zone shares:
    #: "low 25 mid 24; endurance 25 threshold 24; 51/49/0%".
    minutes: str
    #: The work: "5x4min@1.15 r4min"; fractions of the bout's anchor, RPE or open.
    work: str | None = None
    #: The mismatch arithmetic, why the session was not checked, the seam note, what its
    #: short work reads, or why the structure made it hard; led by "mixed anchors" when
    #: its bouts name more than one anchor.
    note: str | None = None
    #: Why the session is key ("hard by structure", "linked 'Long run'", "difficulty 7"),
    #: by ``plan_vocabulary.key_session_reasons`` over its derived effective intensity; None
    #: when it is not key (session stimulus W1b, decision D1).
    key: str | None = None


class KeySessionRef(BaseModel):
    """A key session with no prescription row (a strength session linked to the block, or at
    difficulty 7 or more) and why it is key. The rows carry the rest in ``key``, so together
    the draft audit lists every key session before the put (session stimulus W1 item 5)."""

    model_config = _CFG
    session_id: str | None = None
    day: str
    #: "hard by structure", "linked 'Long run'", "hard type vo2max", "test", "difficulty 7".
    why: str


class PrescriptionSection(BaseModel):
    """What each run, bike and swim session prescribes, and whether its declared
    ``workout_type`` fits (session stimulus W1a). One row per session; a key session's row
    says why it is key, and ``other_key_sessions`` lists the key sessions with no row (W1b)."""

    model_config = _CFG
    #: Authored sessions only: a commitment has no prescription to analyse.
    exposure_scope: ExposureScope = "authored_only"
    sessions: list[PrescriptionRow] = Field(default_factory=list)
    #: None when there are none, so the payload carries nothing for them.
    other_key_sessions: list[KeySessionRef] | None = None


class HardSessionRef(BaseModel):
    model_config = _CFG
    session_id: str | None = None
    title: str
    sport: str
    date: dt.date
    workout_type: str
    from_previous_week: bool = False


class SpacingSection(BaseModel):
    """The hard sessions of the week and the seam before it, over AUTHORED sessions only.

    A standing commitment is not a session: it has no prescription, no
    intensity target and no structure, so it cannot be a hard session and cannot
    satisfy a quality requirement. It is
    never written into the timeline and never will be (gap 22) — writing one in
    would be fabricating a structured workout out of a declaration.
    """

    model_config = _CFG
    #: Authored sessions only — see the class docstring.
    exposure_scope: ExposureScope = "authored_only"
    hard_sessions: list[HardSessionRef] = Field(default_factory=list)
    seam_considered: bool = False  # the previous week holds a stored session
    notes: list[str] = Field(default_factory=list)
    #: The audited week's quality sessions that are not hard (bike sweet spot and tempo, run tempo,
    #: WORKLOG D255(a): the recovery section's quality count less its hard count), dated. Read by
    #: the session write's answer; left out of plan_audit's dump.
    quality_sessions: list[HardSessionRef] = Field(default_factory=list, exclude=True)
    #: Hard sessions, fewest days apart (seam included): the fewest calendar days from one hard
    #: session to the next, the later one in the audited week, so Tuesday to Wednesday is 1 and
    #: Tuesday to Thursday 2; the seam (the previous week's last hard session to this week's first)
    #: counts and the previous week's own pairs do not; 0 for two on one day, None with no such pair
    #: (E-S22). Read by the session write's answer; left out of plan_audit's dump.
    min_hard_gap_days: int | None = Field(default=None, exclude=True)


class DaySession(BaseModel):
    """One authored session on a planned day, as the session write's answer prints it."""

    model_config = _CFG
    sport: str
    #: Planned minutes; None where the duration could not be derived (``unresolved_duration``).
    minutes: float | None = None
    #: The effective intensity class (``validation.effective_intensity``) of a run, ride or swim;
    #: None for strength and other, which no workout type classes.
    intensity: Literal["hard", "quality", "easy"] | None = None
    workout_type: str | None = None
    #: A strength session's authored difficulty (1 to 10).
    difficulty: int | None = None
    rehab: bool = False
    #: ``done`` when an activity matched it (``executed_sessions``), ``missed`` on a day before
    #: today with none; None for one still planned.
    status: Literal["done", "missed"] | None = None


class DayCommitment(BaseModel):
    """One standing commitment's occurrence on a planned day: never a session, named apart."""

    model_config = _CFG
    sport: str
    minutes: float


class PlannedDay(BaseModel):
    """One day of an audited week as planned: its authored sessions and commitment occurrences, in
    order, the minutes and the estimated load of both, and whether it is a rest day (no session that
    makes a training day, ``recovery.is_training_session``)."""

    model_config = _CFG
    date: dt.date
    rest: bool
    sessions: list[DaySession] = Field(default_factory=list)
    commitments: list[DayCommitment] = Field(default_factory=list)
    minutes: float = 0.0
    load: float = 0.0

    @property
    def lower_bound(self) -> bool:
        """Whether ``minutes`` and ``load`` are lower bounds: a session's duration is unresolved, so it
        adds no minutes and its load only what resolved (``common.session_minutes``)."""
        return any(s.minutes is None for s in self.sessions)


class RecoverySection(BaseModel):
    """Recovery shape, with the two intensity counts kept apart (issue #227).

    `hard_count_*` is the RECOVERY-COST count: the sessions validate's
    CONSECUTIVE_HARD_SESSIONS (consecutive days within one week) is about.
    `quality_count_*` is the PHASE-STIMULUS count — hard plus the sub-threshold
    quality types (bike sweet spot and tempo, run tempo: ``validation.QUALITY_BY_SPORT``,
    WORKLOG D255(a)) — and is what "did this week train anything"
    is answered from. A sweet-spot week reads 0 hard / 1 quality,
    and is not an easy week. Neither is the share of time above threshold; that
    is zone minutes on `DistributionSection`.
    """

    model_config = _CFG
    #: Authored sessions only. Every count below but `max_consecutive_training_days`
    #: answers "what did the coach plan", never "what will the athlete do" — the ramp
    #: answers that, on a different scope, and the two were being read as one (issue #268).
    exposure_scope: ExposureScope = "authored_only"
    #: Days with no authored session that makes a training day (the rule: ``recovery``'s module
    #: docstring, WORKLOG D223). A day here may still carry a standing commitment;
    #: `rest_days_with_commitments` counts how many do.
    rest_days: int
    #: Days carrying training sessions but no QUALITY session (not merely no hard one).
    easy_days: int
    #: Of `rest_days`, how many carry at least one commitment occurrence. A
    #: rest day from AUTHORED training is not necessarily a day off the bike.
    rest_days_with_commitments: int = 0
    #: Of `rest_days`, those whose authored sessions are all rehab (``common.is_rehab``), and those
    #: holding an ``other`` session (rehab beside it or not); None at 0.
    rest_days_rehab_only: int | None = None
    rest_days_other: int | None = None
    #: The most training days in a row that hold a day of this week (``recovery.training_days_in_a_row``),
    #: at most ``recovery.STREAK_CAP_DAYS``, on the scope the next field names.
    max_consecutive_training_days: int
    #: The days before today as recorded, today and after as authored: the one count here on another scope.
    max_consecutive_training_days_scope: ExposureScope = "recorded_then_authored"
    hard_count_total: int
    hard_count_by_sport: dict[str, int] = Field(default_factory=dict)
    quality_count_total: int = 0
    quality_count_by_sport: dict[str, int] = Field(default_factory=dict)
    vo2_count_total: int = 0
    #: Foster's monotony (mean daily load ÷ SD, rest days as 0) and strain (weekly load ×
    #: monotony) on the week's estimated TSS: descriptive, with no validated threshold (E-S136).
    planned_monotony: float | None = None
    planned_strain: float | None = None
    notes: list[str] = Field(default_factory=list)
    # ── read by the session write's answer (``traen.coach.dose``), left out of plan_audit's dump ──
    #: The week's seven days as planned, Monday first.
    days: list[PlannedDay] = Field(default_factory=list, exclude=True)


# ── the dated audit: what ``plan_audit`` publishes (the MCP pivot, WP3b) ──────────────


class WeekAudit(BaseModel):
    """One ISO week of the dated audit: the week's computed numbers, section by section,
    and the flags on it (:data:`FlagCode`)."""

    model_config = _CFG
    iso_week: str
    ramp: RampSection
    distribution: DistributionSection
    prescription: PrescriptionSection = Field(default_factory=PrescriptionSection)
    spacing: SpacingSection
    recovery: RecoverySection
    flags: list[AuditFlag] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class SessionWarning(BaseModel):
    """An advisory finding about one session's authoring (``plan_validate``'s session checks,
    merged into the audit): a put is not refused for it."""

    model_config = _CFG
    #: None for a drafted session that has no id yet.
    session_id: str | None = None
    date: dt.date
    code: str
    message: str


class DraftSummary(BaseModel):
    """What the audited draft held: how many sessions, and the ids it leaves out."""

    model_config = _CFG
    items: int
    removed: list[str] = Field(default_factory=list)


class DatedAudit(BaseModel):
    """The plan audit over the ISO weeks holding a date range, with an optional draft laid
    over the stored sessions (``traen.analytics.audit.dated``).

    Three kinds of finding, never mixed: each week's ``flags`` are advisory judgments of
    the plan against the athlete's own history; ``warnings`` are advisory notes about a
    session's authoring; ``submission_blockers`` are what ``put_sessions`` would refuse
    about this content. The numbers are counted on the scope each section names in its
    ``exposure_scope``."""

    model_config = _CFG
    #: The span audited: the first audited week's Monday to the last one's Sunday.
    start: dt.date
    end: dt.date
    #: The day a stale anchor is judged against: the athlete's today, never the weeks'.
    evidence_date: dt.date
    draft: DraftSummary | None = None
    weeks: list[WeekAudit] = Field(default_factory=list)
    warnings: list[SessionWarning] = Field(default_factory=list)
    submission_blockers: list[SubmissionBlocker] = Field(default_factory=list)
    #: The anchors a session target may name, each with its one status on the evidence date
    #: (``threshold_state.status``) and what the audit's estimates and zone shares did with
    #: it — the same statement ``training_load``, ``training_forecast``, ``thresholds`` and
    #: ``athlete_overview`` make (the toolkit evaluation's item 9).
    anchors: list[AnchorUse] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
