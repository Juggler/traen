"""The fuelling bands by duration, and the structured fuelling dose a session can
prescribe (gap 12, prescription half).

**The bands** (``FuellingBand``, ``FUELLING_BANDS``, ``fuelling_band``) live here, at the
bottom of the dependency direction, because their reader sits above it: the session report's
fuelling half (``traen/interactions/session_report.py``). (The plan advisory
``FUELLING_UNDECLARED`` that read them too left with its one caller in plan-store package 5.)
The bands came from ``analytics/race_demands/config.py`` verbatim
(WP30), every boundary and string unchanged.

This is the structured home for what previously could only live in prose —
*"~60 g carbs/h, 500-750 ml/h + sodium"* — which the Structured Authoring
Contract calls a violation and, until this gap, nothing flagged. The models live
in ``traen/schemas/`` on gap 13's precedent (``ObservedConditions``): they are
consumed by the plan layer, the execution report, the dashboard payloads and the
web client, and analytics imports schemas, never the reverse.

**Rates, not totals.** A plan is authored before the session runs, the served
guidance (``FUELLING_BANDS``, below) speaks in g/h, and the record
half (gap 9's ``SessionFuelling``) derives the same per-hour rates from recorded
totals — so the prescribed and the recorded side meet in one unit with no
conversion and no second definition of "rate".

**During-session dose only.** No pre-session meal, no daily intake, no recovery
nutrition, no body mass — the same boundary gap 9 cut into the record on the
served body-composition doctrine ("food logging helps some and harms others"),
enforced the same way: the model has no fields to hold them.

**No target and no verdict anywhere downstream.** The dose is compared with the
recorded intake by adjacency (``FuellingComparison``) and never scored;
``FUELLING_BANDS`` stays the consensus planning band — gap 9 §6 declined
replacing it with an athlete-specific rate and this gap re-declines: five
session reports exist in production and zero carry an intake.

**The value ceilings are engineering bounds, reused — not physiology.** They are
the record half's patch ceilings (``SessionReportPatch``: carbs 2000, fluid
20000, sodium 20000), reused per-hour as typo guards (a session TOTAL entered as
a rate). No physiological maximum is asserted: the top ``FUELLING_BANDS`` row
records that intakes above ~90 g/h are explored but less settled, so a hard cap
near it would be an uncited claim. No new numeric constant is minted here.
"""

from __future__ import annotations

import enum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from traen.schemas.session_report import SessionFuelling

_CONFIG = ConfigDict(extra="forbid")

# ── Fuelling: an ORDINAL band for how fuelling-determined the event is ───────
#
# The band is ordinal and comes from duration alone, which is all this model has.
# Duration can place an event on that ordinal; it cannot establish a DOSE and it
# cannot establish SUFFICIENCY. Both additionally depend on intensity, pre-race
# carbohydrate availability, discipline and environment, and — decisively — trained
# individual gut tolerance, which is unobserved here (gap 12) and highly variable
# between athletes.
#
# So each row carries the consensus REFERENCE RANGE that guidance associates with
# that duration, phrased as a reference and never as a prescription or as "enough".
# The rate for THIS athlete is gap 12's; no reader scores an intake against a band.
#
# Evidence: E-S04 (science/evidence.md). The 60 and 150 min edges and the 30-60 and
# 60-90 g/h ranges are consensus guidance (E-S04: the 30-60 g/h tier seen only in
# secondary quotations of Thomas 2016); the 360 min edge between HIGH and
# VERY_HIGH has no source (a product boundary: it changes only the label, since the
# plan gate treats HIGH and VERY_HIGH alike).


class FuellingBand(str, enum.Enum):
    NOT_DETERMINING = "not_fuelling_determined"
    MODERATE = "moderate"
    HIGH = "high"
    VERY_HIGH = "very_high"


#: (upper bound in seconds — exclusive, band, consensus reference range). The last
#: row is the open-ended top band.
FUELLING_BANDS: tuple[tuple[int | None, FuellingBand, str], ...] = (
    (60 * 60, FuellingBand.NOT_DETERMINING,
     "below the duration at which in-race carbohydrate intake is generally treated as "
     "performance-relevant; whether it matters here still depends on intensity and on "
     "pre-race availability"),
    (150 * 60, FuellingBand.MODERATE,
     "guidance for this duration centres on a modest single-source intake (reference range "
     "~30-60 g/h); duration alone does not establish the rate"),
    (360 * 60, FuellingBand.HIGH,
     "guidance moves to multiple transportable carbohydrates at higher rates (reference range "
     "~60-90 g/h) and to rehearsing intake at race duration; duration alone does not establish "
     "the rate"),
    (None, FuellingBand.VERY_HIGH,
     "sustained high-rate intake over many hours (reference range ~90 g/h, with higher intakes "
     "explored but less settled); at this duration tolerance is itself a trained capacity, so the "
     "achievable rate is an athlete property this system has not measured"),
)


def fuelling_band(total_seconds: int) -> tuple[FuellingBand, str]:
    for bound, band, label in FUELLING_BANDS:
        if bound is None or total_seconds < bound:
            return band, label
    raise AssertionError("FUELLING_BANDS must end in an open-ended row")


class FuellingRange(BaseModel):
    """A per-hour dose as a range, with one side optional.

    The live corpus needs both shapes: "~60 g/h" is a point (``min`` alone, or
    ``min == max``) and "500-750 ml/h" is a range. A ``max``-only range ("up to
    60 g/h") is legal for the same reason. An empty range asserts nothing and is
    refused. Precedent: strength's ``load_prescription``/``effort_target``.
    """

    model_config = _CONFIG

    min: float | None = Field(default=None, ge=0)
    max: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _bounded(self) -> "FuellingRange":
        if self.min is None and self.max is None:
            raise ValueError("a fuelling range needs min, max, or both — empty asserts nothing")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f"fuelling range min {self.min:g} exceeds max {self.max:g}")
        return self

    def label(self, unit: str) -> str:
        """One human-readable form, shared by every renderer."""
        if self.min is not None and self.max is not None:
            if self.min == self.max:
                return f"{self.min:g} {unit}"
            return f"{self.min:g}-{self.max:g} {unit}"
        if self.min is not None:
            return f">={self.min:g} {unit}"
        return f"<={self.max:g} {unit}"


#: Per-hour ceilings, REUSED from gap 9's ``SessionReportPatch`` total ceilings —
#: typo guards (a session total entered as a rate), not physiology. No new
#: numeric constant is minted in this gap.
_RATE_CEILINGS: dict[str, float] = {
    "carbs_g_per_h": 2000,
    "fluid_ml_per_h": 20000,
    "sodium_mg_per_h": 20000,
}


class FuellingPlan(BaseModel):
    """The session-level fuelling dose a run/bike/swim prescription can carry.

    Session-level, not per-step: the record half is a session total and the
    rates are the session-level quantity both sides speak. At least one of the
    three doses must be set — a plan holding only ``notes`` asserts nothing
    structurally, and the qualitative half ("fuel from hour 1") is already
    legal prose in the description.
    """

    model_config = _CONFIG

    carbs_g_per_h: FuellingRange | None = Field(
        default=None,
        description="Prescribed carbohydrate intake DURING the session, grams per hour.",
    )
    fluid_ml_per_h: FuellingRange | None = Field(
        default=None,
        description="Prescribed fluid intake DURING the session, millilitres per hour.",
    )
    sodium_mg_per_h: FuellingRange | None = Field(
        default=None,
        description="Prescribed sodium intake DURING the session, milligrams per hour.",
    )
    notes: str | None = Field(
        default=None,
        max_length=500,
        description=(
            "Qualitative execution guidance only — timing, products the athlete has "
            "trained with, conditions. Quantified doses live in the fields above, "
            "never here."
        ),
    )

    @model_validator(mode="after")
    def _has_a_dose(self) -> "FuellingPlan":
        if self.carbs_g_per_h is None and self.fluid_ml_per_h is None and self.sodium_mg_per_h is None:
            raise ValueError(
                "a fuelling plan must prescribe at least one dose (carbs_g_per_h, "
                "fluid_ml_per_h, sodium_mg_per_h) — notes alone belong in the description"
            )
        for name, ceiling in _RATE_CEILINGS.items():
            dose: FuellingRange | None = getattr(self, name)
            if dose is None:
                continue
            worst = max(v for v in (dose.min, dose.max) if v is not None)
            if worst > ceiling:
                raise ValueError(
                    f"{name} {worst:g} exceeds {ceiling:g} — did you enter a session "
                    "TOTAL as a per-hour rate? (Engineering ceiling reused from the "
                    "record half's patch bounds, not a physiological claim.)"
                )
        return self

    def summary(self) -> str:
        """The compact one-line rendering every surface shares."""
        parts: list[str] = []
        if self.carbs_g_per_h is not None:
            parts.append(self.carbs_g_per_h.label("g/h"))
        if self.fluid_ml_per_h is not None:
            parts.append(self.fluid_ml_per_h.label("ml/h"))
        if self.sodium_mg_per_h is not None:
            parts.append(f"sodium {self.sodium_mg_per_h.label('mg/h')}")
        return " · ".join(parts)


class FuellingComparison(BaseModel):
    """Prescribed dose beside recorded intake — adjacency, never a verdict.

    Emitted on an execution report row when either side exists. **No derived
    comparison field, deliberately**: a recorded rate against a prescribed
    *range* has no well-defined delta without choosing a reference point inside
    the range, and any choice (bound, midpoint) mints a target this gap refuses
    to own. Both sides are reported and neither is resolved — gap 2's
    declared-vs-implied treatment. Fuelling never enters the adherence score,
    the verdict, or the status ladder.

    ``recorded`` is gap 9's own view (totals + derived per-hour rates + the
    duration band as context) — reused verbatim so there is exactly one shape
    for a recorded intake in this system.
    """

    model_config = _CONFIG

    prescribed: FuellingPlan | None = None
    recorded: SessionFuelling | None = None
