"""The prediction record's shapes (session stimulus W2c). The anchor snapshot a write reads
is :mod:`traen.analytics.prediction.snapshot`.

**The prediction record** (:class:`PredictionRecord`) is what a planned run, bike or swim
session was expected to be when it was written, fixed before the observation: W1's
prescription analysis (the computed class, the minutes per domain, the effective
intensity), the forecast load and its basis (W3), W2b's expected HR per steady bout,
expected RPE per work bout and expected power or pace per HR- or RPE-authored bout, and
enough to reproduce it (the anchors with their provenance, the zone sets, the LT1 fraction
with its source, the resting HR, the table hashes, the issuing build's commit). It rides on the session's plan revision
(``plan_revisions.prediction``) and is never edited or recomputed.

Every value is a prediction under the app's conventions, never what a session delivers
to the athlete.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from traen.analytics.forecast.models import NO_DURATION
from traen.analytics.prediction.snapshot import AnchorProvenance
from traen.analytics.response.models import ExpectedHr, ExpectedOutput
from traen.analytics.response.own_hr import within_reach
from traen.intensity_domains import IntensityLabel
from traen.schemas.plan_vocabulary import ComputedClass

_CFG = ConfigDict(extra="forbid", frozen=True)

#: The record's shape version, so a reader can tell a later shape apart.
PREDICTION_SCHEMA = 1

#: The record's budget per session revision (the doc's performance criterion).
RECORD_BUDGET_BYTES = 4096


class Lt1Used(BaseModel):
    """The lower boundary the session's analysis rendered against, as a fraction of the
    sport's anchor, and where it came from: the individual LT1 anchor, or the labelled
    proxy (``ftp_fraction_0.75``)."""

    model_config = _CFG
    fraction: float
    source: str


class RestingHrUsed(BaseModel):
    """The resting HR an HR-model forecast used, with the wellness day it was observed on."""

    model_config = _CFG
    bpm: float
    observed_on: dt.date | None = None


class OwnHrUsed(BaseModel):
    """The athlete's own heart-rate line a bout's expected HR was read from (``own_hr.OwnHr``): the day it was fitted
    for, on how many rides, and how many of the stretches it was replayed on it held."""

    model_config = _CFG
    fitted_for: dt.date
    rides: int
    judged: int
    held: int


class PredictionInputs(BaseModel):
    """Enough to reproduce the prediction: what it was computed from."""

    model_config = _CFG
    read_on: dt.date
    #: The session's sport's anchors (its output anchor, LTHR, LT1 and HRmax fields) that
    #: were usable, each with its provenance. Absent means not usable then.
    anchors: dict[str, AnchorProvenance] = Field(default_factory=dict)
    #: The athlete's declared zone sets of the session's sport, ``"sport/metric"`` ->
    #: ``[name, lower, upper]`` per zone. A system not listed was read on its served
    #: defaults, which the ``domain_table`` hash covers.
    zone_sets: dict[str, list[tuple[str, float, float | None]]] = Field(default_factory=dict)
    lt1: Lt1Used | None = None
    #: The executed instrument a HR-anchored bout of this sport forecasts on (W3c); None for
    #: a swim.
    instrument: Literal["pace", "power", "hr"] | None = None
    resting_hr: RestingHrUsed | None = None
    #: Only where a bout's expected HR is the athlete's own range. The line's coefficients are not kept: the range is.
    own_hr: OwnHrUsed | None = None


class PlannedAnalysis(BaseModel):
    """W1's prescription analysis, as recorded: the planned class is ``computed_class``."""

    model_config = _CFG
    computed_class: ComputedClass | None = None
    class_source: Literal["bands", "volume_gate"] | None = None
    resolution: Literal["clean", "approximate", "unresolved"]
    effective_intensity: Literal["hard", "quality", "easy"]
    effective_by: Literal["label", "structure", "both"]
    minutes: float
    work_minutes: float = 0.0
    domain_minutes: dict[str, float] = Field(default_factory=dict)
    label_minutes: dict[str, float] = Field(default_factory=dict)


class PlannedLoad(BaseModel):
    """The forecast load (W3) and its basis: the estimator's reason tokens, empty when every
    bout resolved cleanly (``hr_mapped_to_power``, ``hr_load_trimp_lthr``, ``rpe_fallback``,
    ``anchor_unusable`` ...); a swim's always names ``swim_flat_rate``. An older swim record
    holds its load on the retired pace scale, and no score reads that figure."""

    model_config = _CFG
    tss: float
    confidence: Literal["ok", "low"]
    basis: list[str] = Field(default_factory=list)

    @property
    def untimed(self) -> bool:
        """Whether the forecast left work it could not time unloaded (``no_duration``): its
        ``tss`` is a partial sum, not what the session was expected to cost, so plan_compare
        never compares it (2026-10-04's first-Sunday audit)."""
        return NO_DURATION in self.basis


class BoutHr(BaseModel):
    """The expected HR of the steady bouts at ``orders`` (their flattened order), one entry
    per distinct bout and expectation, with the bouts' own prescription
    (:func:`traen.analytics.prediction.record.bout_key`), so a scorer applies it only to the
    bouts it was predicted for."""

    model_config = _CFG
    orders: list[int]
    bout: str
    hr: ExpectedHr


class RpeGroup(BaseModel):
    """The expected RPE of the work bouts at ``orders``: one entry per distinct expectation."""

    model_config = _CFG
    orders: list[int]
    label: IntensityLabel
    low: float | None = None
    high: float | None = None


class OutputGroup(BaseModel):
    """The expected power or pace of the HR- or RPE-authored work bouts at ``orders``: one
    entry per distinct expectation (always approximate and low confidence)."""

    model_config = _CFG
    orders: list[int]
    output: ExpectedOutput


class PredictionRecord(BaseModel):
    """What one planned run, bike or swim session was predicted to be when it was written.

    ``status`` is ``not_predicted`` when the write could not predict (its anchor read
    failed, or the prediction itself raised), with ``reason`` saying why; such a record
    carries nothing else, and the write still lands.
    """

    model_config = _CFG
    v: int = PREDICTION_SCHEMA
    status: Literal["predicted", "not_predicted"]
    reason: str | None = None
    #: The commit of the build that issued it (None when a failed anchor read left the
    #: write no snapshot to name it).
    build: str | None = None
    tables: dict[str, str] = Field(default_factory=dict)
    inputs: PredictionInputs | None = None
    analysis: PlannedAnalysis | None = None
    load: PlannedLoad | None = None
    expected_hr: list[BoutHr] = Field(default_factory=list)
    expected_rpe: list[RpeGroup] = Field(default_factory=list)
    #: W2b's expected power or pace of HR- or RPE-authored work bouts (the doc's W2 item 3),
    #: recorded with the rest so the session view shows it from the record. A record issued
    #: before it was recorded has none, and none is recomputed for it.
    expected_output: list[OutputGroup] = Field(default_factory=list)

    @property
    def predicted(self) -> bool:
        return self.status == "predicted"

    def expected_hr_on(self, day: dt.date) -> list[BoutHr]:
        """The expected heart rates that hold for the session on ``day``: a session moved further ahead than the
        athlete's own line was tested keeps its record, and its own range is not read there."""
        own = self.inputs.own_hr if self.inputs else None
        if own is None or within_reach(own.fitted_for, day):
            return self.expected_hr
        return [entry for entry in self.expected_hr if entry.hr.basis != "own_rides_indoors"]

    def stored(self) -> dict[str, Any]:
        """The JSONB form ``plan_revisions.prediction`` holds: None values left out, defaults and
        empties kept (a dump carries ``tables: {}`` and ``expected_hr: []``)."""
        return self.model_dump(mode="json", exclude_none=True, exclude_defaults=False)
