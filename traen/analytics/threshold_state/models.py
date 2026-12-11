from __future__ import annotations

import enum
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from traen.db.models import (
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    OutlierStatus,
    ProtocolQuality,
)
from traen.schemas.conditions import ConditionsState

# --- Re-exports (DB enums) ---
__all__ = [
    "AnchorSport",
    "AnchorId",
    "CandidateSourceType",
    "ProtocolQuality",
    "OutlierStatus",
    "StalenessBand",
    "SelectionStatus",
    "ConfidenceLevel",
    "ActionType",
    "ActionPriority",
    "AnchorFamily",
    "AnchorCandidate",
    "AuthoritativeAnchor",
    "ConditionAbsence",
    "ConditionAxis",
    "CONDITION_AXES",
    "RetestConditions",
    "ConditionFindingStatus",
    "ConditionFinding",
    "RetestSummary",
    "AnchorConfidence",
    "ActionFlag",
    "UseCaseRecommendation",
    "RawEvidence",
    "Interpretation",
    "ConfidenceBlock",
    "SportThresholdState",
    "ThresholdStateResult",
    "AnchorStatus",
    "AnchorUse",
]

# --- Enums ---


class StalenessBand(str, enum.Enum):
    FRESH = "fresh"
    AGING = "aging"
    STALE = "stale"
    VERY_STALE = "very_stale"


class SelectionStatus(str, enum.Enum):
    AUTHORITATIVE = "authoritative"
    PROVISIONAL = "provisional"
    WITHHELD = "withheld"
    UNSUPPORTED = "unsupported"


class ConfidenceLevel(str, enum.Enum):
    HIGH = "high"
    MODERATE = "moderate"
    LOW = "low"
    INSUFFICIENT = "insufficient"


class ActionType(str, enum.Enum):
    HOLD_ANCHOR = "hold_anchor"
    PROMOTE_CANDIDATE = "promote_candidate"
    REJECT_CANDIDATE = "reject_candidate"
    RETEST_RECOMMENDED = "retest_recommended"
    COARSE_USE_ONLY = "coarse_use_only"
    DATA_GAP = "data_gap"


class ActionPriority(str, enum.Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class AnchorFamily(str, enum.Enum):
    UPPER_BOUNDARY = "upper_boundary"
    LOWER_BOUNDARY = "lower_boundary"
    INTERNAL_LOAD = "internal_load"
    ANAEROBIC_CAPACITY = "anaerobic_capacity"
    MAXIMAL_INTERNAL = "maximal_internal"


# --- Payload types ---


class ConditionAbsence(str, enum.Enum):
    """Why a matched-condition axis carries no value — three reasons, never one null.

    A single ``None`` cannot tell "the watch did not say" from "only the athlete
    could say, and did not" from "there is no such thing for this effort", and
    the retest summary has to NAME which one blocks a certification (#138).
    """

    #: A device row was there and did not carry it — or the candidate was
    #: stored before the block existed, which reads the same way.
    NOT_RECORDED = "not_recorded"
    #: Nothing in the store can supply it; only the athlete can, and did not.
    NOT_DECLARED = "not_declared"
    #: The axis has no meaning for this effort: a course indoors or in a pool,
    #: a pool length off a pool swim. A known non-fact, not an unknown.
    NOT_APPLICABLE = "not_applicable"


#: The four axes the retired testing doctrine's "matched conditions" row named —
#: "same course or pool length, same indoor/outdoor setting" — plus the device
#: the 2026-08-02 review asked for. Temperature is deliberately NOT one: gap 13
#: ships no cutoff for "similar weather", so it is carried and reported, never
#: matched (see ``RetestConditions``).
ConditionAxis = Literal["setting", "pool_length_m", "device", "course"]
CONDITION_AXES: tuple[ConditionAxis, ...] = ("setting", "pool_length_m", "device", "course")


class RetestConditions(BaseModel):
    """The conditions one threshold candidate was measured under — ``evidence_ref["conditions"]``.

    Written at candidate derivation for every candidate with an activity behind it
    (``threshold_state/conditions.py``); a declared or manual candidate carries
    ``undeclared()``. **A stored candidate whose ``evidence_ref`` predates this
    block loads as ``unrecorded()`` — every axis unknown — so an old row can never
    certify a battery it was never checked for.**

    Every axis is either a value or a named reason for having none (``absent``),
    and the validator refuses a bare null: ``retest.py`` decides "unknown" from the
    reason, not from a missing key.

    - ``setting`` / ``temp_c`` / ``state`` come from gap 13's resolver
      (``resolve_activity_conditions``): ``state`` is its own vocabulary and says
      why a temperature is or is not there. Temperature is REPORTED across a
      battery as a span and never matched — gap 13's rule that a constant which
      decides only whether a sentence prints still decides.
    - ``pool_length_m`` is the FIT-derived row's own: the one distance its
      ``length`` splits carry. Off a pool swim it is ``not_applicable``.
    - ``device`` is the RECORDING device — Garmin's ``deviceId`` on the raw
      summary — and says only that the same head unit recorded both efforts. The
      power meter and the HR sensor are not persisted per activity, so a matched
      ``device`` is NOT a claim that the same power source measured both tests.
    - ``course`` is never derived: nothing in the store names a route.
      ``not_applicable`` indoors (there is no route; in a pool the pool length is
      the course), ``not_declared`` outdoors until the athlete declares one — and
      the summary says so rather than reading "same setting" as "same course".
    """

    model_config = ConfigDict(extra="forbid")

    state: ConditionsState | None = Field(
        None, description="The environment resolver's state: why temp_c is or is not there."
    )
    setting: Literal["indoor", "outdoor"] | None = None
    temp_c: float | None = Field(None, description="Reported across a battery; never a matching axis.")
    pool_length_m: float | None = None
    device: str | None = Field(None, description="The recording device, not the power meter or HR sensor.")
    course: str | None = Field(None, description="Never derived; not_declared until the athlete declares it.")
    absent: dict[ConditionAxis, ConditionAbsence] = Field(
        default_factory=dict,
        description="Why each axis without a value has none. Exactly the axes that are None.",
    )

    @model_validator(mode="after")
    def _every_missing_axis_names_its_reason(self) -> "RetestConditions":
        for axis in CONDITION_AXES:
            has_value = getattr(self, axis) is not None
            if has_value == (axis in self.absent):
                raise ValueError(
                    f"conditions.{axis} must carry either a value or a reason in `absent`, never "
                    "both and never neither"
                )
        return self

    @classmethod
    def unrecorded(cls) -> "RetestConditions":
        """Every axis unknown — the reading of a candidate stored before this block existed."""
        return cls(absent={axis: ConditionAbsence.NOT_RECORDED for axis in CONDITION_AXES})

    @classmethod
    def undeclared(cls) -> "RetestConditions":
        """Every axis unknown because only the athlete could supply it — a declared or manual candidate."""
        return cls(absent={axis: ConditionAbsence.NOT_DECLARED for axis in CONDITION_AXES})


class ConditionFindingStatus(str, enum.Enum):
    """What one axis says about a battery. Two of the five block a certification."""

    MATCHED = "matched"
    NOT_APPLICABLE = "not_applicable"
    #: Unknown on at least one administration — the finding names which.
    UNKNOWN = "unknown"
    DIFFERS = "differs"
    #: Temperature: described across the battery, never matched (gap 13).
    REPORTED = "reported"


class ConditionFinding(BaseModel):
    """One axis's verdict over a qualifying run, in words a coach can act on."""

    model_config = ConfigDict(extra="forbid")

    axis: str
    status: ConditionFindingStatus
    detail: str = Field(description="Which value, or which administration(s) and why, by date.")

    @property
    def blocks(self) -> bool:
        return self.status in (ConditionFindingStatus.UNKNOWN, ConditionFindingStatus.DIFFERS)


class AnchorCandidate(BaseModel):
    model_config = ConfigDict(use_enum_values=False)
    anchor_id: AnchorId
    value: float
    unit: str
    display_value: str
    display_unit: str
    source_type: CandidateSourceType
    source_date: date
    recency_days: int
    staleness_band: StalenessBand
    derivation_method: str | None = None
    evidence_ref: dict | None = None
    evidence_summary: str | None = None
    protocol_quality: ProtocolQuality
    outlier_status: OutlierStatus
    supporting_efforts_count: int | None = None
    sport_specificity_ok: bool = True


class AuthoritativeAnchor(BaseModel):
    anchor_id: AnchorId
    selection_status: SelectionStatus
    value: float | None = None
    unit: str | None = None
    display_value: str | None = None
    display_unit: str | None = None
    source_type: CandidateSourceType | None = None
    source_date: date | None = None
    staleness_band: StalenessBand | None = None
    selection_reason: str
    selected_from_n_candidates: int = 0
    #: The candidate selection chose, itself, for ``selector.score_confidence`` to score (it used
    #: to re-find it by type, day and value, and of two same-day rows took the first, survey
    #: C-8). None when nothing was selected. Never serialised (``exclude``).
    candidate: AnchorCandidate | None = Field(None, exclude=True)
    #: Whether selection demoted the chosen candidate as a possible high outlier: what
    #: ``actions.build_action_flags`` raises ``reject_candidate`` on.
    demoted_as_outlier: bool = False
    #: How many other administrations selection chose among: the candidates it could have
    #: chosen (``selector._filter_candidates``) other than the selected one and its own other
    #: row (``retest.same_administration``, a recorded test and its declaration). What
    #: ``promote_candidate`` is gated on: a first test, recorded and declared, replaces nothing.
    #: ``selected_from_n_candidates`` still counts every row. Never serialised (``exclude``).
    other_administrations: int = Field(0, exclude=True)

    # ── what this selection replaces (gap 6) ────────────────────────────────
    # `promote_candidate` used to fire with the rationale "supersedes prior data"
    # while never looking at the value being superseded, so a retest landing 1 W
    # from the standing anchor produced the same "adopt this" nudge as one landing
    # 30 W away — and every zone and percent-mode target is anchored to it. The
    # subtraction was always available; these fields make it reachable from
    # `build_action_flags`, which receives anchors rather than candidates. They decide
    # the flag only: zones, session targets and load are built from `value`.
    protocol_id: str | None = Field(
        None, description="The test protocol behind the selected candidate, if it named one."
    )
    superseded_value: float | None = Field(
        None,
        description=(
            "The best OTHER trustworthy candidate's value — what the athlete was prescribing "
            "against before this one. None when this is the first trustworthy evidence."
        ),
    )
    superseded_source_date: date | None = None
    superseded_protocol_id: str | None = None

    #: How close this anchor is to supporting a measured, athlete-specific error.
    #: Computed here because this is where the candidates are; `view.py` cannot,
    #: because `RawEvidence` redacts them when `include_candidates=False`.
    retest: "RetestSummary | None" = None


class RetestSummary(BaseModel):
    """A compact readiness read, carried on the anchor so any surface can render it.

    Deliberately not the full `RetestReadiness` dataclass: this rides on every
    threshold payload and only needs to answer "how many, and what is missing".
    """

    model_config = ConfigDict(extra="forbid")

    protocol_id: str | None = None
    administrations: int = 0
    qualifying_administrations: int = 0
    observed_spread_pct: float | None = Field(
        None,
        description=(
            "The observed spread across qualifying repeat administrations, when there are "
            "enough. An observation until `conditions_confirmed`; a certified matched-condition "
            "repeatability figure once it is."
        ),
    )
    #: The same spread as a raw fraction (``RetestReadiness.observed_typical_error_pct``), for
    #: ``actions._held``'s measured-error gate: dividing ``observed_spread_pct`` back by 100 can
    #: land one ulp off the coefficient of variation, and a value exactly on the bar would then
    #: flip. Never serialised (``exclude``), so no published payload carries it.
    observed_typical_error: float | None = Field(None, exclude=True)
    conditions_confirmed: bool = Field(
        False,
        description=(
            "Whether the matched-condition requirement was VERIFIED over the qualifying run: "
            "every recorded axis matched on every administration and no axis was unknown "
            "(#138). True is what lets the observed spread feed gap 6's measurement-error gate; "
            "the per-axis findings in `conditions` say why it is not."
        ),
    )
    conditions: list[ConditionFinding] = Field(
        default_factory=list,
        description=(
            "One finding per axis over the qualifying run — setting, pool length, recording "
            "device, course, and temperature as a reported span. A blocking finding names the "
            "administration(s) by date."
        ),
    )
    missing: list[str] = Field(default_factory=list)


AuthoritativeAnchor.model_rebuild()


class AnchorConfidence(BaseModel):
    anchor_id: AnchorId
    confidence_level: ConfidenceLevel
    limiting_factors: list[str] = Field(default_factory=list)
    usable_for_zone_setting: bool = False
    usable_for_session_targeting: bool = False
    measurement_notes: list[str] = Field(
        default_factory=list,
        description=(
            "What a comparison between candidates MEANS, separate from what limits confidence "
            "(gap 6). 'A second ftp_20min differs by 4.0%, within the 13.9% a change from the "
            "earlier 250 W must exceed to be real, at the typical error assumed for ftp_20min (not "
            "measured)' is news about the evidence and belongs nowhere near a list called "
            "limiting_factors; 'part of this spread is method difference' explains a spread "
            "rather than counting against the anchor. Neither changes the confidence level."
        ),
    )
    #: The two results behind a major disagreement and the yardstick that made it major, in
    #: words ("<earlier> to <later> is a change of +7.1%, beyond the 5% disagreement band"), so the
    #: retest it calls for (``actions.build_action_flags``) names them; None otherwise. Not
    #: serialized: ``limiting_factors`` already says it to a reader.
    disagreeing_results: str | None = Field(default=None, exclude=True)


class ActionFlag(BaseModel):
    action_type: ActionType
    priority: ActionPriority
    about_anchor: AnchorId | None = None
    rationale: str
    #: A due retest's test (WORKLOG D252: staleness, an aging LTHR, the lookback notice), None on every
    #: other flag. ``actions.merge_due_retests`` folds the due retests of one sport into one flag per
    #: protocol, naming every anchor it resolves.
    protocol_id: str | None = None
    #: The anchors a due retest is for, in the order named (one before the merge); empty otherwise.
    resolves: list[AnchorId] = Field(default_factory=list)


class UseCaseRecommendation(BaseModel):
    use_case: str  # "set_zones" | "session_targeting" | "severe_domain_reasoning"
    recommended_anchor: AnchorId | None
    rationale: str


class RawEvidence(BaseModel):
    candidate_sets: dict[AnchorId, list[AnchorCandidate]] = Field(default_factory=dict)
    candidates_included: bool = Field(
        False,
        description=(
            "Whether the caller asked for candidates at all. An empty `candidate_sets` means "
            "NOT FETCHED when this is False and NONE FOUND when it is True — two different "
            "facts, and a reader that collapses them will state the second while the first is "
            "true. The `thresholds` read's targeting pass sets include_candidates=False, so this is the common "
            "case rather than a corner one."
        ),
    )


class Interpretation(BaseModel):
    authoritative_anchors: list[AuthoritativeAnchor] = Field(default_factory=list)
    recommended_anchor_by_use_case: list[UseCaseRecommendation] = Field(default_factory=list)
    action_flags: list[ActionFlag] = Field(default_factory=list)


class ConfidenceBlock(BaseModel):
    overall_confidence: ConfidenceLevel
    per_anchor: list[AnchorConfidence] = Field(default_factory=list)
    global_limitations: list[str] = Field(default_factory=list)


class SportThresholdState(BaseModel):
    raw_evidence: RawEvidence
    interpretation: Interpretation
    confidence: ConfidenceBlock


class ThresholdStateResult(BaseModel):
    as_of: datetime
    requested_sports: list[AnchorSport]
    sport_states: dict[AnchorSport, SportThresholdState]


# --- One status per anchor (``status.py``) -------------------------------------
#
# The two shapes the tools publish live here, in the pipeline's leaf module, and the rule
# that computes them in ``status.py``: a published payload (the plan audit's, the forecast's)
# can name them without its importers reaching the pipeline's reads, which the plan write
# path must not (the harness's ``commitment-authorship`` closure).


_Day = date


class AnchorStatus(str, enum.Enum):
    """An anchor's one status, the word every tool states it in (``status.classify``)."""

    CURRENT = "current"
    PROVISIONAL = "provisional"
    STALE = "stale"
    UNSUPPORTED = "unsupported"


class AnchorUse(BaseModel):
    """One anchor as a tool states it: the status, the evidence it names, and what this tool did
    with the anchor (``use``). ``training_load``, ``plan_audit`` and ``training_forecast`` publish
    a list of these; ``thresholds`` and ``athlete_overview`` carry the same status in their rows."""

    model_config = ConfigDict(extra="forbid")

    anchor: str
    sport: str
    status: AnchorStatus
    #: The value the status names, as a reader reads it ("250 W", "4:15 min/km").
    display: str | None = None
    source: str | None = None
    #: The evidence's day (a field named like the type, so the type goes by its alias).
    date: _Day | None = None
    use: str
