"""Pydantic output models for the `training_forecast` tool.

The projection carries numbers and no flags. CTL, ATL and TSB are load-model descriptors: no
TSB floor is a validated injury or readiness threshold (E-S95, E-S195), so none raises a flag.
It carries no ratio against a baseline either: no acute:chronic ratio (E-S35) and no change in
planned load against the week before (E-S20: the 10 % rule does not predict injury, and no
source studied a multi-sport planned-load ramp), so neither is printed for a reader to put a
threshold on (WORKLOG D227; ``audit-no-acwr`` holds this package to it). How a week's load
compares with the ones around it is read off the weeks' own ``planned_tss``.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from traen.analytics.estimate_labels import LOAD_MODEL_KEYS, labels_for
from traen.analytics.load import DailyLoadPoint
from traen.analytics.threshold_state.models import AnchorUse

_CFG = ConfigDict(extra="forbid")

#: A session estimate's reason token when it left bouts it could not time unloaded: a
#: distance bout with no speed reference (a swim in metres without a CSS) or an open step
#: with no time, and no authored total to time them. The ``tss`` is then a partial sum.
NO_DURATION = "no_duration"
#: A planned swim's reason token, on every one: its load is the flat rate on its planned minutes
#: (``traen/swim_load.py``), so its confidence is low and no intensity is in it.
SWIM_FLAT_RATE = "swim_flat_rate"
#: A session estimate's reason token when those bouts took their time from the session's
#: authored total (``general_info.estimated_duration_minutes``; 2026-10-04's first-Sunday
#: audit, ``estimator._authored_remainder_hours``).
AUTHORED_DURATION = "authored_duration"


class SessionEstimate(BaseModel):
    """Estimated load for one planned session."""

    model_config = _CFG
    sport: str
    title: str
    tss: float
    confidence: Literal["ok", "low"] = "ok"
    reason: str | None = None  # why confidence is low (e.g. "rpe_fallback", "coarse_strength")
    #: ``tss`` by what each part stands on (``estimator.load_basis``): ``power``, ``hr``, ``pace``,
    #: ``rpe``, ``open`` or ``flat``. The plan audit's ramp sums it per sport for the session
    #: write's answer (E-S100); left out of every dump.
    load_by_basis: dict[str, float] = Field(default_factory=dict, exclude=True)

    @property
    def doubtful(self) -> bool:
        """Whether the low-confidence notes name it: low confidence for a reason other than a
        swim's flat rate, which is the rule and would bury the real ones."""
        return self.confidence == "low" and self.reason != SWIM_FLAT_RATE

    @property
    def untimed(self) -> bool:
        """Whether work it could not time is left out (``no_duration``): ``tss`` is then a partial sum."""
        return NO_DURATION in (self.reason or "").split(",")


class DurationResult(BaseModel):
    """Derived total duration for one structured session.

    minutes is the sum of every resolvable flattened bout (a partial sum when
    not fully resolved). resolved is False when at least one bout produced no
    duration (an open step with no time, or a distance step with no
    threshold_speed). unresolved_steps names those bouts.
    """

    model_config = _CFG
    minutes: float
    resolved: bool
    unresolved_steps: list[str] = Field(default_factory=list)


#: The profile key under which ``zones_view.resolver_inputs`` hands the forecast the
#: :class:`ExecutedInstrument`. It is the one non-anchor entry in that profile, so a
#: reader that lists the profile's anchors goes through :func:`anchors_only`.
EXECUTED_INSTRUMENT_KEY = "executed_instrument"


class ExecutedInstrument(BaseModel):
    """What the executed side will score a run or a ride with, as of the day it is read,
    and the resting HR it would use (session stimulus W3c, decision D3).

    The sync transform scores on the stale-inclusive anchor set
    (``build_threshold_dict(include_stale=True)``): a run pace-first when that set has a
    threshold pace, a ride on power when it has an FTP, else HR. An HR-anchored planned
    bout forecasts on the same instrument, so its instrument is chosen from that same set,
    fresh or stale-admitted. Only the CHOICE reads it: the stale values themselves never
    leave ``zones_view``, so none reaches a target, an export, the analysis or the
    forecast's own arithmetic, which keep the targeting (default) pass.

    ``resting_hr`` is ``wellness_view.observed_resting_hr``, the reader the transform uses,
    with ``resting_hr_observed_on`` as its provenance.

    ``hr_load_inputs`` holds the stored profile entry the HR load's weighting takes, put
    there by the one anchor snapshot (``zones_view.anchor_snapshot``) and handed to
    ``garmin.hr_load_model`` by the forecast's HR rung, so an HR-only bout is forecast on
    the weighting the transform will score it with (gap 14's scope amendment of
    2026-10-02, extended to the forecast; the harness's ``life-stage-boundary`` guard
    holds it to that one read and that one hand-off). It is a load formula's input, never
    a trigger for questions, domains or inferences, and it is never serialised: no
    prediction record, audit payload or dump carries it.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    run: Literal["pace", "hr"]
    bike: Literal["power", "hr"]
    resting_hr: float | None = None
    resting_hr_observed_on: dt.date | None = None
    hr_load_inputs: dict[str, str] = Field(default_factory=dict, exclude=True, repr=False)

    @classmethod
    def judged_on(cls, anchors: dict) -> ExecutedInstrument:
        """The choice made on ``anchors`` alone: pace with a threshold speed, power with an
        FTP, else HR; no resting HR. What a profile that did not come from
        ``resolver_inputs`` (a hand-built one) is forecast with."""
        return cls(
            run="pace" if anchors.get("threshold_speed") is not None else "hr",
            bike="power" if anchors.get("ftp") is not None else "hr",
        )

    @classmethod
    def of(cls, profile: dict) -> ExecutedInstrument:
        """The instrument ``resolver_inputs`` put in ``profile``, else the one judged on it."""
        found = profile.get(EXECUTED_INSTRUMENT_KEY)
        return found if isinstance(found, cls) else cls.judged_on(profile)


def anchors_only(profile: dict) -> dict:
    """``profile`` without the :data:`EXECUTED_INSTRUMENT_KEY` entry: its anchor values."""
    return {k: v for k, v in profile.items() if k != EXECUTED_INSTRUMENT_KEY}


class WeekProjection(BaseModel):
    """End-of-week projected state for one ISO week (at the horizon, for the last)."""

    model_config = _CFG
    iso_week: str
    planned_tss: float
    #: The AUTHORED half of `planned_tss` — what the coach actually wrote.
    #: Reported separately because the two are answerable by different people: a
    #: coach can move `session_tss`, and cannot move `commitment_tss` at all.
    session_tss: float = 0.0
    #: Expected load from standing commitments (gap 22) — recurring activity the
    #: plan may not author. DECLARED, never fitted: the realisation rate is
    #: reported beside it and never substituted into the projection, because a
    #: fitted rate would move the projected CTL because the athlete had a holiday.
    commitment_tss: float = 0.0
    end_ctl: float | None = None
    end_atl: float | None = None
    end_tsb: float | None = None
    #: Set on the anchor's own week only, which the projection enters part-way:
    #: ``executed_through`` is the anchor date, and ``executed_tss`` the load executed in the
    #: week through it (None when the caller did not read it). ``planned_tss`` is then what
    #: is still to come: today's sessions with no activity yet, and the days after.
    executed_through: dt.date | None = None
    executed_tss: float | None = None


class SportWeekProjection(BaseModel):
    """One sport's planned load and end-of-week state for one ISO week: the week's arithmetic over
    that sport's load alone (WORKLOG D227, E-S213).

    Each sport's curve starts from its own recorded history on the anchor date, by the rule the
    ``fitness`` table's per-sport columns follow (``load.sport_seed_states``), and takes that
    sport's sessions and commitments; one set of time constants, so the sports' rows, ``other``
    included, sum to the week's own (the recurrence is linear), within rounding. Named as the load
    model names its figures (``estimate_labels``), never fitness, fatigue or form, and with no TSB
    band: those bands were set for the total (E-S195)."""

    model_config = _CFG
    iso_week: str
    sport: str
    planned_tss: float
    #: ``planned_tss`` by what it stands on: each session's ``load_by_basis``, and ``commitment``
    #: for a commitment's declared load (E-S100).
    planned_by_basis: dict[str, float] = Field(default_factory=dict)
    end_ctl: float | None = None
    end_atl: float | None = None
    end_tsb: float | None = None


#: The per-sport table's columns, as ``training_forecast`` prints it (one TSV row per week and sport).
SPORT_COLUMNS = list(SportWeekProjection.model_fields)
#: What the per-sport rows are, in ``ForecastResult.labels`` beside the CTL, ATL and TSB labels.
SPORTS_LABEL = (
    "each sport's planned load (planned_by_basis: what it stands on; in the week under way, only what is still to "
    "come) and its CTL, ATL and TSB at the week's end: "
    "the same averages over that sport's load alone, started from its own recorded history; the rows, other "
    "included, sum to the week's. strength includes rehab and mobility routines; a swim's load is a flat rate on "
    "its minutes"
)


class SeedState(BaseModel):
    """The real CTL/ATL/TSB at the anchor date — the projection's splice point."""

    model_config = _CFG
    anchor_date: dt.date
    ctl: float | None = None
    atl: float | None = None
    tsb: float | None = None
    anchored: bool = True  # False when there was insufficient executed history


class ForecastResult(BaseModel):
    """Full forecast payload (human render + --json)."""

    model_config = _CFG
    seed: SeedState
    #: The anchors a session target may name, each with its one status today
    #: (``threshold_state.status``) and what the estimates did with it — the same statement
    #: ``training_load``, ``plan_audit``, ``thresholds`` and ``athlete_overview`` make (the
    #: toolkit evaluation's item 9). Only a current anchor reaches the estimates.
    anchors: list[AnchorUse] = Field(default_factory=list)
    weeks: list[WeekProjection] = Field(default_factory=list)
    #: Each week's rows per sport (:class:`SportWeekProjection`), when the caller seeded the sports;
    #: weeks in order, sports in ``SportType`` order.
    sports: list[SportWeekProjection] = Field(default_factory=list)
    coverage: str = ""
    notes: list[str] = Field(default_factory=list)
    #: What the projected CTL/ATL/TSB and each threshold the estimates used ARE, from
    #: ``traen.analytics.estimate_labels`` (G5, card 14). A projection is the load
    #: model's arithmetic over planned load, not a prediction of fitness or form.
    labels: dict[str, str] = Field(default_factory=lambda: labels_for(LOAD_MODEL_KEYS))
    #: Every projected day, oldest first, the day after the anchor up to the horizon, and the
    #: anchor itself when a session is still due on it. A week's ``end_*`` is its last day
    #: here. The dashboard's trajectory draws it; ``exclude`` keeps it out of every dump, so
    #: ``training_forecast`` publishes the weeks and nothing more.
    days: list[DailyLoadPoint] = Field(default_factory=list, exclude=True)
