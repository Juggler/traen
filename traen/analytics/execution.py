"""Assemble completed-vs-planned execution reports (read time).

The single chokepoint that turns "what was planned" (the plan store) plus "what
was executed" (the activity mirror) into the canonical :class:`WeekExecutionReport` /
:class:`SessionExecutionReport` artifacts consumed by `week_review(detail)` and the
dashboard plan payload.

Compute placement: sync stores FACTS — the detected ``interval_analysis`` and
the ``planned_session_id`` linkage. Everything comparative is derived here at
read time: interval adherence is RECOMPUTED from the stored analysis against
the CURRENT plan prescription (``adherence.classify`` is pure compute), so a
plan edit after sync never leaves a stale comparison. The stored
``interval_adherence`` column is only a fallback when live recompute fails, and then
only for the session the sync linked it to.
The prescription is resolved on the anchors in force on the activity's own day,
as ``session_structure`` and the stored adherence resolve it, never on a later
retest's (:func:`build_week_execution_report`).

**The status ladder** (WORKLOG WP16, D39). A session's status is decided here, on read, and every
surface takes it from the report: the Week, Session, Today and Activity screens, Stats,
and ``week_review`` (D297). Nothing stored holds it, so a rule change
reaches every past week without a retransform. The first rung is
:func:`traen.analytics.week.status_on`: ``completed`` when an activity matched the session,
else ``planned``, ``today`` or ``missed``. A completion is then judged on what the plan asked
for, in a measure the plan and the record share (:func:`_classify_completed`):

0. **Done within 20 %** (the owner's rule, WORKLOG D192): a run, ride or swim whose minutes, or
   whose load, is 80 to 120 % of the plan's estimate is ``completed``, whatever the rules below
   would say; one of the two is enough. A swim that skipped one set and swam the distance
   elsewhere reads done. Load is compared only where the plan's load is the prediction in force
   (run, ride, swim), never an untimed partial sum, and only a measured or stated recorded load
   (:data:`COMPARABLE_LOAD_BASES`, E-S182). Strength is judged by its set log alone.
1. **Strength** is judged by its set log: ``partial`` when the required sets done (performed, or
   done as prescribed) are under 85 % of those planned (E-S308); a skipped set is not done (WORKLOG
   D40). An exercise the plan marks ``nice_to_have`` counts on neither side, unless all are.
   Minutes never judge it, and with no set log it stays completed.
2. **A typed entry** (``data_tier`` ``volume_only``: typed into Garmin Connect) **or a
   self-report** (``manual``: the dashboard tick, ``log_activity``) gets no minutes verdict: its
   minutes were typed, not recorded.
3. **Minutes are judged on the steps a recording covers**: the minutes of the plan's steps other
   than its warm-up and cool-down, which the athlete often leaves unrecorded, when it times each
   of them. When one of them is untimed (a distance rep, an open step), the estimate less each
   warm-up and cool-down step's estimated minutes (its time, or its distance timed as the
   estimator times it, on the session day's anchors; a step that cannot be timed takes nothing
   off), never the timed steps alone (for 6 x 800 m with 90 s jogs, only the 9 minutes of jogs);
   none when that leaves nothing or there is no estimate. The estimate when the plan has no other
   step. Under 85 % of them is ``partial`` (E-S146).
4. **A planned distance**, the sum of the plan's structured step distances and never a figure in
   its prose (WORKLOG D38) nor an estimated one (D40), is met at 90 % covered however fast, and
   then minutes do not judge, but only when every step that covers ground states a distance: a
   rest in place (a ``rest`` step, as a swim writes its rests, or a recovery in the style
   ``standing``, ``full_stop`` or ``wall_rest``) needs none, while a jog between reps leaves
   ground the sum does not hold. A distance not met, not stated whole, or a recording with none,
   leaves the judgement to rule 3 (E-S146).
5. **A set with no rep paired** reads ``modified``, never ``partial``: a rep the comparator
   cannot pair is no proof it was skipped. Rule 3 still finds a shortfall.
6. **Modified by minutes** only when the recording is more than 25 % longer than the plan's
   estimate and the plan states no distance at all. **6b.** An interval plan of three or more
   reps (the comparator's, :func:`~traen.analytics.adherence.comparator_plan`: an easy lead-in
   is no rep) done with no work bout detected reads ``modified`` too; with no interval analysis
   stored, only a full run or ride recording the bout detector read as one ``continuous``
   effort on FTP or threshold speed, against reps each with a stated target above low
   intensity, on a run a threshold-pace target, and between each rep and the next a recovery
   that would have shown (:func:`_recovery_shows`; E-S143).

``partial`` wins over ``modified``.
"""

from __future__ import annotations

import datetime
import logging
from collections.abc import Callable, Collection, Mapping
from typing import Any, NamedTuple

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.activity_history import activities_on_days
from traen.analytics.adherence import (
    BOUT_CREDIT_DEVIATING,
    BOUT_CREDIT_ON_TARGET,
    EXTRA_REP_PENALTY,
    EXTRA_REP_PENALTY_CAP,
    adherence_to_dict,
    classify,
    comparator_plan,
    declares_test,
    planned_target,
    prescribes_graded_stages,
    prescribes_low_intensity,
    prescribes_repetitions,
    stage_evidence,
)
from traen.analytics.commitment_match import attribute_activities
from traen.analytics.efficiency import effort_beyond_record, intensity_ratio_basis, resolve_effort
from traen.analytics.forecast.estimator import bout_duration_hours, bout_if, estimate_session_tss
from traen.analytics.forecast.models import SWIM_FLAT_RATE
from traen.analytics.hr_findings import findings_by_raw
from traen.analytics.key_part import KeyPartInputs, ZoneMinutes, key_part_facts
from traen.analytics.prediction.models import BoutHr, PredictionRecord
from traen.analytics.prediction.record import PREDICTED_SPORTS, bout_key
from traen.analytics.prediction.scoring import (
    UNTIMED_LOAD,
    RecordInForce,
    RevisionStamp,
    anchors_changed,
    record_in_force,
    session_revisions,
)
from traen.analytics.response.expected import score_hr, summarise
from traen.analytics.response.own_hr import why_not_compared
from traen.analytics.streams import activity_stream
from traen.analytics.strength_execution import build_strength_execution
from traen.analytics.threshold_state.candidates import athlete_flagged
from traen.analytics.threshold_state.horizon import ScoringHorizon
from traen.analytics.week import (
    PlannedSessionEntry,
    WeekSummary,
    get_week_execution_summary,
    status_on,
)
from traen.analytics.zones_view import (
    build_threshold_dict,
    get_current_training_zones,
    scoring_horizon,
    to_resolver_dict,
    transform_anchors,
)
from traen.db.errors import loggable_traceback
from traen.db.models import ActivityResult, ActivitySplit
from traen.enums import HrSource, LoadBasis, SportType
from traen.intensity_domains import DOMAIN_TABLE, base_zone_name
from traen.intensity_resolver import anchor_value, anchor_zone_key
from traen.memo import memoized, tenant_key
from traen.plan.commitment_read import list_commitments
from traen.plan.loader import load_week_file
from traen.plan.schema import PlannedSession
from traen.rpe import authored_rpe
from traen.schemas.execution import (
    BoutView,
    ComponentScores,
    ExecutionStatus,
    HrVsExpected,
    MetricDelta,
    PredictionView,
    Provenance,
    SessionExecutionReport,
    SetView,
    UnplannedActivity,
    WeekExecutionReport,
    ZoneComparison,
)
from traen.schemas.fuelling import FuellingComparison
from traen.schemas.interval_adherence import PlannedBout
from traen.schemas.plan_vocabulary import is_key_session
from traen.schemas.strap_hr import measured_in_part
from traen.schemas.streams import StreamPayload
from traen.schemas.strength import StrengthExecutionSummary
from traen.timezone import athlete_day, athlete_today, athlete_zone
from traen.transformers.domain_classifier import RATIO_BASIS_NP
from traen.transformers.plan_flattener import flatten_plan
from traen.transformers.rep_finder import CONTRAST, shows
from traen.tss import tss

logger = logging.getLogger(__name__)

# ── Status-ladder thresholds (the module docstring's rules) ─────────────────
# Rule 0: minutes or load within this band of the plan's → COMPLETED (D192).
_DONE_BAND = (0.8, 1.2)
# Rule 1: the required sets done (``StrengthExecutionSummary.judged``: performed or as prescribed; a
# skipped set is not done) under this share of those planned → PARTIAL. A convention (E-S308).
_STRENGTH_DONE_SHARE = 0.85
# Rule 2: the tiers whose minutes were typed, not recorded.
_TYPED_TIERS = frozenset({"volume_only", "manual"})
# Rule 3: the steps a recording often leaves out, and the share of the rest it must cover.
_UNRECORDED_INTENTS = frozenset({"warmup", "cooldown"})
_PARTIAL_DURATION_RATIO = 0.85
# Rule 4: a planned distance is met at this share covered. A rest in place covers no ground, so
# the plan states its whole distance without one for it: a rest step, or a standing, full-stop
# or wall rest, needs none (E-S146).
_DISTANCE_MET_SHARE = 0.9
_REST_ACTIVITY = "rest"
_STATIONARY_STYLES = frozenset({"standing", "full_stop", "wall_rest"})
# Rule 6: longer than this multiple of the plan's estimate → MODIFIED.
_MODIFIED_LONGER_RATIO = 1.25
# Rule 6b: an interval plan with at least this many reps (the comparator's), executed with zero
# detected work bouts, reads as "done as steady state" → MODIFIED. With no interval analysis
# stored, only a full recording the bout detector read as one continuous effort on an output
# anchor shows it, against reps that metric can see (E-S143, E-S163).
_MODIFIED_MIN_PLANNED_WORK = 3
_OUTPUT_UPPER_SOURCES = frozenset({"ftp", "threshold_speed"})
# The anchor a run rep's target must be on for the speed detector to see it (E-S163).
_RUN_DETECTOR_ANCHOR = "threshold_pace"

# ── Component-score model ───────────────────────────────────────────────────
# Duration: 100 inside ±tolerance, linear to 0 at ±zero_at deviation.
_DURATION_SCORE_TOLERANCE = 0.10
_DURATION_SCORE_ZERO_AT = 0.50
# Intensity (interval sessions): per compared work bout, the comparator's credit model
# (on_target full, under/over half); structure: the completed-rep fraction minus the
# comparator's extra-rep penalty. Both read from ``adherence``, on a 0-100 scale.
# Composite weights, renormalised over the components actually available.
# Interval sessions weight target fidelity highest; steady-state sessions
# split evenly between showing up for the duration and staying in zone.
_WEIGHTS_INTERVAL = {"duration": 0.3, "intensity": 0.5, "structure": 0.2}
_WEIGHTS_STEADY = {"duration": 0.5, "intensity": 0.5}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _enum_value(v: Any) -> Any:
    """Return .value for (str-)Enum members, pass plain values through.

    The adherence detail arrives either as a fresh ``adherence_to_dict`` dump (enum
    members) or as the stored JSON dict (plain strings) — normalise both.
    """
    return getattr(v, "value", v)


def _metric_delta(
    metric: str, planned: float | None, actual: float | None, *, actual_basis: str | None = None
) -> MetricDelta:
    delta = None
    delta_pct = None
    if planned is not None and actual is not None:
        delta = round(actual - planned, 1)
        if planned:
            delta_pct = round((actual - planned) / planned * 100.0, 1)
    return MetricDelta(
        metric=metric, planned=planned, actual=actual, delta=delta, delta_pct=delta_pct, actual_basis=actual_basis
    )


def _planned_intensity_label(planned: dict[str, Any] | None) -> str | None:
    """Short intensity label from a PlannedBout dump: '100% of threshold_pace' /
    '+5s/100m of css' / 'z4'."""
    if not planned:
        return None
    pct = planned.get("intensity_percent")
    of = planned.get("intensity_of")
    zone = planned.get("intensity_zone")
    offset = planned.get("intensity_offset")
    if pct is not None and of:
        return f"{pct:g}% of {of}"
    if offset and of:
        return f"{offset} of {of}"
    if zone:
        return str(zone)
    return None


def _swim_planned_load(session: PlannedSession, record: PredictionRecord) -> tuple[float | None, bool]:
    """A planned swim's load for the report, and whether it left work untimed.

    A record issued under the flat rule (its basis names ``swim_flat_rate``) is read as it
    is, like a run's: today's session can be edited after the swim and before the sync, and
    a recomputation would score the swim against a plan rewritten to it.

    Only a record from before the rule (WORKLOG D146) is recomputed: its ``load.tss`` is a
    swim's load on its pace, another scale than the executed side's, and records are never
    rewritten. That recomputation is the flat rule on the session's own minutes. No anchor
    enters the load of stored minutes; the record's own anchors, never today's, only judge
    whether those minutes are a partial sum. The delta is one of duration, never of intensity.
    A recomputation that raises is the caller's to count (``_ESTIMATE_ERRORS``).
    """
    if record.load is not None and SWIM_FLAT_RATE in record.load.basis:
        return (None, True) if record.load.untimed else (record.load.tss, False)
    general_info = getattr(session.prescription, "general_info", None)
    stored = getattr(general_info, "estimated_duration_minutes", None)
    recorded = record.inputs.anchors if record.inputs is not None and stored is not None else {}
    estimate = estimate_session_tss(session, {name: used.value for name, used in recorded.items()}, {})
    return (None, True) if estimate.untimed else (estimate.tss, False)


#: What a planned-load estimate raises on a stored prescription it cannot read (a number it
#: cannot convert, a step it cannot find). The session then counts as unestimated
#: (``planned_load_unestimated``) and its week's planned load is not summed; anything else
#: is a bug, and propagates.
_ESTIMATE_ERRORS = (ValueError, TypeError, KeyError, ArithmeticError)
UNESTIMATED_LOAD = "planned_load_unestimated"


def _unestimated(entry_id: str, exc: Exception) -> None:
    logger.warning("planned load estimate failed for %s: %s", entry_id, type(exc).__name__,
                   exc_info=loggable_traceback(exc))


def _status_for(entry_date: datetime.date, executed: bool, as_of: datetime.date) -> ExecutionStatus:
    """The ladder's first rung (:func:`traen.analytics.week.status_on`)."""
    return ExecutionStatus(status_on(entry_date, executed, as_of))


# ---------------------------------------------------------------------------
# Adherence detail → views
# ---------------------------------------------------------------------------


def _bout_views(adherence: dict[str, Any]) -> list[BoutView]:
    views: list[BoutView] = []
    for i, c in enumerate(adherence.get("bout_comparisons") or [], start=1):
        planned = c.get("planned")
        actual = c.get("actual")
        views.append(
            BoutView(
                order=i,
                set_id=(planned or {}).get("set_id"),
                outcome=_enum_value(c.get("outcome")),
                planned_name=(planned or {}).get("name"),
                planned_duration_s=(planned or {}).get("duration_seconds"),
                planned_distance_m=(planned or {}).get("distance_meters"),
                planned_intensity=_planned_intensity_label(planned),
                actual_duration_s=(actual or {}).get("duration_sec"),
                actual_distance_m=(actual or {}).get("distance_m"),
                actual_avg_power_w=(actual or {}).get("avg_power"),
                actual_avg_speed_ms=(actual or {}).get("avg_speed"),
                actual_avg_hr_bpm=(actual or {}).get("avg_hr"),
                duration_delta_pct=_round_pct(c.get("duration_delta_pct")),
                distance_delta_pct=_round_pct(c.get("distance_delta_pct")),
                target_delta_pct=_round_pct(c.get("target_delta_pct")),
                within_tolerance=bool(c.get("within_tolerance")),
            )
        )
    return views


class HrStream(NamedTuple):
    """A stored HR channel, its bin width and its stored heart-rate findings (seconds from the start), read only when a
    matched bout has an expected HR."""

    hr: list[float | None]
    step_s: int
    faults: list[tuple[float, float]]

    def recorded_s(self, start_s: float, end_s: float) -> float:
        """The seconds of ``start_s`` to ``end_s`` that hold a heart rate: a pause holds none."""
        held = self.hr[int(start_s // self.step_s) : int(end_s // self.step_s)]
        return float(self.step_s * sum(v is not None for v in held))

    def faulty(self, start_s: float, end_s: float) -> bool:
        return any(start < end_s and end > start_s for start, end in self.faults)


def _stream_payload(db: Session, activity: ActivityResult) -> StreamPayload | None:
    read = activity_stream(db, activity)
    return read.payload if read is not None else None


def _hr_stream(db: Session, activity: ActivityResult) -> HrStream | None:
    """The activity's HR as stored, or None (no stream, no HR)."""
    payload = _stream_payload(db, activity)
    if payload is None:
        return None
    hr = payload.channels.get("hr")
    if not hr or all(v is None for v in hr):
        return None
    findings = findings_by_raw(db, [activity.raw_activity_id]).get(activity.raw_activity_id, [])
    return HrStream(hr=list(hr), step_s=payload.step_s, faults=[(f.start_s, f.end_s) for f in findings])


def _temp_c(activity: ActivityResult) -> float | None:
    weather = activity.weather if isinstance(activity.weather, dict) else {}
    value = weather.get("temp_c")
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _hr_vs_expected(
    adherence: dict[str, Any],
    bouts: list[BoutView],
    expected: list[BoutHr],
    activity: ActivityResult,
    stream: Any,
) -> tuple[list[BoutView], str | None]:
    """Each matched steady bout with an expected HR gets ``hr_vs_expected`` (session
    stimulus W2b item 5): the observed mean from minute 3 against the expected range,
    read on the activity's stored HR stream. ``stream`` is called once, and only when a
    matched bout carries an expected HR.

    The expected side is the RECORDED prediction in force at the activity's start
    (``expected``, session stimulus W2c), never a recomputation under today's anchors and
    tables: an entry applies to the planned bout at its flattened order only when that
    bout's prescription is the one it was predicted for (``prediction.record.bout_key``)."""
    by_order = {order: entry for entry in expected for order in entry.orders}
    comparisons = adherence.get("bout_comparisons") or []
    pending: list[tuple[int, Any, dict]] = []
    for i, c in enumerate(comparisons):
        planned, actual = c.get("planned"), c.get("actual")
        if not planned or not actual or planned.get("intent") != "work":
            continue
        try:
            bout = PlannedBout(**planned)
        except ValidationError:
            continue
        entry = by_order.get(bout.order)
        if entry is not None and entry.bout == bout_key(bout):
            pending.append((i, entry.hr, actual))
    if not pending:
        return bouts, None
    stored = stream()
    temp = _temp_c(activity)
    out = list(bouts)
    scores = []
    for i, expected, actual in pending:
        start, end = actual.get("start_sec"), actual.get("end_sec")
        if start is None or end is None:
            score = HrVsExpected(
                verdict="not_comparable", reason="the bout has no timing in the activity",
                expected_low_bpm=expected.low_bpm, expected_high_bpm=expected.drift_high_bpm, zone=expected.zone,
                basis=expected.basis,
            )
        else:
            unlike = why_not_compared(
                stored.recorded_s(start, end), stored.recorded_s(0, end),
                indoor=bool((activity.conditions or {}).get("indoor")),
                wrist=activity.hr_source is HrSource.WRIST_OPTICAL, flagged=athlete_flagged(activity.anomalies),
                faulty=stored.faulty(start, end),
            ) if stored and expected.basis == "own_rides_indoors" else None
            score = score_hr(
                expected, stored.hr if stored else None, stored.step_s if stored else 1, float(start), float(end),
                temp_c=temp, unlike=unlike,
            )
        scores.append(score)
        out[i] = out[i].model_copy(update={"hr_vs_expected": score})
    return out, summarise(scores)


def _round_pct(fraction: float | None) -> float | None:
    """Comparator deltas are fractions (0.08 = +8%); reports carry percents."""
    if fraction is None:
        return None
    return round(fraction * 100.0, 1)


def _set_views(adherence: dict[str, Any], bouts: list[BoutView]) -> list[SetView]:
    outcomes_by_set: dict[int | None, list[str]] = {}
    for b in bouts:
        outcomes_by_set.setdefault(b.set_id, []).append(b.outcome)
    views: list[SetView] = []
    for s in adherence.get("sets") or []:
        sid = s.get("set_id")
        views.append(
            SetView(
                set_id=sid,
                planned_count=s.get("planned_count") or 0,
                actual_count=s.get("actual_count") or 0,
                on_target_count=s.get("on_target_count") or 0,
                under_count=s.get("under_count") or 0,
                over_count=s.get("over_count") or 0,
                missed_count=s.get("missed_count") or 0,
                extra_count=s.get("extra_count") or 0,
                not_reached_count=s.get("not_reached_count") or 0,
                mean_duration_delta_pct=_round_pct(s.get("mean_duration_delta_pct")),
                mean_target_delta_pct=_round_pct(s.get("mean_target_delta_pct")),
                bout_outcomes=outcomes_by_set.get(sid, []),
            )
        )
    return views


def _live_adherence(
    entry_sport: str,
    session_structure: list[dict[str, Any]],
    general_info: dict[str, Any],
    activity: ActivityResult,
    metrics: dict[str, float | None],
    laps: list[dict[str, Any]] | None = None,
    zone_sets: dict | None = None,
    *,
    session_id: str | None = None,
) -> tuple[dict[str, Any] | None, bool]:
    """Recompute adherence against the current plan; fall back to the stored dict.

    The fallback serves the stored dict only when the sync linked the activity to this very
    session (``session_id``): stored against another session, it is that session's comparison,
    never this one's (survey A-3), and the activity then reads none.

    ``general_info`` travels with the structure because the comparator's
    applicability gate reads the session's declared ``workout_type`` /
    ``test_protocol_id`` (a single continuous effort is only comparable as reps
    when the plan declared it a test, and a graded ladder's stop criterion is a
    property of the declared protocol).

    ``laps`` is this activity's lap evidence, preloaded by
    :func:`build_week_execution_report` for exactly the sessions whose plan
    prescribes a graded ladder — the comparator ignores it for every other
    session, so nothing else pays for it.

    Returns (adherence_dict, used_stored_fallback).
    """
    try:
        sport = SportType(entry_sport)
        result = classify(
            sport=sport,
            session_structure=session_structure,
            interval_analysis=activity.interval_analysis,
            athlete_metrics=metrics,
            general_info=general_info,
            laps=laps,
            zone_sets=zone_sets,
        )
        return adherence_to_dict(result), False
    except Exception as exc:
        logger.warning(
            "live adherence recompute failed for activity %s — falling back to stored: %s",
            activity.id, type(exc).__name__,
            exc_info=loggable_traceback(exc),
        )
        if session_id is None or activity.planned_session_id != session_id:
            return None, False
        return activity.interval_adherence, True


# ---------------------------------------------------------------------------
# Status ladder (the module docstring)
# ---------------------------------------------------------------------------


def _flat_plan(sport: str, session_structure: list[dict[str, Any]]) -> list[PlannedBout]:
    """The plan's steps, flattened; none when it has no structure or does not flatten."""
    if not session_structure:
        return []
    try:
        return flatten_plan(SportType(sport), session_structure)
    except Exception:
        return []


def _step_minutes(bout: PlannedBout, sport: str, profile: dict, zone_sets: dict | None) -> float | None:
    """A step's estimated minutes, as the estimator times it: its time, else its distance at the
    estimator's own reading of it (:func:`~traen.analytics.forecast.estimator.bout_if`) against the
    sport's speed anchor; None when it cannot be timed (no anchor, an open step)."""
    intensity, _reason = bout_if(bout, profile, zone_sets or {}, sport)
    hours = bout_duration_hours(bout, intensity, profile, sport)
    return hours * 60.0 if hours is not None else None


def _judged_minutes(
    plan: list[PlannedBout], estimate: float | None, *, sport: str, profile: dict | None = None,
    zone_sets: dict | None = None,
) -> float | None:
    """The planned minutes a recording is judged on (rule 3): the minutes of the plan's steps
    other than its warm-up and cool-down when it times each of them; when one is untimed, the
    estimate less each warm-up and cool-down step's estimated minutes (timed, or from its distance
    by the estimator's own per-step minutes, :func:`_step_minutes`, on ``profile``; a step that
    cannot be timed takes nothing off), and none when that leaves nothing or there is no estimate
    (never the timed steps' sum, which leaves the untimed reps out); the estimate when the plan has
    no other step."""
    judged = [b for b in plan if b.intent not in _UNRECORDED_INTENTS]
    if not judged:
        return estimate
    if all(b.duration_seconds for b in judged):
        return sum(b.duration_seconds or 0.0 for b in judged) / 60.0
    if estimate is None:
        return None
    ends = (_step_minutes(b, sport, profile or {}, zone_sets) for b in plan if b.intent in _UNRECORDED_INTENTS)
    left = estimate - sum(minutes for minutes in ends if minutes is not None)
    return left if left > 0 else None


def _planned_distance_m(plan: list[PlannedBout]) -> float | None:
    """The distance the plan's structured steps state, in whole or in part, or None when they
    state none (rule 6)."""
    return sum(b.distance_meters or 0.0 for b in plan) or None


def _rests_in_place(bout: PlannedBout) -> bool:
    """Whether a step is a rest in place, read off the step itself: a step whose activity is
    ``rest`` (any sport, any intent: a swim writes its rests so, and a rest written with no intent
    flattens as work, while the write gates read ``rest`` as no work, ``plan.validation``), or a
    recovery whose own style is ``standing``, ``full_stop`` or ``wall_rest``."""
    return bout.activity == _REST_ACTIVITY or (
        bout.intent == "recovery" and bout.own_recovery_style in _STATIONARY_STYLES
    )


def _whole_distance_m(plan: list[PlannedBout]) -> float | None:
    """The plan's whole distance (rule 4): the sum of its steps' structured distances when every
    step that covers ground states one, else None. A rest in place (:func:`_rests_in_place`)
    covers none; any other step without a distance is ground the sum would leave out. Never an
    estimated distance (D40)."""
    total = 0.0
    for bout in plan:
        if bout.distance_meters:
            total += bout.distance_meters
        elif not _rests_in_place(bout):
            return None
    return total or None


def _detector_sees(sport: str, bout: PlannedBout, zone_sets: dict | None) -> bool:
    """Whether a rep states a target above low intensity that the stored detector's metric can
    see: on a run a threshold-pace target (zone, percent or offset), since a rep run by feel can be
    little faster than the running around it; on a ride any stated target, intensity or RPE, since power reads effort on
    any gradient. An RPE-only, HR-targeted or untargeted run rep, and an untargeted ride rep, is
    none (:func:`~traen.analytics.adherence.prescribes_low_intensity` reads what is low)."""
    if prescribes_low_intensity(bout, zone_sets):
        return False
    targeted = bout.intensity_of is not None and any(
        mode is not None for mode in (bout.intensity_zone, bout.intensity_percent, bout.intensity_offset)
    )
    if sport == SportType.RUN.value:
        return targeted and bout.intensity_of == _RUN_DETECTOR_ANCHOR
    return targeted or authored_rpe(bout.rpe_min, bout.rpe_max) is not None


#: How far a low-intensity recovery lies under the rep where the plan states no percent of one anchor
#: for both: low is under 75 % of FTP, and a rep above it.
_LOW_CONTRAST = 0.25


def _recovery_shows(
    rep: PlannedBout, between: list[PlannedBout], following: PlannedBout, zone_sets: dict | None
) -> bool:
    """Whether the detector would part ``rep`` from ``following`` when both are done as planned
    (``rep_finder.shows``): a recovery step between them long enough and far enough below the rep.
    15/15 s at 90/70 % done exactly so is one effort to the detector. A recovery held above low
    intensity by a zone or an RPE shows nothing; a rep with a distance only is read as a long one."""
    def contrast(bout: PlannedBout) -> float:
        if bout.intensity_percent and rep.intensity_percent and bout.intensity_of == rep.intensity_of:
            return 1 - bout.intensity_percent / rep.intensity_percent
        stated = bout.intensity_of is not None or authored_rpe(bout.rpe_min, bout.rpe_max) is not None
        return _LOW_CONTRAST if not stated or prescribes_low_intensity(bout, zone_sets) else 0.0

    timed = [bout.duration_seconds for bout in (rep, following) if bout.duration_seconds]
    return any(
        shows(min(timed), bout.duration_seconds, contrast(bout)) if timed and bout.duration_seconds
        else contrast(bout) >= CONTRAST
        for bout in between if bout.intent == "recovery"
    )


def _reps_done_as_one_effort(
    sport: str, data_tier: str | None, session_intent: dict[str, Any] | None, reps: list[PlannedBout],
    zone_sets: dict | None,
) -> bool:
    """Rule 6b with no interval analysis stored: whether a recording that could have shown the
    reps shows one continuous effort instead. A run or ride recorded whole (``data_tier`` full),
    which the bout detector read as ``continuous`` on an output anchor (FTP or threshold speed,
    never an HR anchor, which lags the reps), against a plan (``reps``, the comparator's,
    :func:`~traen.analytics.adherence.comparator_plan`) of :data:`_MODIFIED_MIN_PLANNED_WORK` or
    more reps, each with a stated target above low intensity that the detector's metric can see
    (:func:`_detector_sees`), and between each rep and the next a recovery that would show
    (:func:`_recovery_shows`; E-S143, E-S163)."""
    intent = session_intent or {}
    if sport not in (SportType.RUN.value, SportType.BIKE.value) or data_tier != "full":
        return False
    if intent.get("upper_boundary_source") not in _OUTPUT_UPPER_SOURCES or intent.get("structure") != "continuous":
        return False
    work = [i for i, bout in enumerate(reps) if bout.intent == "work"]
    if len(work) < _MODIFIED_MIN_PLANNED_WORK or not all(_detector_sees(sport, reps[i], zone_sets) for i in work):
        return False
    return all(_recovery_shows(reps[a], reps[a + 1:b], reps[b], zone_sets) for a, b in zip(work, work[1:]))


#: The recording's labels that read the work below tempo (``domain_classifier.SessionIntent.primary``).
_BELOW_TEMPO_PRIMARIES = frozenset({"recovery", "endurance"})


def _reps_as_one_effort(
    sport: str, activity: ActivityResult | None, adherence_reason: str | None, plan: list[PlannedBout],
    declared_test: bool, zone_sets: dict | None,
) -> int:
    """The reps (the comparator's, :func:`~traen.analytics.adherence.comparator_plan`) a matched
    recording shows done as one continuous effort, by rule 6b with no interval analysis stored
    (:func:`_reps_done_as_one_effort`), else 0: read whatever rung decides the status, so a session
    rule 0 reads done within 20 % of its minutes still carries it
    (``SessionExecutionReport.reps_as_one_effort``). Only a recording classified below tempo
    (``session_intent.primary`` recovery or endurance) counts: reps run together at the planned
    intensity (a threshold set with jog recoveries above the detector's line) were done."""
    if activity is None or adherence_reason != "no_interval_analysis":
        return 0
    if (activity.session_intent or {}).get("primary") not in _BELOW_TEMPO_PRIMARIES:
        return 0
    reps = comparator_plan(plan, declared_test=declared_test, zone_sets=zone_sets)
    if not _reps_done_as_one_effort(sport, activity.data_tier, activity.session_intent, reps, zone_sets):
        return 0
    return sum(1 for bout in reps if bout.intent == "work")


def in_done_band(actual: float | None, planned: float | None) -> bool:
    """Rule 0: whether ``actual`` is within :data:`_DONE_BAND` of a positive ``planned``."""
    if not planned or planned <= 0 or actual is None:
        return False
    return _DONE_BAND[0] <= actual / planned <= _DONE_BAND[1]


#: Rule 0's recorded loads: measured or stated ones. A tick's ``planned`` load is the plan's own
#: estimate, a run's or ride's flat per-hour ``duration`` fallback measures nothing, and a NULL or
#: retired ``css`` basis is of unknown scale; a swim's ``duration`` load is its rule on both sides
#: (``traen/swim_load.py``, E-S182).
COMPARABLE_LOAD_BASES = frozenset({LoadBasis.POWER, LoadBasis.HR, LoadBasis.PACE, LoadBasis.RPE, LoadBasis.EXPLICIT})


def _comparable_load(sport: str, activity: ActivityResult) -> float | None:
    """The recording's load for rule 0, or None when it cannot judge against the plan's
    (:data:`COMPARABLE_LOAD_BASES`). The plan counted on the FTP of its day, so a ride since costed on its
    settled power curve (WORKLOG D311) is judged on that FTP too, and one whose day had none is not judged by load."""
    basis = activity.load_basis
    if basis is LoadBasis.POWER_CURVE:
        on_the_day = activity.intensity_ratio if intensity_ratio_basis(activity) == RATIO_BASIS_NP else None
        return None if on_the_day is None else tss(activity.duration_minutes / 60, on_the_day)
    if basis in COMPARABLE_LOAD_BASES or (basis is LoadBasis.DURATION and sport == SportType.SWIM.value):
        return activity.load_score
    return None


def _load_may_decide(entry: PlannedSessionEntry, activity: ActivityResult | None) -> bool:
    """Whether rule 0's load arm can change a matched session's status: a predicted sport whose
    minutes fall outside the band and whose recording carries a comparable load."""
    return (
        activity is not None and entry.sport in PREDICTED_SPORTS
        and not in_done_band(float(activity.duration_minutes) if activity.duration_minutes is not None else None,
                              entry.duration_minutes)
        and _comparable_load(entry.sport, activity) is not None
    )


def _classify_completed(
    *,
    sport: str,
    planned_min: float | None,
    actual_min: float | None,
    plan: list[PlannedBout],
    actual_distance_km: float | None,
    data_tier: str | None,
    sets: list[SetView],
    adherence_reason: str | None,
    strength: StrengthExecutionSummary | None,
    session_intent: dict[str, Any] | None = None,
    declared_test: bool = False,
    zone_sets: dict | None = None,
    profile: dict | None = None,
    planned_load: float | None = None,
    actual_load: float | None = None,
) -> ExecutionStatus:
    """Refine a matched completion into completed, partial or modified: the module docstring's
    status ladder, rule by rule. ``planned_min`` is the plan's estimate, ``plan`` its flattened
    steps, ``sets`` the comparator's live per-set roll-up and ``strength`` the set log's;
    ``session_intent`` is the recording's, and ``declared_test`` and ``zone_sets`` read the plan's
    reps as the comparator counts them; ``profile`` (the session day's anchors) times a warm-up or
    cool-down given by distance (rule 3); ``planned_load`` and ``actual_load`` (rule 0) are the
    prediction's load and the recording's."""
    if sport == SportType.STRENGTH.value:
        if strength is None or not strength.planned_set_count:
            return ExecutionStatus.COMPLETED
        done, planned = strength.judged
        if done / planned < _STRENGTH_DONE_SHARE:
            return ExecutionStatus.PARTIAL
        return ExecutionStatus.COMPLETED
    if in_done_band(actual_min, planned_min) or in_done_band(actual_load, planned_load):
        return ExecutionStatus.COMPLETED

    typed = data_tier in _TYPED_TIERS
    distance_m = _whole_distance_m(plan)
    covered = bool(
        distance_m is not None and actual_distance_km
        and actual_distance_km * 1000.0 >= _DISTANCE_MET_SHARE * distance_m
    )
    judged_min = _judged_minutes(plan, planned_min, sport=sport, profile=profile, zone_sets=zone_sets)
    if not typed and not covered and judged_min and actual_min is not None:
        if actual_min / judged_min < _PARTIAL_DURATION_RATIO:
            return ExecutionStatus.PARTIAL
    if any(s.planned_count > 0 and s.actual_count == 0 for s in sets):
        return ExecutionStatus.MODIFIED
    reps = comparator_plan(plan, declared_test=declared_test, zone_sets=zone_sets)
    planned_work = sum(1 for b in reps if b.intent == "work")
    if adherence_reason == "no_work_bouts_detected" and planned_work >= _MODIFIED_MIN_PLANNED_WORK:
        return ExecutionStatus.MODIFIED
    if adherence_reason == "no_interval_analysis" and _reps_done_as_one_effort(
        sport, data_tier, session_intent, reps, zone_sets
    ):
        return ExecutionStatus.MODIFIED
    if not typed and _planned_distance_m(plan) is None and planned_min and actual_min is not None:
        if actual_min / planned_min > _MODIFIED_LONGER_RATIO:
            return ExecutionStatus.MODIFIED
    return ExecutionStatus.COMPLETED


# ---------------------------------------------------------------------------
# Component scores
# ---------------------------------------------------------------------------


def _duration_score(planned_min: float | None, actual_min: float | None) -> float | None:
    if not planned_min or actual_min is None:
        return None
    dev = abs(actual_min - planned_min) / planned_min
    if dev <= _DURATION_SCORE_TOLERANCE:
        return 100.0
    if dev >= _DURATION_SCORE_ZERO_AT:
        return 0.0
    span = _DURATION_SCORE_ZERO_AT - _DURATION_SCORE_TOLERANCE
    return round(100.0 * (1.0 - (dev - _DURATION_SCORE_TOLERANCE) / span), 1)


def _intensity_score_interval(bouts: list[BoutView]) -> float | None:
    """Target fidelity over the compared (planned+actual) work bouts."""
    compared = [b for b in bouts if b.outcome in ("on_target", "under", "over")]
    if not compared:
        return None
    credits = [100.0 * (BOUT_CREDIT_ON_TARGET if b.outcome == "on_target" else BOUT_CREDIT_DEVIATING)
               for b in compared]
    return round(sum(credits) / len(credits), 1)


def _structure_score(sets: list[SetView]) -> float | None:
    """Pattern fidelity: reps delivered ÷ reps planned, minus extras penalty."""
    planned = sum(s.planned_count for s in sets)
    if planned == 0:
        return None
    missed = sum(s.missed_count for s in sets)
    extra = sum(s.extra_count for s in sets)
    base = 100.0 * (planned - missed) / planned
    penalty = min(EXTRA_REP_PENALTY * extra, EXTRA_REP_PENALTY_CAP)
    return round(max(0.0, base - penalty), 1)


def _compose_scores(
    duration: float | None,
    intensity: float | None,
    structure: float | None,
    base_weights: dict[str, float],
) -> ComponentScores | None:
    """Weighted composite over the available components; weights renormalised
    and recorded so the number is auditable."""
    available = {
        k: v for k, v in (("duration", duration), ("intensity", intensity), ("structure", structure)) if v is not None
    }
    if not available:
        return None
    raw = {k: base_weights.get(k, 0.0) for k in available}
    total = sum(raw.values())
    if total <= 0:  # none of the available components carries base weight
        raw = {k: 1.0 for k in available}
        total = float(len(available))
    weights = {k: round(w / total, 3) for k, w in raw.items()}
    composite = round(sum(available[k] * weights[k] for k in available), 1)
    return ComponentScores(
        duration=duration,
        intensity=intensity,
        structure=structure,
        composite=composite,
        weights=weights,
    )


# ---------------------------------------------------------------------------
# Time-in-zone comparison
# ---------------------------------------------------------------------------
#
# Every minute is keyed by its ZONE SYSTEM as well as its label (bug hunt BH-25). A
# label means nothing alone: "Z2" of run pace is 78-88 % of threshold speed, "Z2" of run
# heart rate 85-90 % of LTHR, "Z2" of bike power 55-75 % of FTP. The planned side is
# labelled in the zone set of the anchor each bout names (audit 2.8), so the executed side
# is read in that same set: a ride's power zones, an activity's heart-rate zones, or a
# run's speed histogram banded on its threshold pace. Where the prescription's system
# cannot be read off the activity (a power target on a ride without power, a pace target
# with no speed record, any swim target), the session is ``zones_not_comparable``: that
# system's rows carry no executed minutes, and when it is the system of the session's main
# work its intensity is not scored, never scored off another system's minutes under a
# shared label. Every reader names a row's system (``ZoneComparison.label``).

#: A zone system: the ``(sport, metric)`` zone set a label belongs to, in the resolver's
#: vocabulary (``intensity_resolver.anchor_zone_key``): ("bike", "power"),
#: ("bike", "heart_rate"), ("run", "heart_rate"), ("run", "pace"), ("swim", "pace").
ZoneSystem = tuple[str, str]
#: A zone's minutes are keyed ``(sport, metric, label)``.
ZoneKey = tuple[str, str, str]


def _zone_for_value(value: float, zones: list[dict[str, Any]]) -> str | None:
    for z in zones:
        lower = z.get("lower")
        upper = z.get("upper")
        if (lower is None or value >= lower) and (upper is None or value < upper):
            return z.get("name")
    return None


def _bout_zone_label(
    bout: Any,
    metrics: dict[str, float | None],
    zone_sets: dict,
) -> str | None:
    """Resolve one planned bout's intensity to a zone label (Z1…Z5).

    A percent-mode bout is labelled in the zone set of the anchor it NAMES
    (audit 2.8): 85 % of ``lthr_run`` is Z2 of the run HR zones, not a speed.
    Those zone bounds are fractions of that same anchor, so the percent is
    looked up directly, and only when the athlete has the anchor at all.
    A swim offset is labelled by its fraction of CSS (the resolved speed over
    CSS), so it too needs the anchor.
    """
    if bout.intensity_zone:
        # A sub-zone target (``Z2-high``) is its zone's time: the executed side is stored per zone, so the
        # label is the base zone's (``Z2``), or the planned and executed rows never meet (D246).
        return base_zone_name(str(bout.intensity_zone)).upper()
    resolved = planned_target(bout, metrics)
    if resolved is None:
        return None
    try:
        zones = zone_sets.get(anchor_zone_key(bout.intensity_of))
    except KeyError:
        return None
    if not zones:
        return None
    if bout.intensity_percent is not None:
        fraction = bout.intensity_percent / 100.0
    else:
        anchor = anchor_value(metrics, bout.intensity_of)
        if not anchor:
            return None
        fraction = resolved[0] / anchor
    label = _zone_for_value(fraction, zones)
    return str(label).upper() if label else None


def _bout_zone_system(bout: Any) -> ZoneSystem | None:
    """The zone system a planned bout's intensity is stated in: the zone set of the anchor it
    names (``anchor_zone_key``), whatever the mode — percent, offset or an explicit zone.
    None when the bout names no anchor the resolver knows."""
    if not bout.intensity_of:
        return None
    try:
        return anchor_zone_key(bout.intensity_of)
    except KeyError:
        return None


def _planned_zone_minutes(
    sport: str,
    session_structure: list[dict[str, Any]],
    metrics: dict[str, float | None],
    zone_sets: dict,
) -> tuple[dict[ZoneKey, float], dict[ZoneKey, float]]:
    """Planned minutes per zone, keyed ``(sport, metric, label)`` in the system each bout
    names — (all bouts, work bouts only).

    Bouts without a resolvable zone or a time duration are skipped (a
    distance-only bout contributes no minutes here).
    """
    bouts = _flat_plan(sport, session_structure)
    work = [b for b in bouts if b.intent == "work"]
    return _zone_minutes_of(bouts, metrics, zone_sets), _zone_minutes_of(work, metrics, zone_sets)


def _zone_minutes_of(
    bouts: list[PlannedBout], metrics: dict[str, float | None], zone_sets: dict
) -> dict[ZoneKey, float]:
    minutes: dict[ZoneKey, float] = {}
    for b in bouts:
        if not b.duration_seconds:
            continue
        system = _bout_zone_system(b)
        label = _bout_zone_label(b, metrics, zone_sets)
        if system is None or label is None:
            continue
        key = (*system, label)
        minutes[key] = round(minutes.get(key, 0.0) + b.duration_seconds / 60.0, 1)
    return minutes


def _pace_zone_minutes(
    histogram: dict[str, Any] | None, threshold_speed: float | None, zones: list[dict[str, Any]] | None
) -> dict[str, float] | None:
    """A run's executed minutes per run-pace zone: the speed histogram the transform stores
    (``intensity_histogram``: seconds per 0.1 m/s bin over the active records) banded on the
    pace zones' fractions of threshold speed, each bin at its midpoint as
    ``distribution.reband_histogram`` reads it. None without a speed histogram, a threshold
    speed or a pace zone set."""
    if not isinstance(histogram, dict) or histogram.get("metric") != "speed" or not threshold_speed or not zones:
        return None
    bins = histogram.get("bins")
    if not isinstance(bins, dict):
        return None
    width = float(histogram.get("bin_width") or 0.1)
    minutes: dict[str, float] = {}
    for key, seconds in bins.items():
        try:
            # "<1.0" is below the histogram's floor (standing, walking); ">6.5" above its ceiling.
            speed = 0.0 if str(key).startswith("<") else float(str(key).lstrip(">")) + width / 2.0
            bin_seconds = float(seconds)
        except (TypeError, ValueError):
            continue  # a bin this reader cannot place costs that bin, never the report
        label = _zone_for_value(speed / threshold_speed, zones)
        if label is not None:
            name = str(label).upper()
            minutes[name] = minutes.get(name, 0.0) + bin_seconds / 60.0
    return {name: round(value, 1) for name, value in minutes.items()} or None


def _executed_zone_minutes(
    activity: ActivityResult, system: ZoneSystem, metrics: dict[str, float | None], zone_sets: dict
) -> dict[str, float] | None:
    """The activity's executed minutes per zone label in ``system``, or None when it cannot be
    read in that system: a ride's stored power distribution, an activity's stored heart-rate
    distribution (the transform's own, on the sport's HR zones; none for a run its strap measured
    in part, whose minutes would read as a run cut short), or a run's pace zones off its
    speed histogram (``metrics``' threshold speed, ``zone_sets``' pace zones). Nothing reads a
    swim's speed, and no system of another sport applies."""
    sport, metric = system
    if activity.sport_type.value != sport:
        return None
    if metric == "power":
        stored = activity.power_zone_distribution
    elif metric == "heart_rate":
        stored = None if measured_in_part(activity.strap_hr, activity.avg_hr) else activity.zone_distribution
    elif system == ("run", "pace"):
        return _pace_zone_minutes(activity.intensity_histogram, metrics.get("threshold_speed"), zone_sets.get(system))
    else:
        return None
    if not stored:
        return None
    return {str(k).upper(): float(v) for k, v in stored.items()}


def _default_zone_system(activity: ActivityResult) -> ZoneSystem | None:
    """The system an activity's minutes are shown in when no prescription names a readable
    one: a ride's power zones when it recorded power, else its heart-rate zones."""
    if activity.sport_type == SportType.BIKE and activity.power_zone_distribution:
        return ("bike", "power")
    if activity.zone_distribution:
        return (activity.sport_type.value, "heart_rate")
    return None


def _actual_zone_minutes(
    activity: ActivityResult, planned: dict[ZoneKey, float], metrics: dict[str, float | None], zone_sets: dict
) -> tuple[dict[ZoneKey, float], bool]:
    """``(executed minutes per zone, whether a prescribed system could not be read)``.

    The executed side is read in every system the prescription names (``planned``'s keys).
    When none of them can be read, or the prescription names none, the activity's own
    distribution (:func:`_default_zone_system`) is shown under its own key: shown, never
    compared, since a planned row and an executed row meet only under the same key."""
    actual: dict[ZoneKey, float] = {}
    unreadable = False
    for system in dict.fromkeys(key[:2] for key in planned):
        executed = _executed_zone_minutes(activity, system, metrics, zone_sets)
        if executed is None:
            unreadable = True
            continue
        actual.update({(*system, label): minutes for label, minutes in executed.items()})
    if not actual and (system := _default_zone_system(activity)) is not None:
        executed = _executed_zone_minutes(activity, system, metrics, zone_sets) or {}
        actual.update({(*system, label): minutes for label, minutes in executed.items()})
    return actual, unreadable


def _steady_zone_minutes(
    steps: list[PlannedBout], activity: ActivityResult, metrics: dict[str, float | None], zone_sets: dict
) -> ZoneMinutes | None:
    """The recording's minutes in, above and below the zone most of ``steps``' time was planned in, read as
    :func:`_steady_intensity_score` reads a steady session's; None when no step names a zone with a time, or the
    recording cannot be read in its system."""
    planned = _zone_minutes_of(steps, metrics, zone_sets)
    if not planned:
        return None
    sport, metric, zone = max(planned, key=lambda key: planned[key])
    executed = _executed_zone_minutes(activity, (sport, metric), metrics, zone_sets)
    if executed is None:
        return None
    order = _zone_order((sport, metric))
    inside = [name for name in executed if name.startswith(zone)]
    covered = [i for i, name in enumerate(order) if name.startswith(zone)]
    rank = {name: i for i, name in enumerate(order)}
    known = bool(covered) and all(name in rank for name in executed)
    return ZoneMinutes(
        metric=metric, zone=zone, planned=planned[sport, metric, zone],
        inside=sum(executed[name] for name in inside),
        above=sum(m for name, m in executed.items() if rank[name] > max(covered)) if known else None,
        below=sum(m for name, m in executed.items() if rank[name] < min(covered)) if known else None,
    )


def _zone_comparisons(planned: dict[ZoneKey, float], actual: dict[ZoneKey, float]) -> list[ZoneComparison]:
    rows: list[ZoneComparison] = []
    for key in sorted(set(planned) | set(actual)):
        sport, metric, zone = key
        rows.append(ZoneComparison(
            sport=sport, metric=metric, zone=zone, planned_min=planned.get(key), actual_min=actual.get(key)
        ))
    return rows


class ZoneDiscipline(NamedTuple):
    """A steady session's zone discipline (:func:`_zone_discipline_score`): the score 0-100 and the executed
    minutes above and below the target zone, None where the zone system's order is not known."""

    score: float
    above_min: float | None = None
    below_min: float | None = None


def _zone_order(system: ZoneSystem | None) -> list[str]:
    """The zone names of ``system``, low to high and upper-cased as the executed side labels them
    (``intensity_domains.DOMAIN_TABLE``); empty for a system the table does not hold."""
    return [name.upper() for name in DOMAIN_TABLE.get(system, {})] if system is not None else []


def _is_low_domain(system: ZoneSystem | None, zone: str) -> bool:
    """Whether ``zone`` (upper-cased) is in the low domain of ``system``'s one table."""
    table = DOMAIN_TABLE.get(system, {}) if system is not None else {}
    return any(name.upper() == zone and klass.domain == "low" for name, klass in table.items())


def _zone_discipline_score(
    planned_work: dict[str, float], actual: dict[str, float], system: ZoneSystem | None = None,
) -> ZoneDiscipline | None:
    """Steady-state intensity against the dominant prescribed work zone (D246).

    - **A target in the low domain** (``Z1``, ``Z2``, swim ``Endurance``; ``intensity_domains``'s one table):
      the share of executed time at or below the target zone's top. Time below an easy target is not a miss:
      it has no measured recovery cost (E-S240, Seiler 2007), and coasting is Z1 (E-S206).
    - **A mid or high target** stays two-sided: the share in the target zone (prefix match, so planned Z5
      covers Z5a/Z5b/Z5c).

    Either way the executed minutes above and below the target zone are carried beside the score, where
    ``system``'s zone order is known. All executed time counts, warm-up and cool-down included."""
    if not planned_work or not actual:
        return None
    dominant = max(planned_work.items(), key=lambda kv: kv[1])[0]
    total = sum(actual.values())
    if total <= 0:
        return None
    order = _zone_order(system)
    covered = [i for i, name in enumerate(order) if name.startswith(dominant)]
    if not covered:
        in_zone = sum(v for k, v in actual.items() if k.startswith(dominant))
        return ZoneDiscipline(score=round(100.0 * in_zone / total, 1))
    low, top = min(covered), max(covered)
    rank = {name: i for i, name in enumerate(order)}
    above = sum(v for k, v in actual.items() if k in rank and rank[k] > top)
    below = sum(v for k, v in actual.items() if k in rank and rank[k] < low)
    if _is_low_domain(system, dominant):
        counted = sum(v for k, v in actual.items() if k in rank and rank[k] <= top)
    else:
        counted = sum(v for k, v in actual.items() if k.startswith(dominant))
    return ZoneDiscipline(score=round(100.0 * counted / total, 1), above_min=round(above, 1), below_min=round(below, 1))


def _steady_intensity_score(planned_work: dict[ZoneKey, float], actual: dict[ZoneKey, float]) -> ZoneDiscipline | None:
    """Zone discipline (:func:`_zone_discipline_score`) in the zone system of the dominant
    prescribed work zone, on that system's executed minutes alone. None when the activity
    cannot be read in that system: a 45-min run at exactly its prescribed pace scored 0 here
    when its heart-rate minutes stood in for pace under the same label (bug hunt BH-25)."""
    if not planned_work:
        return None
    sport, metric, _zone = max(planned_work.items(), key=lambda kv: kv[1])[0]
    planned_in = {zone: m for (s, mt, zone), m in planned_work.items() if (s, mt) == (sport, metric)}
    actual_in = {zone: m for (s, mt, zone), m in actual.items() if (s, mt) == (sport, metric)}
    return _zone_discipline_score(planned_in, actual_in, (sport, metric))


# ---------------------------------------------------------------------------
# Per-session report
# ---------------------------------------------------------------------------


#: When the athlete last commented on each of these planned sessions (``interactions.store.latest_comments``).
#: A caller hands it in to ask for the key-part facts, and only a caller no stored page imports: a comment is on
#: ``pages.cache.UNREAD_TABLES``, so a page that read one would stay stale.
CommentRead = Callable[[Session, Collection[str]], Mapping[str, str]]


class KeyPartReads(NamedTuple):
    """What a session's key part needs beyond its report: handed in where the facts are asked for."""

    #: The activity's stored stream, read only when a long steady part asks for it.
    stream: Callable[[], StreamPayload | None]
    #: Whether the athlete commented on the planned session once it had begun (:func:`_commented_since`).
    commented: bool
    #: The anchors the reps are compared on that were admitted stale or provisional, by resolver field.
    anchor_status: dict[str, str]


def _commented_since(activity: ActivityResult, commented_at: str | None, zone) -> bool:
    """Whether the athlete's last comment on a session is about how it went: written after its recording began. A
    session with no recording has no clock of its own (a tick stands at noon), so there it is any time from the
    start of its day: "3 of 4, then the calf" is often written before the tick. A question asked days before is
    no word on how it went."""
    if commented_at is None:
        return False
    started = activity.started_at if activity.started_at.tzinfo else activity.started_at.replace(
        tzinfo=datetime.timezone.utc)
    said = datetime.datetime.fromisoformat(commented_at)
    if activity.data_tier in ("manual", "volume_only"):
        return athlete_day(said, zone) >= athlete_day(started, zone)
    return said >= started


def _session_report(
    entry: PlannedSessionEntry,
    planned_session: PlannedSession | None,
    activity: ActivityResult | None,
    *,
    as_of: datetime.date,
    metrics: dict[str, float | None],
    profile: dict[str, float],
    zone_sets: dict,
    session_report=None,
    laps: list[dict[str, Any]] | None = None,
    hr_stream: Any = None,
    adherence_metrics: dict[str, float | None] | None = None,
    in_force: RecordInForce | None = None,
    anchors_then: Any = None,
    summary_only: bool = False,
    key_part: KeyPartReads | None = None,
) -> SessionExecutionReport:
    # ``adherence_metrics`` is the set the comparator scores the match on: the stale-inclusive
    # set the sync stored its adherence on (`_session_execution_reports`), where ``metrics``
    # (the targeting set) judges everything else; None scores it on ``metrics``.
    if activity is None:
        provenance = Provenance.NONE
    elif activity.data_tier == "manual":
        # A self-reported ActivityResult row (dashboard completed-click or
        # log_activity) — the manual transformer stamps data_tier="manual".
        provenance = Provenance.MANUAL_LOGGED
    else:
        provenance = Provenance.GARMIN_MATCHED

    flags: list[str] = []
    if provenance is Provenance.MANUAL_LOGGED:
        flags.append("no_device_data")
    if entry.match_inferred:
        # Linked on read (same day + sport) — the sync transform never saw this
        # plan version, so the link is a best-effort inference, not authored.
        flags.append("match_inferred_same_day")

    # ── Planned-side context ────────────────────────────────────────────────
    key = False
    planned_load: float | None = None
    planned_class: str | None = None
    prediction: PredictionView | None = None
    record = None
    session_structure: list[dict[str, Any]] = []
    general_info: dict[str, Any] = {}
    if planned_session is not None:
        dump = planned_session.prescription.model_dump()
        general_info = dump.get("general_info") or {}
        key = is_key_session(planned_session.sport, general_info)
        session_structure = dump.get("session_structure") or []
        if planned_session.sport in PREDICTED_SPORTS:
            # Scored against what was recorded (session stimulus W2c): the planned class
            # and load are the prediction in force at the activity's start, or "not
            # predicted", never a recomputation under today's anchors and tables. The one
            # exception is a swim's load on a record from before D146 (`_swim_planned_load`).
            # Read on the summary too, where rule 0 may need it (`_load_may_decide`).
            in_force = in_force or RecordInForce(reason="no plan revision on record")
            record = in_force.record if in_force.predicted else None
            note = in_force.reason
            load_untimed = False
            if record is not None:
                # A forecast that left work untimed is a partial sum, never compared.
                if planned_session.sport == SportType.SWIM.value:
                    try:
                        planned_load, load_untimed = _swim_planned_load(planned_session, record)
                    except _ESTIMATE_ERRORS as exc:
                        _unestimated(entry.id, exc)
                        flags.append(UNESTIMATED_LOAD)
                else:
                    load_untimed = record.load is not None and record.load.untimed
                    planned_load = record.load.tss if record.load is not None and not load_untimed else None
                planned_class = record.analysis.computed_class if record.analysis is not None else None
                changed = anchors_changed(record, planned_session.sport, anchors_then()) if (
                    activity is not None and anchors_then is not None
                ) else None
                notes = ([f"anchors changed since: {changed}"] if changed else []) + (
                    [UNTIMED_LOAD] if load_untimed else []
                )
                note = "; ".join(notes) or None
            prediction = PredictionView(
                status="predicted" if record is not None else "not_predicted", ref=in_force.ref, note=note,
                load_untimed=load_untimed,
            )
        elif not summary_only:
            try:
                planned_load = estimate_session_tss(planned_session, profile, zone_sets).tss
            except _ESTIMATE_ERRORS as exc:
                _unestimated(entry.id, exc)
                flags.append(UNESTIMATED_LOAD)

    # The effort and the feel through the ONE resolution (`resolve_effort`), never off
    # the columns: `activity.rpe or activity.workout_rpe` read a Garmin workout_rpe=50
    # (CR10 x 10, i.e. RPE 5) as a session RPE of 50 and could not see a post-session
    # record at all, and the 0-100 `feel` column read unconverted reported 75 where the
    # athlete said 4 on the 1-5 scale this summary speaks. The record comes first for
    # the notes too.
    effort = resolve_effort(activity, session_report) if activity is not None else None
    strength_notes = (
        session_report.notes
        if session_report is not None and session_report.notes
        else (activity.athlete_notes if activity is not None else None)
    )
    strength = (
        build_strength_execution(
            planned_session,
            activity.strength_sets,
            duration_minutes=activity.duration_minutes,
            session_rpe=int(round(effort.rpe)) if effort is not None and effort.rpe is not None else None,
            feel=effort.feel if effort is not None else None,
            notes=strength_notes,
        )
        if planned_session is not None and activity is not None
        else None
    )
    if strength is not None:
        flags = [flag for flag in flags if flag != "no_device_data"]
        flags.append("athlete_reported_strength_sets")

    # ── Adherence (recomputed live; stored dict as fallback) ────────────────
    # Recomputed for every match, a plan without structure too: the stored column was
    # classified against whichever session the sync linked, which an inferred match is not.
    adherence: dict[str, Any] | None = None
    if activity is not None:
        adherence, used_fallback = _live_adherence(
            entry.sport, session_structure, general_info, activity,
            metrics if adherence_metrics is None else adherence_metrics, laps, zone_sets,
            session_id=entry.id,
        )
        if used_fallback:
            flags.append("stored_adherence_fallback")

    applicable = bool(adherence and adherence.get("applicable"))
    bouts = _bout_views(adherence) if applicable else []
    sets = _set_views(adherence, bouts) if applicable else []
    hr_summary: str | None = None
    # ``hr_stream`` is None when the caller asked for no analyst reads (the dashboard):
    # then nothing is scored and no stream is read (the phase-4 review, P4-01).
    expected_hr = record.expected_hr_on(entry.date) if record is not None else []
    if applicable and activity is not None and expected_hr and hr_stream is not None:
        bouts, hr_summary = _hr_vs_expected(adherence or {}, bouts, expected_hr, activity, hr_stream)
    if applicable and _enum_value((adherence or {}).get("target_metric")) == "heart_rate":
        # Targets compared via HR because the prescription anchored its bouts
        # on LTHR (audit 2.8) — agents should know the comparison basis is the
        # weaker one (HR lags and saturates).
        flags.append("hr_anchored_targets")

    # ── Status ladder (the module docstring) ────────────────────────────────
    actual_min = float(activity.duration_minutes) if activity is not None else None
    flat = _flat_plan(entry.sport, session_structure)
    status = _status_for(entry.date, entry.executed, as_of)
    one_effort = _reps_as_one_effort(
        entry.sport, activity, (adherence or {}).get("reason"), flat, declares_test(general_info), zone_sets
    )
    if status is ExecutionStatus.COMPLETED and activity is not None:
        status = _classify_completed(
            sport=entry.sport,
            planned_min=entry.duration_minutes,
            actual_min=actual_min,
            plan=flat,
            actual_distance_km=activity.distance_km,
            data_tier=activity.data_tier,
            sets=sets,
            adherence_reason=(adherence or {}).get("reason"),
            strength=strength,
            session_intent=activity.session_intent,
            declared_test=declares_test(general_info),
            zone_sets=zone_sets,
            profile=profile,
            planned_load=planned_load if planned_session is not None and planned_session.sport in PREDICTED_SPORTS
            else None,
            actual_load=_comparable_load(entry.sport, activity),
        )

    facts = None
    if key_part is not None and planned_session is not None and activity is not None:
        compared_on = metrics if adherence_metrics is None else adherence_metrics
        facts = key_part_facts(KeyPartInputs(
            sport=entry.sport, plan=flat, declared_test=declares_test(general_info),
            planned_minutes=entry.duration_minutes, activity=activity, adherence=adherence,
            reps_as_one_effort=one_effort, strength=strength, effort=effort or resolve_effort(activity, session_report),
            report=session_report, commented=key_part.commented,
            profile={k: v for k, v in compared_on.items() if v is not None},
            anchor_status=key_part.anchor_status, zone_sets=zone_sets,
            size=lambda step: (_step_minutes(step, entry.sport, profile, zone_sets),
                               bout_if(step, profile, zone_sets, entry.sport)[0]),
            zone_minutes=lambda steps: _steady_zone_minutes(steps, activity, metrics, zone_sets),
            stream=key_part.stream,
        ))

    if summary_only:
        # The opening screen needs the canonical status ladder (including live
        # adherence and the strength set log), provenance and duration, and the week review and
        # the execution flags the live adherence itself; none of them zone comparisons,
        # scores, predicted load or execution detail. Never publish this internal
        # projection as a SessionView: the dashboard has a distinct summary schema.
        return SessionExecutionReport(
            session_id=entry.id, date=entry.date, weekday=entry.weekday,
            sport=entry.sport, title=entry.title, purpose=entry.purpose, key=key,
            status=status, provenance=provenance, matched_activity_id=entry.matched_activity_id,
            deltas=[_metric_delta("duration_min", entry.duration_minutes, actual_min)], flags=flags,
            adherence_score=(adherence or {}).get("adherence_score") if applicable else None,
            adherence_verdict=_enum_value((adherence or {}).get("verdict")) if applicable else None,
            adherence_applicable=applicable, comparison=adherence, reps_as_one_effort=one_effort, strength=strength,
            key_part=facts,
        )

    # Time-in-zone is a detail read; completion classification above does not use it.
    planned_zones, planned_work_zones = (
        _planned_zone_minutes(entry.sport, session_structure, metrics, zone_sets) if session_structure else ({}, {})
    )
    actual_zones: dict[ZoneKey, float] = {}
    if activity is not None:
        actual_zones, unreadable = _actual_zone_minutes(activity, planned_zones, metrics, zone_sets)
        if unreadable:
            flags.append("zones_not_comparable")
    zones = _zone_comparisons(planned_zones, actual_zones)

    # ── Component scores (device-backed executions only) ────────────────────
    scores: ComponentScores | None = None
    if activity is not None:
        duration_score = _duration_score(entry.duration_minutes, actual_min)
        discipline: ZoneDiscipline | None = None
        if applicable:
            intensity_score = _intensity_score_interval(bouts)
            structure_score = _structure_score(sets)
            weights = _WEIGHTS_INTERVAL
        else:
            discipline = _steady_intensity_score(planned_work_zones, actual_zones)
            intensity_score = discipline.score if discipline is not None else None
            structure_score = None
            weights = _WEIGHTS_STEADY
        scores = _compose_scores(duration_score, intensity_score, structure_score, weights)
        if scores is not None and discipline is not None:
            scores = scores.model_copy(update={"above_target_min": discipline.above_min,
                                               "below_target_min": discipline.below_min})

    # ── Fuelling: prescribed beside recorded, nothing resolved (gap 12) ─────
    # Both halves are already in this scope — the planned session's structured
    # dose and the matched activity's post-session record — so the comparison
    # is built here, on read, with no second matcher. Adjacency IS the
    # comparison: no delta, no verdict, and fuelling reaches neither the
    # component scores nor the status ladder (a recorded rate against a
    # prescribed RANGE has no well-defined delta without minting a reference
    # point, which would be a target this system refuses to own).
    # Function-level import, matching how this module already reaches
    # `interactions.session_report` (reports_by_raw_id in the week builder).
    from traen.interactions.session_report import build_fuelling

    fuelling_cmp: FuellingComparison | None = None
    prescribed_fuelling = (
        getattr(planned_session.prescription, "fuelling", None)
        if planned_session is not None
        else None
    )
    recorded_fuelling = (
        build_fuelling(session_report, activity.duration_minutes)
        if session_report is not None and activity is not None
        else None
    )
    if prescribed_fuelling is not None or recorded_fuelling is not None:
        fuelling_cmp = FuellingComparison(
            prescribed=prescribed_fuelling, recorded=recorded_fuelling
        )

    # ── Multi-metric deltas ─────────────────────────────────────────────────
    deltas = [
        _metric_delta("duration_min", entry.duration_minutes, actual_min),
        _metric_delta(
            "distance_km",
            # The plan's whole distance, as rule 4 reads it: only when its steps state all of it.
            round(planned_m / 1000.0, 3) if (planned_m := _whole_distance_m(flat)) is not None else None,
            round(activity.distance_km, 2) if activity is not None and activity.distance_km is not None else None,
        ),
        _metric_delta(
            "load",
            round(planned_load, 1) if planned_load is not None else None,
            round(activity.load_score, 1) if activity is not None and activity.load_score is not None else None,
            actual_basis=(
                activity.load_basis.value
                if activity is not None and activity.load_score is not None and activity.load_basis is not None
                else None
            ),
        ),
    ]

    return SessionExecutionReport(
        session_id=entry.id,
        date=entry.date,
        weekday=entry.weekday,
        sport=entry.sport,
        title=entry.title,
        purpose=entry.purpose,
        key=key,
        status=status,
        provenance=provenance,
        matched_activity_id=entry.matched_activity_id,
        deltas=deltas,
        scores=scores,
        zones=zones,
        adherence_score=(adherence or {}).get("adherence_score") if applicable else None,
        adherence_verdict=_enum_value((adherence or {}).get("verdict")) if applicable else None,
        adherence_applicable=applicable,
        adherence_reason=(adherence or {}).get("reason") if adherence else None,
        target_metric=(adherence or {}).get("target_metric") if applicable else None,
        used_thresholds=bool((adherence or {}).get("used_thresholds")) if adherence else False,
        sets=sets,
        bouts=bouts,
        strength=strength,
        key_part=facts,
        fuelling=fuelling_cmp,
        # Carried whether or not the comparator applied: a NOT-applicable result
        # states the basis it was refused on (a continuous prescription has no
        # reps to count), and that sentence is the whole point of refusing.
        notes=list((adherence or {}).get("summary_notes") or []),
        flags=flags,
        hr_vs_expected=hr_summary,
        planned_class=planned_class,
        executed_class=(
            (activity.session_intent or {}).get("primary") if activity is not None
            and isinstance(activity.session_intent, dict) else None
        ),
        prediction=prediction,
        comparison=adherence,
        reps_as_one_effort=one_effort,
    )


# ---------------------------------------------------------------------------
# Week report
# ---------------------------------------------------------------------------


def _graded_stage_laps(
    db: Session,
    entries: list[PlannedSessionEntry],
    act_by_id: dict[str, ActivityResult],
    session_by_id: dict[str, PlannedSession],
) -> dict[str, list[dict[str, Any]]]:
    """Lap evidence for the week's GRADED-TEST sessions, in one query.

    The comparator needs an activity's own laps only where the plan prescribes
    an ascending ladder of stages — for every other session the detected work
    bouts are the right evidence, and reading laps would buy nothing. So the
    plan-side predicate runs first (pure compute, no I/O) and the lap read is
    made for the matched activities it names, together, rather than lazily per
    session: a graded test is rare, a week report is hot, and
    ``ActivityResult.splits`` is a lazy relationship that would otherwise be an
    N+1 — and raise outright on a memo-detached row.

    A failure here yields no evidence, never a wrong verdict: the comparator
    answers ``graded_stages_unmeasured`` when a graded ladder arrives without
    laps.
    """
    wanted: list[Any] = []
    for entry in entries:
        activity = act_by_id.get(entry.matched_activity_id) if entry.matched_activity_id else None
        planned_session = session_by_id.get(entry.id)
        if activity is None or planned_session is None:
            continue
        try:
            dump = planned_session.prescription.model_dump()
            general_info = dump.get("general_info") or {}
            planned_work = [
                b
                for b in flatten_plan(SportType(entry.sport), dump.get("session_structure") or [])
                if b.intent == "work"
            ]
            if prescribes_graded_stages(planned_work, declared_test=declares_test(general_info)):
                wanted.append(activity.id)
        except Exception as exc:
            logger.warning("graded-stage check failed for %s: %s", entry.id, type(exc).__name__,
                           exc_info=loggable_traceback(exc))

    if not wanted:
        return {}

    try:
        # In a savepoint: a database error here must not abort the caller's transaction.
        with db.begin_nested():
            rows = list(
                db.execute(
                    select(ActivitySplit)
                    .where(ActivitySplit.activity_result_id.in_(wanted))
                    .order_by(ActivitySplit.activity_result_id, ActivitySplit.split_order)
                ).scalars()
            )
    except Exception as exc:
        logger.warning(
            "lap evidence read failed for %d graded session(s): %s", len(wanted), type(exc).__name__,
            exc_info=loggable_traceback(exc),
        )
        return {}

    by_activity: dict[str, list[Any]] = {}
    for row in rows:
        by_activity.setdefault(str(row.activity_result_id), []).append(row)
    return {key: stage_evidence(laps) for key, laps in by_activity.items()}


def _own_day(activity: ActivityResult, as_of: datetime.date, zone) -> datetime.date:
    """The day a matched session's own-day anchors are read on: the activity's day on the
    athlete's calendar, never after the report's own, since every clock the report reads is
    read as of ``as_of``."""
    return min(athlete_day(activity.started_at, zone), as_of)


def own_day_horizons(
    db: Session, iso_week: str, *, as_of: datetime.date, session_ids: set[str] | None = None,
) -> list[ScoringHorizon]:
    """The threshold horizons a week's own-day reports read: one ``scoring_horizon`` per
    matched session's own day (of ``session_ids`` alone when given), as
    :func:`_session_execution_reports` reads them, so a page can prime them before it builds
    the week (``threshold_state.candidates.prime_threshold_reads``). The week's summary and
    activities are the request-memoised reads the report itself makes next."""
    summary = get_week_execution_summary(db, iso_week=iso_week)
    if not summary.planned:
        return []
    activities = {str(a.id): a for a in activities_on_days(db, summary.start_date, summary.end_date)}
    zone = athlete_zone()
    days = {
        _own_day(activities[entry.matched_activity_id], as_of, zone)
        for entry in summary.planned.sessions
        if entry.matched_activity_id in activities and (session_ids is None or entry.id in session_ids)
    }
    return [scoring_horizon(day) for day in sorted(days)]


def _session_execution_reports(
    db: Session, entries: list[PlannedSessionEntry],
    session_by_id: dict[str, PlannedSession], act_by_id: dict[str, ActivityResult], *,
    as_of: datetime.date, metrics: dict[str, float | None], zone_sets: dict,
    analyst_reads: bool, own_day_anchors: bool,
    revisions: dict[str, list[RevisionStamp]] | None, summary_only: bool = False,
    comments: CommentRead | None = None,
) -> list[SessionExecutionReport]:
    """Enrich selected entries AFTER the canonical whole-week matching has run.

    Both the full week and a single detail use this assembler. Selection changes only
    which reports are enriched: siblings still participate in matching and claims.
    ``comments`` adds each done session's key-part facts (``analytics.key_part``): one read of the
    athlete's comments, and a stored stream for each long steady session. Only a read of one session or
    one week asks for them; the dashboard's stored pages never do (:data:`CommentRead`).
    """
    # Post-session records for every matched activity, joined on raw_activity_id.
    from traen.interactions.session_report import reports_by_raw_id

    matched = [
        act_by_id[e.matched_activity_id]
        for e in entries
        if e.matched_activity_id and e.matched_activity_id in act_by_id
    ]
    from traen.analytics.activity_history import hydrate_activity_columns

    hydrate_activity_columns(db, matched, ActivityResult.interval_analysis)
    session_reports = reports_by_raw_id(db, [a.raw_activity_id for a in matched])
    laps_by_activity = _graded_stage_laps(db, entries, act_by_id, session_by_id)

    # The prediction records (session stimulus W2c): every revision of the week's sessions
    # in one read.
    if revisions is None and not summary_only:
        revisions = session_revisions(db, [
            entry.id for entry in entries if entry.id in session_by_id
        ])
    revisions = revisions or {}
    if summary_only:
        # Rule 0's load arm (D192) reads the prediction in force, and only where its minutes arm
        # did not already decide: on a summary (Today, Stats) that is rarely any session, so the
        # common read stays free of the revisions query.
        lacking = [
            entry.id for entry in entries
            if entry.id in session_by_id and entry.id not in revisions
            and _load_may_decide(entry, act_by_id.get(entry.matched_activity_id or ""))
        ]
        if lacking:
            revisions = {**revisions, **session_revisions(db, lacking)}
    zone = athlete_zone()
    profile = {k: v for k, v in metrics.items() if v is not None}
    # Each matched session is judged on the anchors and zone sets in force on its OWN day
    # (bug hunt BH-24), at that day's `scoring_horizon` as the sync scored it: its adherence,
    # zones and scores, as `session_structure` and the stored adherence judge it. On the
    # caller's (today's) anchors every session before a retest read as under- or
    # over-delivered, and the two tools gave opposite verdicts on the same rep. Read once per
    # distinct day. A missed or future session has no day of its own and reads
    # `metrics`/`zone_sets`. The prediction's "anchors changed since" note reads the same
    # day's anchors, at the horizon the prediction was read at for that day
    # (`AnchorSnapshot.for_day`): a session written after a test on its own day was forecast
    # on the anchors before the test, as it is scored, so the note names only a real change.
    # Its adherence is scored on that day's stale-inclusive set, the one the sync stored it on
    # (`sync.service._get_athlete_metrics`: `build_threshold_dict(include_stale=True)`), so a
    # stale FTP the sync scored against reads the same score on every reader, and the stored
    # copy and the live one never disagree on their anchors (round 2 item 18). The stale pass
    # only fills what the targeting pass left empty, and the targeting pass is memoized, so it
    # costs one more pipeline pass per distinct day (no statement: its sources are the day's
    # primed reads), and only for a session whose comparator reads anchors (`_anchor_reads`);
    # every other session's comparison is the same on either set.
    metrics_by_day: dict[datetime.date, dict[str, float | None]] = {}
    adherence_metrics_by_day: dict[datetime.date, dict[str, float | None]] = {}
    zone_sets_by_day: dict[datetime.date, dict] = {}

    def _metrics_on(day: datetime.date) -> dict[str, float | None]:
        if day not in metrics_by_day:
            metrics_by_day[day] = build_threshold_dict(db, as_of=scoring_horizon(day))
        return metrics_by_day[day]

    def _adherence_metrics_on(day: datetime.date) -> dict[str, float | None]:
        if day not in adherence_metrics_by_day:
            adherence_metrics_by_day[day] = build_threshold_dict(db, as_of=scoring_horizon(day), include_stale=True)
        return adherence_metrics_by_day[day]

    def _zone_sets_on(day: datetime.date) -> dict:
        if day not in zone_sets_by_day:
            zone_sets_by_day[day] = to_resolver_dict(get_current_training_zones(db, as_of=scoring_horizon(day)))
        return zone_sets_by_day[day]

    commented = comments(db, [entry.id for entry in entries]) if comments is not None and matched else {}

    def _anchor_status_on(day: datetime.date) -> dict[str, str]:
        anchors = transform_anchors(db, as_of=scoring_horizon(day))
        return {field: anchor.status for field, anchor in anchors.items() if anchor.status != "fresh"}

    reports: list[SessionExecutionReport] = []
    for entry in entries:
        activity = act_by_id.get(entry.matched_activity_id) if entry.matched_activity_id else None
        planned_session = session_by_id.get(entry.id)
        in_force = (
            record_in_force(
                revisions.get(planned_session.id, []),
                at=activity.started_at if activity is not None else None,
            )
            if planned_session is not None and planned_session.id else None
        )
        day = _own_day(activity, as_of, zone) if activity is not None else None
        own_day = own_day_anchors and day is not None
        comparator_reads, ends_read = _anchor_reads(entry, planned_session) if own_day else (False, False)
        if own_day and (not summary_only or comparator_reads or ends_read or comments is not None):
            session_metrics, session_zone_sets = _metrics_on(day), _zone_sets_on(day)
            session_profile: dict[str, Any] = {k: v for k, v in session_metrics.items() if v is not None}
            adherence_metrics = _adherence_metrics_on(day) if comparator_reads else session_metrics
        else:
            session_metrics, session_zone_sets, session_profile = metrics, zone_sets, profile
            adherence_metrics = metrics
        reports.append(
            _session_report(
                entry,
                planned_session,
                activity,
                as_of=as_of,
                metrics=session_metrics,
                profile=session_profile,
                zone_sets=session_zone_sets,
                adherence_metrics=adherence_metrics,
                session_report=(
                    session_reports.get(activity.raw_activity_id) if activity is not None else None
                ),
                laps=laps_by_activity.get(str(activity.id)) if activity is not None else None,
                hr_stream=(lambda a=activity: _hr_stream(db, a)) if analyst_reads and activity is not None else None,
                in_force=in_force,
                anchors_then=(lambda d=day: _metrics_on(d)) if analyst_reads and day is not None else None,
                summary_only=summary_only,
                key_part=KeyPartReads(
                    stream=lambda a=activity: _stream_payload(db, a),
                    commented=_commented_since(activity, commented.get(entry.id), zone),
                    anchor_status=_anchor_status_on(day),
                ) if comments is not None and activity is not None and day is not None else None,
            )
        )

    return reports


def _anchor_reads(entry: PlannedSessionEntry, planned_session: PlannedSession | None) -> tuple[bool, bool]:
    """Whether the anchors a matched session is judged on can change what its report says:
    ``(the comparator reads them, rule 3 reads them)``.

    The comparator (its adherence and the status ladder's rules on it) reads them only past its
    repetition gate: a run, ride or swim whose plan prescribes repetitions
    (``adherence.prescribes_repetitions``). That gate reads the plan alone, since
    ``adherence.rep_plan`` never takes a rep from a repeat; only such a session pays the
    stale-inclusive pass its adherence is scored on. Rule 3 reads them for a warm-up or cool-down
    given by distance (:func:`_judged_minutes`), only when a step between the ends is untimed and
    an end is untimed too. A summary report pays no pipeline pass for the own day of a session
    that reads neither: its summary is the same on any anchors."""
    if planned_session is None or entry.sport not in (SportType.RUN.value, SportType.BIKE.value, SportType.SWIM.value):
        return False, False
    dump = planned_session.prescription.model_dump()
    flat = _flat_plan(entry.sport, dump.get("session_structure") or [])
    work = [b for b in flat if b.intent == "work"]
    comparator = prescribes_repetitions(work, declared_test=declares_test(dump.get("general_info") or {}))
    ends_untimed = any(b.intent in _UNRECORDED_INTENTS and not b.duration_seconds for b in flat)
    ends = ends_untimed and any(b.intent not in _UNRECORDED_INTENTS and not b.duration_seconds for b in flat)
    return comparator, ends


def _sessions_by_id(db: Session, iso_week: str) -> dict[str, PlannedSession]:
    """The week's planned sessions (full prescriptions) by their ``s_`` id: the key every
    summary entry carries (``PlannedSessionEntry.id``)."""
    week = load_week_file(db, iso_week)
    return {ps.id: ps for ps in week.sessions if ps.id} if week is not None else {}


def build_matched_session_report(
    db: Session, iso_week: str, session_id: str, *, as_of: datetime.date,
    metrics: dict[str, float | None], zone_sets: dict, own_day_anchors: bool,
    revisions: dict[str, list[RevisionStamp]] | None, comments: CommentRead | None = None,
) -> SessionExecutionReport | None:
    """One full report, activity ownership decided by the entire containing week; ``comments`` adds its
    key-part facts."""
    summary = get_week_execution_summary(db, iso_week=iso_week)
    entries = [entry for entry in summary.planned.sessions if entry.id == session_id] if summary.planned else []
    if not entries:
        return None
    planned = _sessions_by_id(db, iso_week)
    activities = activities_on_days(db, summary.start_date, summary.end_date)
    reports = _session_execution_reports(
        db, entries, planned, {str(a.id): a for a in activities},
        as_of=as_of, metrics=metrics, zone_sets=zone_sets, analyst_reads=False,
        own_day_anchors=own_day_anchors, revisions=revisions, comments=comments,
    )
    return reports[0]


def build_session_report(
    db: Session, iso_week: str, session_id: str, *, as_of: datetime.date, comments: CommentRead,
) -> SessionExecutionReport | None:
    """One planned session's report with its key-part facts, on the anchors of the day it was done: what an
    assessment is stamped with and the session page prints (``analytics.plan_measures.assessed_session``). A
    session not done has no day of its own and nothing to judge, so no threshold is read for it. None when
    ``iso_week`` holds no such session."""
    return build_matched_session_report(
        db, iso_week, session_id, as_of=as_of, metrics={}, zone_sets={}, own_day_anchors=True, revisions=None,
        comments=comments,
    )


def build_activity_execution_report(
    db: Session, activity: ActivityResult, *, as_of: datetime.date, summary_only: bool = False,
    comments: CommentRead | None = None,
) -> SessionExecutionReport | None:
    """Enrich the first canonical week match for one activity, on its own-day anchors.

    Matching and claim order still see every sibling in the athlete-local containing
    week. An unplanned activity needs no session enrichment, revisions or thresholds.
    Unlike a dashboard plan window, historical activity detail always uses its own day.
    ``summary_only`` builds the summary report (the status, its comparison), as
    :func:`build_week_execution_report` does; ``comments`` adds the key-part facts to either.
    """
    from traen.analytics.threshold_state.candidates import prime_threshold_reads
    from traen.plan.dates import iso_week_of

    day = _own_day(activity, as_of, athlete_zone())
    iso_week = iso_week_of(athlete_day(activity.started_at))
    summary = get_week_execution_summary(db, iso_week=iso_week)
    entry = next((entry for entry in summary.planned.sessions
                  if entry.matched_activity_id == str(activity.id)), None) if summary.planned else None
    if entry is None:
        return None
    planned = _sessions_by_id(db, iso_week)
    prime_threshold_reads(db, [scoring_horizon(day)])
    return _session_execution_reports(
        db, [entry], planned, {str(activity.id): activity}, as_of=as_of,
        metrics={}, zone_sets={}, analyst_reads=False, own_day_anchors=True,
        # None loads only the selected session's revisions; {} would discard its prediction.
        revisions=None, summary_only=summary_only, comments=comments,
    )[0]


def week_summary_report(db: Session, iso_week: str, *, as_of: datetime.date) -> WeekExecutionReport:
    """``iso_week``'s summary report as of ``as_of`` (:func:`build_week_execution_report` with
    ``summary_only``: each session's status and live comparison on its own day's anchors, no
    anchors read for a session with no activity, no analyst reads), memoized per request on the
    week and ``as_of``. For the running week ``week_review`` without ``detail`` and the execution
    flags behind it (:func:`matched_comparisons`) ask the same ``as_of``, the athlete's today, and
    read one build. A past week is built twice: the review reads it as of today, the flags as of
    its Sunday, and the key cannot be clamped to the week's end, because an unmatched Sunday
    session reads ``today`` as of its Sunday and ``missed`` after. Shared: read it, never mutate it."""
    return memoized(
        ("week_summary_report", tenant_key(), iso_week, as_of),
        lambda: build_week_execution_report(
            db, iso_week, as_of=as_of, metrics={}, zone_sets={}, analyst_reads=False, summary_only=True,
        ),
    )


def matched_comparisons(db: Session, iso_week: str, *, as_of: datetime.date) -> dict[str, dict[str, Any] | None]:
    """``{analytics id -> its comparison}`` for every activity a planned session of ``iso_week``
    matched: the live adherence its session report carries (``SessionExecutionReport.comparison``),
    on the session's own-day anchors, read off the summary report (:func:`week_summary_report`),
    which reads no anchors for a session with no activity. An activity no session matched has
    none: the copy the sync stored on it compared it with a session it no longer completes."""
    report = week_summary_report(db, iso_week, as_of=as_of)
    return {r.matched_activity_id: r.comparison for r in report.sessions if r.matched_activity_id}


def reps_as_one_effort(db: Session, iso_week: str, *, as_of: datetime.date) -> dict[str, int]:
    """``{analytics id -> its reps done as one effort}`` for every activity a planned session of
    ``iso_week`` matched whose recording shows that session's reps done as one continuous effort
    (``SessionExecutionReport.reps_as_one_effort``), off the same summary report as
    :func:`matched_comparisons`. The execution flags count each as a session under its targets."""
    report = week_summary_report(db, iso_week, as_of=as_of)
    return {
        r.matched_activity_id: r.reps_as_one_effort
        for r in report.sessions if r.matched_activity_id and r.reps_as_one_effort
    }


def build_week_execution_report(
    db: Session,
    iso_week: str,
    *,
    as_of: datetime.date | None = None,
    metrics: dict[str, float | None] | None = None,
    zone_sets: dict | None = None,
    analyst_reads: bool = True,
    own_day_anchors: bool = True,
    revisions: dict[str, list[RevisionStamp]] | None = None,
    summary_only: bool = False,
    comments: CommentRead | None = None,
) -> WeekExecutionReport:
    """Assemble the completed-vs-planned report for one ISO week.

    Parameters mirror :func:`traen.analytics.week.get_week_summary`; ``as_of``
    anchors today/planned/missed status and is a day on the ATHLETE'S calendar
    (defaults to their today — a session is missed when THEIR day has passed,
    not when the server's has).
    ``metrics``/``zone_sets`` accept precomputed threshold/zone context so
    multi-week callers (trend mode, the snapshot builder) don't re-run the
    threshold pipeline per week. It is the context of the sessions that have no
    activity (missed, future), and of every session when ``own_day_anchors`` is off.
    ``own_day_anchors`` (default on) judges each MATCHED session on the anchors and
    zone sets in force on its own day — its adherence, zones and scores — as
    ``session_structure`` and the stored adherence judge it (bug hunt BH-24), at two
    pipeline passes per distinct activity day. Whole-history request reads reuse their
    source rows; bounded reads query only the required lookbacks. A single-session
    reader enriches only its selected match, so sibling days make no anchor reads.
    A surface whose weeks are bounded (one
    week, the plan window) keeps it on; only the dashboard's weeks
    outside the plan window turn it off, because building every stored week would make
    the cost grow with every recorded training day (P4-01, below): those weeks are
    judged on today's anchors.
    ``analyst_reads`` (default on) makes the session analyst's readings that cost a
    read of their own: ``hr_vs_expected`` (the activity's stored HR stream) and the
    prediction's "anchors changed since" note. A surface that shows neither (the
    dashboard's plan payload, the activity page) turns them off, so its
    cost does not grow with every recorded training day (the session stimulus
    phase-4 review, P4-01).
    ``revisions`` accepts the sessions' revisions read once (``session_revisions``) by a
    multi-week caller; it must cover every session of the week, and None reads the week's.
    ``comments`` (default none) adds each done session's key-part facts: ``week_review(detail)``.
    Manually-logged sessions are ordinary
    ``ActivityResult`` rows and flow through the same matching.
    """
    as_of = as_of or athlete_today()

    summary: WeekSummary = get_week_execution_summary(db, iso_week=iso_week)
    planned = summary.planned

    # ORM rows for the window — the report needs interval_analysis etc.,
    # which the summary's serialized entries deliberately don't carry.
    activities = activities_on_days(db, summary.start_date, summary.end_date)
    act_by_id: dict[str, ActivityResult] = {str(a.id): a for a in activities}

    # Planned sessions (full prescriptions) by their id. A week whose plan failed to load has
    # none in its summary (its note says why), and no second load is tried for it.
    session_by_id = _sessions_by_id(db, summary.week) if planned is not None and planned.sessions else {}

    if metrics is None:
        metrics = build_threshold_dict(db)
    # A run, bike or swim session's planned side is its prediction record (W2c), so the
    # profile only ever costs a strength or other session, on the coarse path.
    if zone_sets is None:
        zone_sets = to_resolver_dict(get_current_training_zones(db))

    reports = _session_execution_reports(
        db, planned.sessions if planned else [], session_by_id, act_by_id,
        as_of=as_of, metrics=metrics, zone_sets=zone_sets, analyst_reads=analyst_reads,
        own_day_anchors=own_day_anchors, revisions=revisions, summary_only=summary_only, comments=comments,
    )

    # Standing commitments (gap 22). Attribution is COMPUTED here, never stored:
    # `ActivityResult` is deleted and re-inserted by every transform, which is
    # what stranded gap 1's evidence keys, so the durable handle is
    # `raw_activity_id`. Rule 1 of the attribution — a linked planned session
    # wins — is what stops a Tuesday commute being filed as the Tuesday interval
    # session and deleting a real adherence record. Only a link that RESOLVES into
    # this week counts, as in the week reader (`week.resolving_session_links`): a
    # link a reshape dangled is the ghost of a session and shields no commute.
    from traen.analytics.week import resolving_session_links

    commitments = list_commitments(db)
    zone = athlete_zone()
    attributions = attribute_activities(
        activities, commitments, zone=zone,
        resolving_session_ids=resolving_session_links(db, activities, summary.start_date),
    )
    commitment_by_activity_id = {
        str(a.id): attributions.get(a.raw_activity_id)
        for a in activities
        if attributions.get(a.raw_activity_id) is not None
        and attributions[a.raw_activity_id].commitment_id is not None
    }

    # ── Unplanned executed activities ───────────────────────────────────────
    unplanned: list[UnplannedActivity] = []
    for day in summary.days:
        for ae in day.activities:
            if ae.unplanned:
                unplanned.append(
                    UnplannedActivity(
                        activity_id=ae.activity_id,
                        date=day.date,
                        weekday=day.weekday,
                        sport=ae.sport,
                        minutes=ae.minutes,
                        distance_km=ae.distance_km,
                        load_score=ae.load_score,
                        interval_summary=ae.interval_summary,
                        commitment_id=getattr(
                            commitment_by_activity_id.get(ae.activity_id), "commitment_id", None
                        ),
                        commitment_label=getattr(
                            commitment_by_activity_id.get(ae.activity_id), "label", None
                        ),
                    )
                )

    scores = [r.adherence_score for r in reports if r.adherence_score is not None]
    mean_score = round(sum(scores) / len(scores), 1) if scores else None
    if summary_only:
        return WeekExecutionReport(
            iso_week=summary.week, start_date=summary.start_date, end_date=summary.end_date,
            duration=_metric_delta("duration_min", None,
                                   float(summary.totals.total_minutes) if activities else None),
            load=_metric_delta("load", None, None), sessions=reports, unplanned=unplanned,
            mean_adherence_score=mean_score,
        )

    # ── Roll-up ─────────────────────────────────────────────────────────────
    counts: dict[str, int] = {}
    for r in reports:
        counts[r.status.value] = counts.get(r.status.value, 0) + 1

    def _sum_or_none(values: list[float]) -> float | None:
        return round(sum(values), 1) if values else None

    def _planned_sum(metric: str) -> float | None:
        return _sum_or_none(
            [d.planned for r in reports for d in r.deltas if d.metric == metric and d.planned is not None]
        )

    planned_minutes = _planned_sum("duration_min")
    # A week's planned load is what was expected of it: the sum of the recorded forecasts,
    # or None while any run, bike or swim session reads "not predicted" (W2c) or holds a
    # forecast that left work untimed, or any session's estimate raised (a partial sum).
    not_predicted = sum(1 for r in reports if r.prediction is not None and r.prediction.status == "not_predicted")
    load_untimed = sum(1 for r in reports if r.prediction is not None and r.prediction.load_untimed)
    unestimated = sum(1 for r in reports if UNESTIMATED_LOAD in r.flags)
    planned_load = _planned_sum("load") if not (not_predicted or load_untimed or unestimated) else None
    actual_minutes = float(summary.totals.total_minutes) if activities else None

    per_sport: dict[str, MetricDelta] = {}
    sports = {r.sport for r in reports} | set(summary.totals.by_sport)
    for sport in sorted(sports):
        p = _sum_or_none(
            [
                d.planned
                for r in reports
                if r.sport == sport
                for d in r.deltas
                if d.metric == "duration_min" and d.planned is not None
            ]
        )
        sport_totals = summary.totals.by_sport.get(sport)
        a = float(sport_totals.minutes) if sport_totals else None
        per_sport[sport] = _metric_delta("duration_min", p, a)

    # Component-wise means over sessions where each component was measurable.
    def _component_mean(component: str) -> float | None:
        vals = [
            getattr(r.scores, component)
            for r in reports
            if r.scores is not None and getattr(r.scores, component) is not None
        ]
        return round(sum(vals) / len(vals), 1) if vals else None

    mean_scores: ComponentScores | None = None
    component_means = {c: _component_mean(c) for c in ("duration", "intensity", "structure", "composite")}
    if any(v is not None for v in component_means.values()):
        mean_scores = ComponentScores(**component_means, weights={})

    # Week intensity compliance: planned zone minutes across sessions vs
    # executed zone minutes across ALL activities (matched + unplanned), keyed by
    # zone system (bug hunt BH-25): a matched activity counts in the systems its
    # session was read in, an unplanned one in its own (`_default_zone_system`).
    # Summed by label alone, a ride's power Z2 and a run's heart-rate Z2 were one row.
    week_planned_zones: dict[ZoneKey, float] = {}
    week_actual_zones: dict[ZoneKey, float] = {}

    def _add(into: dict[ZoneKey, float], key: ZoneKey, minutes: float | None) -> None:
        if minutes:
            into[key] = round(into.get(key, 0.0) + minutes, 1)

    for r in reports:
        for zc in r.zones:
            key = (zc.sport or "", zc.metric or "", zc.zone)
            _add(week_planned_zones, key, zc.planned_min)
            _add(week_actual_zones, key, zc.actual_min)
    matched_ids = {r.matched_activity_id for r in reports if r.matched_activity_id}
    for a in activities:
        if str(a.id) in matched_ids or (system := _default_zone_system(a)) is None:
            continue
        for label, minutes in (_executed_zone_minutes(a, system, metrics, zone_sets) or {}).items():
            _add(week_actual_zones, (*system, label), minutes)

    return WeekExecutionReport(
        iso_week=summary.week,
        start_date=summary.start_date,
        end_date=summary.end_date,
        counts=counts,
        unplanned_count=len(unplanned),
        commitment_count=sum(1 for u in unplanned if u.commitment_id is not None),
        duration=_metric_delta("duration_min", planned_minutes, actual_minutes),
        load=_metric_delta("load", planned_load, summary.totals.total_load),
        sessions_not_predicted=not_predicted,
        sessions_load_untimed=load_untimed,
        sessions_load_unestimated=unestimated or None,
        per_sport_duration=per_sport,
        mean_scores=mean_scores,
        zones=_zone_comparisons(week_planned_zones, week_actual_zones),
        mean_adherence_score=mean_score,
        sessions=reports,
        unplanned=unplanned,
        note=planned.note if planned else None,
    )


# ---------------------------------------------------------------------------
# The week review's detail
# ---------------------------------------------------------------------------

#: What a planned session's report adds to its week-review entry. Left out: what the
#: entry already carries, the handle it never publishes (``matched_activity_id`` is the
#: transient analytics id, where the entry names the activity by its key), and ``key``,
#: the retired key-session marker.
_REVIEW_ENTRY_OMITS = frozenset({
    "schema_version", "session_id", "date", "weekday", "sport", "title", "key",
    "matched_activity_id",
})
#: A strength session's own words and time, kept beside its one-line sets (WORKLOG D249): the
#: record's rating, feel and notes reach the review here, not through :func:`athlete_words`.
_STRENGTH_WORDS = frozenset({"duration_minutes", "session_rpe", "feel", "notes"})
#: The week report's planned-vs-actual totals, as the review's ``planned.rollup``. Its
#: sessions are merged into the entries and its unplanned list is not repeated.
_REVIEW_ROLLUP_FIELDS = frozenset({
    "duration", "load", "per_sport_duration", "zones", "mean_scores", "sessions_not_predicted",
    "sessions_load_untimed", "sessions_load_unestimated", "commitment_count",
})


def athlete_words(db: Session, report: WeekExecutionReport) -> dict[str, dict]:
    """``{matched analytics id -> what the athlete said about the session}`` for the week's
    matched sessions, read once for the week. The report already carries the record's
    fuelling (``fuelling.recorded``) and a strength session's words (``strength``); this is
    the rest.

    The post-session record's own ``session_rpe``, ``feel`` and ``notes``, as written, and the
    ratings the record does not hold, each with its source
    (:func:`traen.analytics.efficiency.effort_beyond_record`)."""
    import uuid

    from sqlalchemy.orm import load_only

    from traen.interactions.session_report import reports_by_raw_id

    matched = [uuid.UUID(r.matched_activity_id) for r in report.sessions if r.matched_activity_id]
    if not matched:
        return {}
    # The columns the resolver reads, and no others (`data_tier` tells a self-report).
    rows = db.execute(
        select(ActivityResult)
        .options(load_only(
            ActivityResult.id, ActivityResult.raw_activity_id, ActivityResult.rpe, ActivityResult.workout_rpe,
            ActivityResult.feel, ActivityResult.data_tier,
        ))
        .where(ActivityResult.id.in_(matched))
    ).scalars().all()
    records = reports_by_raw_id(db, [row.raw_activity_id for row in rows])
    words: dict[str, dict] = {}
    for row in rows:
        record = records.get(row.raw_activity_id)
        said: dict = {} if record is None else {
            k: v for k, v in (("session_rpe", record.session_rpe), ("feel", record.feel), ("notes", record.notes))
            if v is not None
        }
        said |= effort_beyond_record(row, record)
        if said:
            words[str(row.id)] = said
    return words


def with_execution_detail(
    review: dict, report: WeekExecutionReport, keys: dict[str, str], *, words: dict[str, dict] | None = None,
    assessments: dict[str, dict] | None = None,
) -> dict:
    """``week_review(detail=true)``: the review payload (``WeekSummary.review_view``) with
    this week's execution report laid over it. ``keys`` maps analytics ids to activity
    keys (``traen.analytics.week.activity_keys``); ``words`` is :func:`athlete_words`; ``assessments`` the
    coach's assessment of each session that has one, by session id, as ``traen.coach.assessments`` serves it.

    - Each planned session gains its report: the deltas, scores, zones, sets and bouts,
      the strength and fuelling comparisons, the prediction and ``hr_vs_expected``, and
      what the athlete said about it (``report``: the record's session_rpe, feel and notes,
      and where the record carries no rating, the watch's or the log's with its source;
      :func:`athlete_words`). Its status, the counts and the mean adherence are the
      review's, already off this report (:meth:`traen.analytics.week.PlannedSummary.review_view`).
    - ``key_part`` is each done session's key-part facts (:mod:`traen.analytics.key_part`). A
      strength session's sets and a swim's reps are read there alone (WORKLOG D249): every set
      stays in ``activity_detail`` and on the dashboard, which reads the report itself.
    - ``planned.rollup`` carries the week's planned-vs-actual totals.
    - The report's separate unplanned list is not repeated: the days flag each unplanned
      activity, and a standing commitment's leg is labelled there (``commitment``) so it
      does not read as extra training.
    """
    words = words or {}
    out = dict(review)
    planned = review.get("planned")
    if planned is not None:
        by_session = {r.session_id: r for r in report.sessions if r.session_id}
        sessions = []
        for entry in planned["sessions"]:
            r = by_session.get(entry.get("session_id"))
            if r is None:
                sessions.append(entry)
                continue
            detail = {
                k: v for k, v in r.model_dump(mode="json", exclude_none=True, exclude=_REVIEW_ENTRY_OMITS).items()
                if v not in ([], {})
            }
            if r.key_part is not None:
                detail["key_part"] = r.key_part.view()
            if assessments and r.session_id in assessments:
                detail["assessment"] = assessments[r.session_id]
            if r.strength is not None:
                detail["strength"] = r.strength.model_dump(mode="json", exclude_none=True, include=_STRENGTH_WORDS)
            if r.sport == SportType.SWIM.value:
                detail.pop("sets", None)
                detail.pop("bouts", None)
            if r.matched_activity_id in words:
                detail["report"] = words[r.matched_activity_id]
            merged = {k: v for k, v in entry.items() if k not in ("adherence_score", "adherence_verdict")}
            sessions.append(merged | detail)
        out["planned"] = {
            **planned,
            "sessions": sessions,
            "rollup": report.model_dump(mode="json", exclude_none=True, include=set(_REVIEW_ROLLUP_FIELDS)),
        }
    labels = {
        keys[u.activity_id]: u.commitment_label
        for u in report.unplanned
        if u.commitment_label and u.activity_id in keys
    }
    if labels:
        out["days"] = [
            {
                **day,
                "activities": [
                    a | {"commitment": labels[a["activity_key"]]} if a.get("activity_key") in labels else a
                    for a in day["activities"]
                ],
            }
            for day in review["days"]
        ]
    return out
