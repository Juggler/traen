"""A correction is a layer over the recording, laid at the transform (WP47 PR 1, item 4).

The recording stays as the device sent it (the raw row and its FIT). At a transform, the device's heart rate
with the active corrections laid over it is a series beside the records, each second **measured**,
**estimated** (``estimate_same_output`` or ``estimate_drift_aware``) or **withheld** (``no_reading``; a second
the device itself gave nothing on is **missing**). The records are never rewritten: the transformer hands this
series only to the figures that may read an estimate, and the measured-only series (estimated and withheld
seconds blanked) to the rest. Without a correction none of this runs, so a recording with no correction
transforms as it always did.

**May read estimated seconds:** the heart-rate load (its 80 % floor counts measured and estimated seconds),
zone minutes, the average (``HrLayerSummary.avg_hr``; the whole-session intensity ratio's heart-rate fallback
reads it too), and the interval detector where heart rate is its metric (it reads this series, withheld
seconds as no reading, so a bout made of an artefact cannot set the structure; WP47 PR 2). The session
classifier reads no decoupling under a correction (``transformers.garmin``).

**Measured seconds only, or withheld** (the second pre-review, section 2): the maximum (a lower bound, and the
yearly maximum reads it), decoupling (None when a correction touches its window), the efficiency factor (only
with ``EF_MIN_MEASURED_MINUTES`` measured covering ``EF_MIN_MEASURED_SHARE`` of the steady part, output and
heart rate from the same seconds), the load-gap check (``measured_hr_load``), lap and bout heart rates (the
80 % rule), the stored stream's heart rate (so every 20-minute window reads measured seconds), and every
threshold candidate (the ``hr_not_measured`` anomaly keeps the recording out of the provisional LTHR and an LTHR
review). The device's own summary average and maximum stay stored as sent; pace and power never change.
"""

from __future__ import annotations

from dataclasses import replace
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, model_validator

from traen.hr_quality.estimate import DriftEstimateParams, EstimateParams, estimate_values
from traen.hr_quality.methods import CorrectionAuthor, CorrectionMethod
from traen.transformers.fit_parser import FitRecord

__all__ = [
    "HR_NOT_MEASURED",
    "CorrectionAuthor",
    "CorrectionMethod",
    "HrCorrectionSpec",
    "HrLayer",
    "HrLayerInput",
    "HrLayerSummary",
    "HrSecond",
    "OverlapError",
    "build_layer",
]

#: The anomaly every transform of a recording with an active heart-rate correction carries: some of its heart
#: rate is not measured. The readers that take measured seconds only, or withhold, read it
#: (``traen.hr_quality.reads.hr_not_measured``).
HR_NOT_MEASURED = "hr_not_measured"


class HrSecond(StrEnum):
    MEASURED = "measured"
    ESTIMATED = "estimated"
    WITHHELD = "withheld"
    MISSING = "missing"


class HrCorrectionSpec(BaseModel):
    """One active correction as the transform lays it: the stretch in elapsed seconds, ``[start_s, end_s)``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    start_s: int
    end_s: int
    method: CorrectionMethod
    params: EstimateParams | DriftEstimateParams | None = None

    @model_validator(mode="after")
    def _coherent(self) -> HrCorrectionSpec:
        if not 0 <= self.start_s < self.end_s:
            raise ValueError("a correction's stretch is [start_s, end_s) with 0 <= start_s < end_s")
        if self.method.is_estimate != (self.params is not None):
            raise ValueError("an estimate carries its parameters, and only an estimate does")
        if self.method is CorrectionMethod.ESTIMATE_SAME_OUTPUT and not isinstance(self.params, EstimateParams):
            raise ValueError("estimate_same_output carries the first method's parameters")
        if self.method is CorrectionMethod.ESTIMATE_DRIFT_AWARE and not (
            isinstance(self.params, DriftEstimateParams) and self.params.drift_from_s == self.params.t_ref_s
        ):
            # The 15-minute variant (drift from a fixed knot) is a sensitivity the holdout prints, never a method.
            raise ValueError("estimate_drift_aware carries a drift held at zero before its first reference second")
        return self


class HrLayerInput(BaseModel):
    """What the transform is handed besides the recording: its active corrections, and the athlete's reported
    session RPE (the load's rung below the 80 % floor on a recording scored from heart rate alone)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    corrections: list[HrCorrectionSpec]
    reported_rpe: float | None = None


class OverlapError(ValueError):
    """Two active corrections of one recording overlap: which one a second follows would be a guess."""


class HrLayer(BaseModel):
    """The laid series of one recording, positionally aligned with its records."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: Measured and estimated heart rate; None where withheld or missing.
    values: list[float | None]
    provenance: list[HrSecond]

    def corrected(self, t: int) -> bool:
        return self.provenance[t] in (HrSecond.ESTIMATED, HrSecond.WITHHELD)

    def measured_records(self, records: list[FitRecord]) -> list[FitRecord]:
        """The records with every corrected second's heart rate blanked: the measured-only readers' input."""
        return [replace(r, hr=None) if self.corrected(t) else r for t, r in enumerate(records)]


class HrLayerSummary(BaseModel):
    """What a transform under a correction stores (``activity_results.hr_layer``); NULL on every recording
    without one. Seconds are timer seconds (pause-fill excluded)."""

    model_config = ConfigDict(extra="forbid")

    estimated_s: int
    no_reading_s: int
    measured_s: int
    #: The average over measured and estimated seconds (the device's own average stays as sent).
    avg_hr: int | None
    #: The highest measured second: a lower bound, since a true peak may lie in the corrected stretch.
    measured_max_hr: int | None
    #: The heart-rate load over measured seconds only (None under the 80 % floor): the load-gap check reads it.
    measured_hr_load: float | None
    #: Whether the efficiency factor may be read from measured seconds, and what it is read from.
    ef_eligible: bool
    ef_measured_minutes: float
    #: Mean output (run: m/s; ride: W) and mean heart rate over the same measured steady seconds.
    ef_output: float | None
    ef_hr: float | None


def build_layer(records: list[FitRecord], corrections: list[HrCorrectionSpec]) -> HrLayer:
    """Lay ``corrections`` over the device's heart rate. Raises :class:`OverlapError` on overlapping ones."""
    ordered = sorted(corrections, key=lambda c: c.start_s)
    for first, second in zip(ordered, ordered[1:], strict=False):
        if second.start_s < first.end_s:
            raise OverlapError(
                f"corrections [{first.start_s}, {first.end_s}) and [{second.start_s}, {second.end_s}) overlap"
            )
    values: list[float | None] = []
    provenance: list[HrSecond] = []
    for r in records:
        reading = None if r.is_pause or r.hr is None or r.hr <= 0 else float(r.hr)
        values.append(reading)
        provenance.append(HrSecond.MEASURED if reading is not None else HrSecond.MISSING)
    output = [None if r.is_pause or r.power is None else float(r.power) for r in records]
    n = len(records)
    for c in ordered:
        if c.params is not None and c.params.output_channel != "power":
            # No per-second grade-adjusted speed exists (``series``): such an estimate cannot have been fitted.
            raise ValueError(f"an estimate on {c.params.output_channel} has no per-second output to read")
        end = min(c.end_s, n)
        estimates = estimate_values(c.params, output) if c.params is not None else None
        for t in range(c.start_s, end):
            if records[t].is_pause:
                continue
            if estimates is not None:
                values[t], provenance[t] = estimates[t - c.start_s], HrSecond.ESTIMATED
            else:
                values[t], provenance[t] = None, HrSecond.WITHHELD
    return HrLayer(values=values, provenance=provenance)
