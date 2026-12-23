"""Issuing a prediction record when a plan write cuts a session revision (session stimulus
W2c; the doc's W2 item 6).

A prediction that can be recomputed after the fact is not a prediction: a changed anchor,
zone set or table would rewrite what was expected, and every score would drift with it.
So every write that creates or changes a run, bike or swim session records one prediction
for it, on the revision it cuts, in the same transaction (``traen.coach.write``), from the
write's one anchor read (:class:`~traen.analytics.prediction.snapshot.AnchorSnapshot`): the
same snapshot the minutes (W3e) and the effective intensity (W1b) derive from.

- **When.** Only with a revision that changes a prediction input (:data:`PREDICTION_INPUTS`,
  :func:`same_inputs`), or creates the session. A revision cut with the same input (an
  ordinal shift, a new acceptance or expectation, a title) carries the record in force
  forward, the same stored value, neither edited nor recomputed (the owner's D1,
  2026-10-03). A write whose only difference from the stored row is a derived value cuts
  no revision (the owner's ruling of 2026-10-02), so it issues nothing; a changed anchor or
  table issues nothing on its own. A refused write records nothing (its transaction never
  commits). A held session is not re-derived, so not re-predicted.
- **Never refuses the write.** When the anchor read failed, the record reads
  ``not predicted: anchors unavailable (<error class>)``; when the prediction itself
  raises, ``not predicted: prediction failed (<error class>)``, logged at warning.
- **Live analysis stays live.** The draft audit and the replay census analyse under the
  current conventions and record nothing; only a write issues a record.

:func:`traen.analytics.prediction.scoring.record_in_force` is the reading side.
"""

from __future__ import annotations

import datetime as dt
import json
from functools import partial

import structlog

from traen.analytics.audit.constants import DEFAULT_REFERENCE_FOR_SPORT
from traen.analytics.forecast.estimator import bout_duration_hours, bout_if, estimate_session_tss
from traen.analytics.prediction.models import (
    RECORD_BUDGET_BYTES,
    BoutHr,
    Lt1Used,
    OutputGroup,
    OwnHrUsed,
    PlannedAnalysis,
    PlannedLoad,
    PredictionInputs,
    PredictionRecord,
    RestingHrUsed,
    RpeGroup,
)
from traen.analytics.prediction.snapshot import AnchorSnapshot
from traen.analytics.prescription.analysis import analyse_session, lower_boundary, reads_easy
from traen.analytics.response.expected import expect_bout
from traen.analytics.response.models import ExpectedOutput
from traen.analytics.response.own_hr import SPORT as OWN_HR_SPORT
from traen.enums import SportType
from traen.intensity_domains import DOMAIN_TABLE
from traen.plan.schema import PlannedSession
from traen.schemas.interval_adherence import PlannedBout
from traen.transformers.plan_flattener import flatten_plan

log = structlog.get_logger(__name__)

#: The sports a prediction is recorded for.
PREDICTED_SPORTS = ("run", "bike", "swim")

#: Per sport, the resolver fields a prediction of that sport may read: its output anchor,
#: its LTHR, its individual LT1 and its HRmax. The record keeps the usable ones.
SPORT_ANCHOR_FIELDS: dict[str, tuple[str, ...]] = {
    "bike": ("ftp", "lthr_bike", "lt1_power", "max_hr_bike"),
    "run": ("threshold_speed", "lthr_run", "lt1_speed", "max_hr_run"),
    "swim": ("css", "lt1_swim_speed"),
}

#: What of a session a prediction is computed from: :func:`predict` reads its sport and its
#: prescription, and nothing else of it (its id, day, week, ordinal, title and purpose are not
#: read). The prescription counts whole, its own title, description and notes
#: included: naming the sub-fields the analysis and the forecast read would let a future
#: reader of another one carry a stale record forward, and the whole errs toward a fresh
#: record. The rest of what a record holds is the write's anchor snapshot. The athlete's own
#: heart-rate range alone also reads the session's date, to widen with the days ahead: a moved
#: session keeps the range it was issued with, a beat or two off in its width, and none is read
#: past the days ahead that were tested (``PredictionRecord.expected_hr_on``).
PREDICTION_INPUTS = ("sport", "prescription")


def same_inputs(before: dict | None, after: dict | None) -> bool:
    """Whether two revision-shaped session contents are the same prediction input. A revision
    cut with the same input carries the record in force forward instead of issuing a fresh
    one (the owner's D1, 2026-10-03): a new prediction comes with an authored change to what
    it is computed from. ``before`` is the stored session re-derived under the write's own
    anchors (``traen.coach.derived.baseline``), so a derived value alone never reads as a
    changed input. A creation (``before`` None) is always a new input."""
    if before is None or after is None:
        return False
    return all(before.get(field) == after.get(field) for field in PREDICTION_INPUTS)


def bout_key(bout: PlannedBout) -> str:
    """A planned bout's own prescription, as one short string: what a recorded expectation
    belongs to. A scorer applies an expectation only to a bout with the same key."""
    target = bout.intensity_zone or (
        f"{bout.intensity_percent:g}%" if bout.intensity_percent is not None else bout.intensity_offset
    )
    amount = (
        f"{bout.duration_seconds:g}s" if bout.duration_seconds is not None
        else f"{bout.distance_meters:g}m" if bout.distance_meters is not None else "open"
    )
    return f"{amount}@{target or '-'}/{bout.intensity_of or '-'}"


def not_predicted(reason: str, *, build: str | None = None) -> PredictionRecord:
    """A record that says why there is no prediction (the write still lands). ``build`` is
    the issuing build when the write knows it (a failed anchor read leaves no snapshot to
    carry it)."""
    return PredictionRecord(status="not_predicted", reason=reason, build=build)


def predict(session: PlannedSession, snapshot: AnchorSnapshot, *, day: dt.date | None = None) -> PredictionRecord:
    """The prediction for one run, bike or swim ``session`` as this write stores it,
    under ``snapshot``. Pure: it reads nothing but its arguments. ``day`` is the session's date,
    which the athlete's own heart-rate range widens with; without one there is no such range."""
    sport = session.sport
    profile, zone_sets = snapshot.resolver()
    estimate = estimate_session_tss(session, profile, zone_sets)
    analysis = analyse_session(session, profile, zone_sets, tss=estimate.tss)
    if analysis is None:  # pragma: no cover - PREDICTED_SPORTS are the analysed sports
        raise ValueError(f"no prescription analysis for sport {sport!r}")

    hr: dict[tuple, list[int]] = {}
    rpe: dict[tuple, list[int]] = {}
    output: dict[ExpectedOutput, list[int]] = {}
    structure = session.prescription.model_dump().get("session_structure") or []
    own_hr = snapshot.own_hr if sport == OWN_HR_SPORT and day and {"ftp", "lthr_bike"} <= profile.keys() else None
    start_s: float | None = 0.0  # where the bout starts in the session; None once an earlier one could not be timed
    after_harder = False  # whether a bout above the low domain came before it
    for bout in flatten_plan(SportType(sport), structure):
        own = partial(own_hr.expected, start_s=start_s, after_harder=after_harder, day=day, ftp=profile["ftp"],
                      lthr=profile["lthr_bike"]) if own_hr and start_s is not None else None
        expectation = expect_bout(bout, sport, profile, zone_sets, own=own)
        hours = bout_duration_hours(bout, bout_if(bout, profile, zone_sets, sport)[0], profile, sport)
        after_harder = after_harder or not reads_easy(bout, sport, profile, zone_sets)
        start_s = start_s + hours * 3600.0 if start_s is not None and hours is not None else None
        if expectation is None:
            continue
        if expectation.hr is not None:
            hr.setdefault((bout_key(bout), expectation.hr), []).append(bout.order)
        if expectation.rpe is not None:
            key = (expectation.rpe.label, expectation.rpe.low, expectation.rpe.high)
            rpe.setdefault(key, []).append(bout.order)
        if expectation.output is not None:
            output.setdefault(expectation.output, []).append(bout.order)

    fraction, source = lower_boundary(DEFAULT_REFERENCE_FOR_SPORT[sport], profile)
    instrument = snapshot.instrument
    resting = (
        RestingHrUsed(bpm=instrument.resting_hr, observed_on=instrument.resting_hr_observed_on)
        if sport != "swim" and instrument.resting_hr is not None else None
    )
    own_used = OwnHrUsed(
        fitted_for=own_hr.fitted_for, rides=own_hr.line.sessions, judged=own_hr.judged, held=own_hr.held
    ) if own_hr and any(expected.basis == "own_rides_indoors" for _, expected in hr) else None
    inputs = PredictionInputs(
        read_on=snapshot.read_on,
        anchors={k: snapshot.anchors[k] for k in SPORT_ANCHOR_FIELDS[sport] if k in snapshot.anchors},
        zone_sets={
            f"{key[0]}/{key[1]}": [
                (str(z["name"]), round(float(z["lower"]), 4),
                 round(float(z["upper"]), 4) if z.get("upper") is not None else None)
                for z in zones
            ]
            for key, zones in sorted(snapshot.zone_sets.items())
            if key[0] == sport and key in DOMAIN_TABLE and zones
        },
        lt1=Lt1Used(fraction=fraction, source=source),
        instrument=instrument.run if sport == "run" else instrument.bike if sport == "bike" else None,
        resting_hr=resting,
        own_hr=own_used,
    )
    return PredictionRecord(
        status="predicted",
        build=snapshot.build,
        tables=dict(snapshot.tables),
        inputs=inputs,
        analysis=PlannedAnalysis(
            computed_class=analysis.computed_class,
            class_source=analysis.class_source,
            resolution=analysis.resolution,
            effective_intensity=analysis.effective_intensity,
            effective_by=analysis.effective_by,
            minutes=analysis.minutes,
            work_minutes=analysis.work_minutes,
            domain_minutes=dict(analysis.domain_minutes),
            label_minutes=dict(analysis.label_minutes),
        ),
        load=PlannedLoad(
            tss=estimate.tss,
            confidence=estimate.confidence,
            basis=sorted((estimate.reason or "").split(",")) if estimate.reason else [],
        ),
        expected_hr=[BoutHr(orders=orders, bout=key, hr=expected) for (key, expected), orders in hr.items()],
        expected_rpe=[
            RpeGroup(orders=orders, label=label, low=low, high=high)
            for (label, low, high), orders in rpe.items()
        ],
        expected_output=[OutputGroup(orders=orders, output=expected) for expected, orders in output.items()],
    )


def prediction_for_write(
    session: PlannedSession, snapshot: AnchorSnapshot | None, *, failed: str | None, day: dt.date | None = None
) -> dict | None:
    """The ``plan_revisions.prediction`` value a write stores on the revision it cuts for
    ``session``: None for a sport that is not predicted (strength, other), else the record
    in its stored form. ``failed`` is the class name of the error the write's anchor read
    raised, when it raised. Never raises: a prediction never costs the write."""
    if session.sport not in PREDICTED_SPORTS:
        return None
    if failed is not None or snapshot is None:
        return not_predicted(f"anchors unavailable ({failed or 'not read'})").stored()
    try:
        stored = predict(session, snapshot, day=day).stored()
    except Exception as exc:  # noqa: BLE001 — a prediction never costs the write
        log.warning("plan write prediction failed", session_id=session.id, error=type(exc).__name__,
                    exc_info=exc)
        return not_predicted(f"prediction failed ({type(exc).__name__})", build=snapshot.build).stored()
    size = record_bytes(stored)
    if size > RECORD_BUDGET_BYTES:
        log.warning("plan write prediction over budget", session_id=session.id, bytes=size)
    return stored


def record_bytes(stored: dict) -> int:
    """A stored record's size, as compact JSON: what the 4 KB budget is held to."""
    return len(json.dumps(stored, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
