"""The prescription analysis's output (session stimulus W1a).

Every number here is prescribed exposure under the app's conventions and the athlete's
anchors: what a planned session prescribes, its expected stimulus, never what it does to
the athlete. Only the internal response, observed after the session, says that.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from traen.analytics.response.models import BoutExpectation
from traen.intensity_domains import IntensityDomain, IntensityLabel
from traen.schemas.plan_vocabulary import ComputedClass

_CFG = ConfigDict(extra="forbid", frozen=True)

#: How much of a session's time the analysis could resolve from its targets.
#: ``clean``: the minutes resolved from the RPE or open fallback (plus any untimed
#: non-work minutes) stay within the distribution section's 15 % budget;
#: ``approximate``: above it; ``unresolved``: nothing to render, or a work bout the
#: analysis cannot time (a distance rep without the speed anchor it needs).
Resolution = Literal["clean", "approximate", "unresolved"]

#: The label check's verdict. ``not_checkable``: the compatibility table does not check
#: the type by class; ``not_checked``: a checkable type whose resolution is not clean,
#: or whose structure reads no class.
CheckVerdict = Literal["compatible", "mismatch", "not_checkable", "not_checked"]

#: The effective intensity's ladder, the one ``traen.plan.validation.session_intensity``
#: answers from the label alone.
Intensity = Literal["hard", "quality", "easy"]

#: Which side set the effective intensity: the label, the structure, or both agreeing.
EffectiveBy = Literal["label", "structure", "both"]

#: Where the computed class came from: the band reader's bands or its volume gate. The
#: class is always exactly what ``domain_classifier.classify_session`` returns.
ClassSource = Literal["bands", "volume_gate"]

#: The reading of a session whose every work bout sits at or near the anchor while the
#: band reader reads recovery or endurance (``analysis._short_work_reading``): the reps'
#: weighted-dominant band, when it is vo2max or sprint (work that can be legitimately a few
#: seconds long; threshold work cannot). Only the label check reads it.
ShortWork = Literal["vo2max", "sprint"]

#: How a work bout's intensity was resolved.
IntensitySource = Literal["target", "rpe", "open"]


class WorkSet(BaseModel):
    """A run of identical prescribed work bouts: count x (duration or distance) at one
    intensity, with the recovery that follows each."""

    model_config = _CFG
    count: int
    seconds: float | None = None
    distance_meters: float | None = None
    #: The bout's intensity as a fraction of its anchor (a zone target reads its
    #: midpoint, a zone starting at 0 by the open-bottom rule:
    #: ``intensity_resolver.zone_fraction``); for an RPE or open bout, the fallback's IF.
    fraction: float
    of: str | None = Field(default=None, description="The anchor the fraction is of; None on a fallback.")
    label: IntensityLabel
    source: IntensitySource
    rpe: int | None = None
    recovery_seconds: float | None = None
    #: What the bout is expected to cost beside its authored measure (session stimulus
    #: W2b): expected HR, expected power or pace ("≈"), expected RPE. A prediction under
    #: the current anchors and tables, never a target; None when nothing can be said.
    expected: BoutExpectation | None = None


class PrescriptionAnalysis(BaseModel):
    """What one planned run, bike or swim session prescribes, and whether its declared
    ``workout_type`` fits it."""

    model_config = _CFG
    sport: str
    workout_type: str | None = None
    #: Timed minutes of the whole session (every bout the analysis could time).
    minutes: float
    #: Minutes per three-zone domain and per label band of the one intensity table,
    #: every timed bout counted in its own zone system; and the three-zone shares.
    domain_minutes: dict[IntensityDomain, float] = Field(default_factory=dict)
    label_minutes: dict[IntensityLabel, float] = Field(default_factory=dict)
    shares: dict[IntensityDomain, float] = Field(default_factory=dict)
    #: Minutes of the work bouts (``intent: work``), and the work as runs of bouts.
    work_minutes: float = 0.0
    work: list[WorkSet] = Field(default_factory=list)
    #: The band reader's class for the rendered structure; None when nothing could be
    #: read, and always None when ``resolution`` is ``unresolved`` (the rests alone are not
    #: the structure). W2c records it as the planned class.
    computed_class: ComputedClass | None = None
    class_source: ClassSource | None = None
    #: What a few seconds of work at or near the anchor read as, when the band reader
    #: reads the session recovery or endurance (a 6 x 10 s sprint session, an easy run
    #: with strides). The label check alone reads it: the class, structure-hard and the
    #: effective intensity never do, so planned against executed stays like for like.
    short_work: ShortWork | None = None
    #: The session's targeted bouts name more than one anchor (an HR-capped warm-up
    #: before pace reps): it rendered on the anchor carrying most work minutes, and each
    #: bout on another anchor was placed by its own zone's label, with no conversion.
    mixed_anchors: bool = False
    resolution: Resolution
    #: Minutes resolved from the RPE or open fallback, plus untimed non-work minutes,
    #: as a share of the session; the check's budget is 15 %.
    approximate_share: float = 0.0
    untimed_work_bouts: int = 0
    check: CheckVerdict
    compatible: list[ComputedClass] | None = None
    #: The arithmetic behind a mismatch, or why the session was not checked or is not
    #: checkable, or the threshold/VO2max seam note that made it compatible.
    reason: str | None = None
    label_intensity: Intensity
    #: The structure's word: by its reading when the structure counts (:attr:`structure_counts`),
    #: and for an ``approximate`` session by its authored RPE alone (7 or more on 10 min of work,
    #: WORKLOG D255); that session's RPE reading shows in its class and minutes, for information.
    structure_hard: bool = False
    structure_hard_reason: str | None = None
    effective_intensity: Intensity
    effective_by: EffectiveBy
    #: The forecast load; the volume gate read it on a run or ride, a pace-weighted reading on a swim.
    tss: float = 0.0

    @property
    def structure_counts(self) -> bool:
        """Whether the structure's reading binds: a ``clean`` resolution with a class,
        the mismatch flag's own evidence bar (fallback minutes within 15 %). Only then
        does its reading make a session hard (and so key) or count it as a VO2max session. An
        ``approximate`` session's minutes rest on the RPE tables' population averages
        (about +/-2 points between people, V-B4) and move with conventions, so they
        carry no binding consequence the flag itself would not carry: the label's word
        stands (the session stimulus W1b continuation, after the phase-4 census), unless
        the author's own rating says hard (WORKLOG D255, ``analysis._authored_hard``)."""
        return self.resolution == "clean" and self.computed_class is not None
