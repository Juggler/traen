"""Payloads for measurement error and meaningful change (gap 6).

**Two axes, never merged.** ``detectability`` answers "can a single pair of
administrations tell this change from noise?"; ``worthwhileness`` answers "would a
change this size matter, if it were real?". They are independent, they routinely
disagree, and the literature is explicit that collapsing them is an error: the
minimum detectable change *"is not the minimum practically important difference or
smallest worthwhile change and should not be used as such"* (de Vet & Terwee,
J Clin Epidemiol 2010;63:804-5).

The quadrant that matters most is **worthwhile but not detectable**, and it is the
COMMON case here rather than an edge: a 1 % smallest worthwhile change sits well
below any plausible field-protocol detectability bar. Its readout is the most
useful sentence in this gap, because the correct action there is neither "adopt"
nor "ignore" but "administer the protocol again".

Shape borrowed deliberately from gap 1's ``trend.py``, which answers four
independent questions rather than one overloaded status.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from traen.analytics.threshold_state.measurement import Detectability, Worthwhileness

_CFG = ConfigDict(extra="forbid")

__all__ = ["ChangeInterpretation"]


class ChangeInterpretation(BaseModel):
    """What a difference between two values of one anchor does and does not show."""

    model_config = _CFG

    detectability: Detectability
    worthwhileness: Worthwhileness

    difference: float = Field(description="Signed, in the anchor's canonical unit.")
    difference_pct: float = Field(description="Signed, as a percentage of the reference value.")

    minimum_detectable_change: float | None = Field(
        None,
        description=(
            "The smallest difference this protocol can distinguish from its own noise. NO "
            "coverage level: the conventional 95 % reading of the formula belongs to a measured "
            "SEM in the population described, and this is a literature value from another group."
        ),
    )
    smallest_worthwhile_change: float | None = Field(
        None, description="The smallest change in this anchor worth acting on."
    )
    protocol_id: str | None = None
    error_basis: str | None = Field(
        None,
        description=(
            "'measured_test_retest' (this athlete), 'literature_test_retest' (a published "
            "group), or 'engineering_placeholder' (a guess) for the term this verdict used."
        ),
    )
    decides: bool = Field(
        False,
        description=(
            "Whether the error term is good enough to SUPPRESS a promotion, or only to annotate "
            "one. False for every engineering placeholder — a labelled guess must not veto a "
            "real move, which is what it was doing before the 2026-08-02 review. Callers that "
            "act on `detectability` must check this rather than the enum alone."
        ),
    )

    readout: str = Field(description="The quadrant, in a sentence a coach can act on.")
    what_these_are_about: str = (
        "Detectability compares the difference with the repeat-administration error the "
        "literature reports for this protocol IN ANOTHER GROUP OF ATHLETES - it is not this "
        "athlete's measured error, because nothing here has been tested twice. Worthwhileness "
        "compares it with the smallest change worth acting on. They are independent: a change "
        "can be worth having and still be impossible to distinguish from noise, which is the "
        "usual case and is why the two are never merged into one verdict."
    )
