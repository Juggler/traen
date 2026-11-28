"""Is the number that IS present a reading of the thing it claims to be? (gap 8)

The models the validity read publishes. The read itself — which activity, which
channel, which rule — is ``traen/analytics/validity/``; these live here, at the
bottom of the dependency stack, because ``traen/schemas/activity_detail.py``
serves them in the dashboard's payload and a schema may not import analytics
(#386).

**The distinction the validity read exists to hold.** Three other gaps
answered adjacent questions and none of them answers this one:

- Gap 3's dose coverage counted how much of a window carried the data a dimension
  needs — *presence*. It went with the dose model in the 2026-10 cleanup.
- `Detectability` (gap 6) says whether a difference exceeds the protocol's error —
  *resolution*.
- `ConditionsState` (gap 13) says what the environment was — *context*.

Gaps 6 and 13 each independently recorded the same instruction for this gap: a
per-stream quality judgement is "a second, independent reason to distrust a
number, and it belongs BESIDE this rather than inside it". So nothing here adds
a member to `Detectability` or `ConditionsState`, and nothing here writes into
`AnchorConfidence.limiting_factors`. A reader may hold two doubts at once.

**Why the states are three and why none of them is None.** The MCP read layer
strips `None`/`[]`/`{}` from a tool response, on the rule that presence means
observed. That rule is right for a value and wrong for a judgement about a
value: a nullable "is this trustworthy" field vanishes exactly when the answer
is "nobody knows", which is the answer for 99 % of this archive. So the state is
always populated and `UNCLASSIFIED` is a first-class answer, not an absence.
This is gap 11's three-member rule ("so UNKNOWN is never a zero") applied to a
judgement rather than a symptom.

**Why there is no score.** A per-device error percentage would be the obvious
thing to ship and the literature forbids it. Validating Polar OH1 and Fitbit
Charge 3 against a Polar H10 chest strap across rest, light, moderate, vigorous
and sprint exercise, Muggeridge, Hickson, Davies, Giggins, Megson, Gorely &
Crabtree (*JMIR mHealth uHealth*) report mean absolute percentage error **under
5 % — "acceptable" — for both devices**, while the Fitbit's limits of agreement
against the chest strap (not ECG; E-S72) span **-46 to +33 bpm**. An aggregate error statistic passed on a
device whose individual readings are useless. So the validity read reports a
state and a *basis* — what was actually inspected — and never a number that
would invite arithmetic.

The same paper is why `HrSource.PAIRED_SENSOR` must not be read as "chest
strap": the paired optical armband it tested reached limits of agreement of
-20 to +19 bpm, which is better than a watch and is still a training zone wide.
"""

from __future__ import annotations

import enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from traen.enums import HrSource

_CFG = ConfigDict(extra="forbid", frozen=True)


class ValidityState(str, enum.Enum):
    """How much this channel's numbers can bear on this activity.

    ``UNCLASSIFIED`` is the honest state for most of this archive and must be
    served rather than omitted — it is not a synonym for either neighbour.
    """

    OBSERVED_TRUSTED = "observed_trusted"
    OBSERVED_CAVEATED = "observed_caveated"
    UNCLASSIFIED = "unclassified"


class HrProvenance(BaseModel):
    """Which sensor produced this activity's heart rate, and what follows.

    ``source`` is the stored enum verbatim (``None`` when the row predates FIT
    device parsing or came from a self-report). ``state`` is the judgement, and
    it is never None — see the module docstring.
    """

    model_config = _CFG

    source: HrSource | None = None
    state: ValidityState
    statement: str = Field(
        description="One sentence naming what this provenance does and does not license."
    )


class GradeContext(BaseModel):
    """What a gradient-blind drift metric could not see on this activity.

    ``second_half_climb_share`` is a WITHIN-ACTIVITY share and never metres.
    Gap 7 measured the stored elevation columns against their own 5 s altitude
    streams at 0.62x for one athlete and 0.23x for the other, and this gap
    extended that to ascent (0.627 / 0.285) — so the channel's absolute scale is
    not a cross-athlete quantity and a derived metre figure would be wrong. A
    share taken over one stream is invariant to that per-athlete scale factor,
    which is the only reason this number is computable at all.

    Since 2026-09-13 (#319) the stream also carries a derived ``grade`` channel
    (a windowed slope, see ``transformers/stream_builder.derive_grade``), and
    when it is available the reading is a MEASUREMENT — the mean grade of each
    temporal half — rather than the ascent share alone. ``basis`` says which
    decided the statement; the share is always reported, the half means only
    when the grade channel exists.
    """

    model_config = _CFG

    second_half_climb_share: float = Field(
        ge=0.0, le=1.0,
        description="Fraction of this activity's total ascent that fell in its second half.",
    )
    total_climb_samples: int = Field(
        ge=0, description="Altitude samples the share was computed over."
    )
    basis: Literal["grade_channel", "climb_share"] = Field(
        description=(
            "What decided the reading: the derived grade channel's per-half mean slope, "
            "or (no grade channel) the ascent share alone."
        ),
    )
    first_half_mean_grade_pct: float | None = Field(
        default=None, description="Mean grade (%) over the first temporal half; None without a grade channel."
    )
    second_half_mean_grade_pct: float | None = Field(
        default=None, description="Mean grade (%) over the second temporal half; None without a grade channel."
    )
    statement: str


class HrDropout(BaseModel):
    """A stretch of this activity's HR that a second signal contradicts (gap 8 §2.3/§2.6).

    A dropout does not survive as missing data — `fit_parser` interpolates across
    gaps, so the missing-sample rate is 0.0 % everywhere and a dropout lands as a
    *plausible-looking low number* inside `avg_hr`, `zone_distribution`, the load
    score and `hr_pace_decoupling`. This is the only field in the package that
    reports a stretch of a stream rather than a property of the whole activity.

    **Nothing is corrected.** The numbers on the row stay exactly as recorded and
    this says what they contain. Silently repairing `avg_hr` would put a computed
    value where an observation is claimed, and every consumer downstream reads
    the stored column.
    """

    model_config = _CFG

    affected_samples: int = Field(
        ge=0, description="Samples where the athlete was demonstrably working and HR was implausible."
    )
    affected_seconds: int = Field(ge=0, description="Those samples in seconds.")
    longest_run_seconds: int = Field(
        ge=0, description="Longest UNBROKEN such stretch — the figure the rule fires on."
    )
    working_samples: int = Field(
        ge=0, description="Samples where the second signal showed the athlete working (the denominator)."
    )
    adjudicated_by: str = Field(
        description="Which independent signal contradicted the HR: 'power' or 'speed'."
    )
    state: ValidityState
    statement: str


class TechnicalReadContext(BaseModel):
    """What this activity's running-dynamics columns license (gap 16).

    The only validity model that qualifies a TECHNICAL output rather than a
    physiological one. It exists because those columns are read as evidence
    about how the athlete moves while being (a) sensor-dependent and sparse and
    (b) incapable of naming a fault. See ``traen/analytics/validity/technical.py``
    for the measured coverage.
    """

    model_config = _CFG

    wrist_derived: list[str] = Field(
        default_factory=list,
        description="Present fields the watch derives from the wrist alone (near-universal).",
    )
    sensor_dependent: list[str] = Field(
        default_factory=list,
        description="Present fields requiring an external sensor worn on only some sessions.",
    )
    state: ValidityState
    statement: str
