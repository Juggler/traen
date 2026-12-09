"""The run's planned load against its recorded load: a calibration of the load estimator (WORKLOG D230, E-S211).

The brief's dose ``calibration`` (``traen.coach.dose``): over the ``CALIBRATION_DAYS`` to today, each run session an
activity matched (``ActivityResult.planned_session_id``) is a pair of two estimates of one session's load, the
plan's forecast on the run's own day (``estimate_session_tss`` on ``resolver_inputs`` at ``scoring_horizon(day)``,
the thresholds that day held: the load census's ``planned_vs_actual``, ``traen db load-census``) and the load the
recording stored. The median of recorded ÷ planned, with its interquartile range and n, is printed once at least
``MIN_PAIRS`` pairs exist: the 11-30 census read 0.87, the forecast about 15 % above the recording, mostly on the
RPE fallback.

Which runs pair (the sport-science pre-review's must 9, its post-review's should 5):

- **one recording per session**: of a session's matched recordings the longest by minutes, so a session recorded
  twice pairs once;
- **done as planned in minutes**: the recording's minutes within rule 0's band of the plan's
  (``execution.in_done_band``, E-S182), so a run cut short or run long is not read as an estimator error;
- **a load measured on the run** (:data:`MEASURED_BASES`: power, HR, pace), never a self-reported RPE or a stated
  load, which measure nothing the forecast does not assume, the duration fallback, the frozen plan estimate a tick
  stores, or a load not derived;
- **a positive forecast**.

Both sides' bases are counted: each recording's ``load_basis`` and each forecast's largest part
(``SessionEstimate.load_by_basis``). It compares two estimates of the same sessions, not a load against a baseline,
so it is no progression ratio (E-S20, E-S35 do not apply): a calibration fact, never a gate. The 60 days and the 5
pairs are heuristics; a median of 5 has a confidence interval about as wide as its range (E-S211).
"""

from __future__ import annotations

import datetime as dt
import statistics
from collections import Counter

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from traen.enums import LoadBasis

#: The days read, today included.
CALIBRATION_DAYS = 60
#: The fewest pairs a median is printed on.
MIN_PAIRS = 5
#: The recorded loads a pair takes: measured on the run (E-S211).
MEASURED_BASES = frozenset({LoadBasis.POWER, LoadBasis.HR, LoadBasis.PACE})


class RunCalibration(BaseModel):
    """The median of recorded ÷ planned over the pairs, its quartiles, and each side's bases counted."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    n: int
    median: float
    q1: float
    q3: float
    recorded_bases: dict[str, int]
    planned_bases: dict[str, int]


def calibration_of(pairs: list[tuple[float, float, str, str]]) -> RunCalibration | None:
    """The calibration of ``pairs`` (recorded load, planned load, recorded basis, planned basis), or None
    below ``MIN_PAIRS``. Pure."""
    if len(pairs) < MIN_PAIRS:
        return None
    ratios = [recorded / planned for recorded, planned, _, _ in pairs]
    q1, _, q3 = statistics.quantiles(ratios, n=4, method="inclusive")
    return RunCalibration(
        n=len(pairs), median=statistics.median(ratios), q1=q1, q3=q3,
        recorded_bases=dict(Counter(basis for _, _, basis, _ in pairs).most_common()),
        planned_bases=dict(Counter(basis for _, _, _, basis in pairs).most_common()),
    )


def run_load_calibration(session: Session, *, today: dt.date) -> RunCalibration | None:
    """The run calibration of the ``CALIBRATION_DAYS`` to ``today`` (the module docstring), read in the
    caller's athlete scope; None below ``MIN_PAIRS`` pairs. Each pairing day's thresholds are read once,
    their sources primed in one batch."""
    from traen.analytics.activity_history import activities_on_days
    from traen.analytics.audit.common import session_minutes
    from traen.analytics.execution import in_done_band
    from traen.analytics.forecast.estimator import estimate_session_tss
    from traen.analytics.threshold_state.candidates import prime_threshold_reads
    from traen.analytics.zones_view import resolver_inputs, scoring_horizon
    from traen.db.models import ActivityResult
    from traen.enums import SportType
    from traen.plan.loader import sessions_by_id
    from traen.timezone import athlete_day, athlete_zone

    zone = athlete_zone()
    one: dict[str, ActivityResult] = {}
    for a in activities_on_days(session, today - dt.timedelta(days=CALIBRATION_DAYS - 1), today):
        held = one.get(a.planned_session_id)
        if a.sport_type is SportType.RUN and a.planned_session_id and (
                held is None or float(a.duration_minutes or 0) > float(held.duration_minutes or 0)):
            one[a.planned_session_id] = a
    runs = [a for a in one.values() if a.load_basis in MEASURED_BASES and a.load_score and a.load_score > 0]
    planned = sessions_by_id(session, one)
    done = [(a, planned[a.planned_session_id][1]) for a in runs if a.planned_session_id in planned
            and in_done_band(float(a.duration_minutes or 0), session_minutes(planned[a.planned_session_id][1]))]
    if len(done) < MIN_PAIRS:
        return None
    horizons = {day: scoring_horizon(day) for day in sorted({athlete_day(a.started_at, zone) for a, _ in done})}
    prime_threshold_reads(session, horizons.values())
    inputs = {day: resolver_inputs(session, as_of=horizon) for day, horizon in horizons.items()}
    pairs = []
    for activity, plan in done:
        estimate = estimate_session_tss(plan, *inputs[athlete_day(activity.started_at, zone)])
        if estimate.tss <= 0:
            continue
        basis = max(estimate.load_by_basis.items(), key=lambda kv: (kv[1], kv[0]))[0] if estimate.load_by_basis else "-"
        pairs.append((float(activity.load_score), estimate.tss, activity.load_basis.value, basis))
    return calibration_of(pairs)
