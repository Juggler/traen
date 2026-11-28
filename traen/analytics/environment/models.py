"""Analytics-level summaries over the observed environment (gap 13).

``ConditionsState`` and ``ObservedConditions`` live in ``traen/schemas`` — they
are published on the dashboard's activity-detail payload, and the dependency
direction the harness enforces runs analytics -> schemas, never the reverse.
They are re-exported here so callers keep one import site, and both stay in
scope for ``check_environment_vocabulary``.

``SeriesConditions`` stays here: it summarises a comparable-effort series, which
is an analytics construct with no boundary representation.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from traen.schemas.conditions import ConditionsState, ObservedConditions

_CFG = ConfigDict(extra="forbid")

__all__ = ["ConditionsState", "ObservedConditions", "SeriesConditions"]


class SeriesConditions(BaseModel):
    """The conditions across one comparable-effort series — a description, not a signal.

    Gap 1's contract is that two observations share a trend only if their
    comparison key matches exactly. Temperature is NOT in that key and this
    model is not a proposal to put it there (spec 0.4.1): temperature is known
    on 88 % of runs, 20 % of bikes and 2 % of swims, so keying on it would put
    half the ledger into an UNKNOWN arm — the exact split the offset backfill
    cost a rebuild to undo — and would take the published trend directions from
    five to zero for one athlete and from zero to zero for the other.

    So the span is REPORTED and never acted on. There is deliberately no
    threshold and no note: a constant that decides only whether a sentence
    prints still decides, and this gap has no identified effect size with which
    to say that 9.9 C is unremarkable and 10.1 C is worth a warning. Gap 6's
    rule is that a term may only decide when it is decision-grade; gap 21's is
    that a number and its reference travel together, and a span cutoff has no
    reference at all.

    It is also NOT a limiting factor. Gap 6 separated ``limiting_factors``
    ("why confidence is lower") from ``measurement_notes`` ("what this
    comparison MEANS"); a span is the second, and filing it as the first would
    be the confidence-affecting claim this model declines to make.
    """

    model_config = _CFG

    n_observations: int
    #: How many of them carry a temperature. The denominator problem, in the
    #: payload rather than in a reader's head.
    n_with_temperature: int
    temp_c_min: float | None = None
    temp_c_max: float | None = None
    #: ``max - min``. ``None`` below two known temperatures — a span needs two
    #: points, and one point's span is not zero.
    temp_c_span: float | None = None
    #: ``ConditionsState`` value -> count, so the shape of the hole is visible
    #: rather than inferred from ``n_observations - n_with_temperature``.
    states: dict[str, int] = Field(default_factory=dict)
