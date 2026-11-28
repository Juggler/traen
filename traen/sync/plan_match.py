"""Plan matching: which planned session a freshly transformed activity executed, and how well.

:meth:`traen.sync.service.SyncService._transform_raw` keeps the session a manual log named for itself
(:func:`keep_preset_link`), then ``SyncService._match_and_score_adherence`` runs
:func:`match_and_score_adherence` when the service was built with ``match_plan``, handing it the
activity's day on the athlete's calendar and the service's commitment filter
(``SyncService._commitment_shaped``, which holds the run's standing commitments).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import NamedTuple

import structlog
from sqlalchemy.orm import Session

from traen.analytics.adherence import adherence_to_dict, classify, declares_test, stage_evidence
from traen.analytics.session_analysis.segments import LAP_MATCH_TOLERANCE_S
from traen.analytics.threshold_state.config import PROTOCOL_EXTRACTION_RULES
from traen.analytics.zones_view import get_current_training_zones, to_resolver_dict
from traen.db.errors import loggable_traceback, safe_text
from traen.db.models import ActivityResult, ActivitySplit, RawActivity
from traen.enums import SportType
from traen.plan.match_source import prescribed_sessions_for_date
from traen.schemas.interval_adherence import PlannedBout
from traen.transformers.base import lap_splits
from traen.transformers.fit_parser import FitData, watch_steps
from traen.transformers.interval_detector import types_laps
from traen.transformers.matching import match_session
from traen.transformers.plan_flattener import flatten_plan
from traen.transformers.session_parts import PRESSED

logger = structlog.get_logger(__name__)

# Protocol-anchor durations for the matcher's test-shape gate: a DATE_SHIFTED
# claim on a `workout_type: test` session needs a lap near the protocol's
# anchor effort. Derived from the extractor's own rules so "what a test looks
# like" has one definition; matching.py stays a leaf and takes it as input.
_PROTOCOL_TARGET_SECONDS: dict[str, int] = {
    protocol_id: rule.target_duration_seconds
    for protocol_id, rule in PROTOCOL_EXTRACTION_RULES.items()
}


def keep_preset_link(activity: ActivityResult, raw: RawActivity) -> str | None:
    """The session a manual log named for itself, kept on the activity whatever the scoring finds."""
    preset_link = raw.raw_data.get("planned_session_id") if raw.provider == "manual" else None
    if preset_link:
        # Keep the athlete's own linkage even if scoring below finds nothing
        # to compare against; _match_and_score_adherence overwrites it only
        # when it resolves a session.
        activity.planned_session_id = str(preset_link)
    return preset_link


def match_and_score_adherence(
    db: Session,
    activity: ActivityResult,
    athlete_metrics: dict,
    activity_date: date,
    *,
    commitment_shaped: Callable[[ActivityResult], bool],
    preset_link: str | None = None,
    zone_sets: list | None = None,
    steps: list[StepSpan] | None = None,
) -> None:
    """Match a freshly-transformed activity to a plan session and,
    when matched, compute interval-level adherence.

    ``zone_sets`` are the transform's (E-S169) and ``steps`` the recording's watch steps
    (:func:`watch_step_spans`): with them, an activity matched to a planned protocol test whose
    sport the transform typed no lap for takes its lap types from its own structure
    (:func:`type_protocol_test_laps`). Without them nothing is re-typed.

    ``preset_link`` is the session a manual log named for itself (the
    dashboard completed-click writes it into the payload). It answers *which*
    session this was — it does NOT answer *how well* it was executed, so
    scoring runs either way. A preset link that names no session of the
    activity's week (the session was removed or moved) falls back to
    date+sport matching rather than silently costing the activity its
    adherence.

    Mutates ``activity``:
    - ``planned_session_id``: the resolved plan session's ``s_`` id
      (``traen.plan.match_source``; left None if no plan store / no match).
    - ``interval_adherence``: the comparator's dict output when the activity
      matched a session (applicable=False is still stored, e.g. no detected
      intervals — so the linkage is auditable).

    ``activity_date`` is the activity's day on the athlete's calendar and
    ``commitment_shaped`` the run's commitment filter; the service calls this
    only when built with ``match_plan`` (``SyncService._match_and_score_adherence``). Adherence
    enrichment is best-effort: ANY exception (plan-load failures, matcher
    errors, classify errors, a database error in one of its reads) is caught,
    logged as a warning, and swallowed, and the activity persists. It runs in a
    savepoint of its own, which is what makes that hold for a database error
    too: a failed statement aborts only this savepoint, never the caller's, so
    the transform's next statement still runs. **What the caller has pending is
    flushed first, outside the try**: the activity's own rows and the link
    :func:`keep_preset_link` set fail the transform, never only this match
    (``begin_nested`` would flush them inside the try, where a failure rolls back
    the caller's savepoint and is swallowed, and the raw is stored processed with
    none of its rows). Mutation ordering is safe:
    ``planned_session_id`` and ``interval_adherence`` are only assigned at the
    very end of the happy path, so a mid-failure leaves both fields at their
    pre-call values.
    """
    db.flush()
    try:
        with db.begin_nested():
            session_dicts = prescribed_sessions_for_date(activity_date)
            if not session_dicts:
                return

            matched = _named_session(session_dicts, preset_link)

            if matched is None:
                matched = _date_matched_session(activity, activity_date, session_dicts, commitment_shaped)
                if matched is None:
                    return

            adherence = _score_adherence(db, activity, matched, athlete_metrics, activity_date)
            # Assign only after the full pipeline succeeds — a failure above
            # leaves both fields at None, keeping the activity clean.
            activity.planned_session_id = matched["id"]
            activity.interval_adherence = adherence_to_dict(adherence)
            if zone_sets is not None:
                type_protocol_test_laps(activity, matched, zone_sets=zone_sets, steps=steps or [])

    except Exception as exc:
        logger.warning(
            "adherence matching failed for activity %s on %s — skipping (activity still persisted)",
            activity.id,
            activity_date,
            error=safe_text(exc),
            exc_info=loggable_traceback(exc),
        )


def _named_session(session_dicts: list[dict], preset_link: str | None) -> dict | None:
    """The day's session a preset link names, or None."""
    return next((s for s in session_dicts if s["id"] == preset_link), None) if preset_link else None


def _date_matched_session(
    activity: ActivityResult,
    activity_date: date,
    session_dicts: list[dict],
    commitment_shaped: Callable[[ActivityResult], bool],
) -> dict | None:
    """The day's session date+sport matching finds for the activity, or None (always for a commitment-shaped one)."""
    # Gap 22 sync-side match-pool filtering (spec §13 row 8): a
    # commitment-shaped activity never enters date+sport matching.
    # Without this, a Friday commute leg claims Saturday's planned
    # ride at write time (same sport, ±1 day) and the read side
    # correctly defers to that link — the real ride then reads
    # unplanned while the KEY session scores a Z1 commute, and
    # attribution rule 1 keeps the leg out of the commute ledger
    # too. A preset_link still wins above: the athlete naming the
    # session is a statement, not a shape.
    if commitment_shaped(activity):
        return None
    match = match_session(
        activity.sport_type.value,
        activity_date,
        session_dicts,
        duration_minutes=float(activity.duration_minutes),
        # The fresh splits were flushed before this savepoint; the
        # relationship access reads them back.
        # Laps only (#319): a pool swim's length rows would offer
        # a long wall rest as "a lap near the protocol's anchor"
        # to the DATE_SHIFTED test-claim gate.
        lap_seconds=[s.duration_seconds for s in lap_splits(activity.splits)],
        protocol_targets=_PROTOCOL_TARGET_SECONDS,
    )
    if match.session_id is None:
        return None
    return next((s for s in session_dicts if s["id"] == match.session_id), None)


def _score_adherence(
    db: Session, activity: ActivityResult, matched: dict, athlete_metrics: dict, activity_date: date
):
    """The comparator's reading of how the activity executed its matched session."""
    generated = matched.get("generated_data") or {}
    session_structure = generated.get("session_structure") or []
    # The comparator resolves each bout's own anchor from the profile
    # (audit 2.8) — the same dict the transformer just ran on — and
    # reads `general_info` for one decision only: whether a
    # single-continuous-effort session declared itself a test, which is
    # what keeps a skipped test reading as missed while an ordinary
    # continuous session stops being scored on reps it never had.
    # The laps travel too: a plan prescribing a GRADED LADDER is judged
    # on the athlete's own stage laps, because `interval_analysis` holds
    # only the rungs that cleared the generic work-intensity threshold
    # (issue #263). The comparator reads them for that case and no other.
    return classify(
        sport=activity.sport_type,
        session_structure=session_structure,
        interval_analysis=activity.interval_analysis,
        athlete_metrics=athlete_metrics,
        general_info=generated.get("general_info") or {},
        laps=stage_evidence(activity.splits),
        # The day's zone sets: a percent-targeted easy lead-in reads against the
        # athlete's own bands, as the live reads do (adherence.rep_plan).
        zone_sets=to_resolver_dict(get_current_training_zones(db, as_of=activity_date)),
    )


# ── a planned protocol test with no anchor of its own (E-S169) ──────────────

#: A watch step's kind as its lap's type: an active step is work, every other step its own kind
#: (E-S122; the session parts read the steps the same way, ``session_parts``).
_STEP_LAP_TYPE: dict[str, str] = {
    "warmup": "warmup", "active": "work", "recovery": "recovery", "rest": "recovery", "cooldown": "cooldown",
}
#: A plan step's intent as its lap's type.
_INTENT_LAP_TYPE: dict[str, str] = {"warmup": "warmup", "work": "work", "recovery": "recovery", "cooldown": "cooldown"}
#: How far a pressed lap's distance may sit from a distance step's. A pool lap's distance is an
#: exact multiple of the pool length; a metre is the CSS review's own tolerance (``CssReviewRule``).
_LAP_MATCH_TOLERANCE_M = 1.0


class StepSpan(NamedTuple):
    """One watch step on the laps' time base (``stream_offset_s``, seconds from the first
    record): its start, its end and its kind (``active``, ``warmup`` ...)."""

    start_s: int
    end_s: int
    kind: str


def watch_step_spans(fit_data: FitData | None) -> list[StepSpan]:
    """The recording's watch steps (``fit_parser.watch_steps``, any sport) on the laps' time
    base, or ``[]`` without step data, or when a step states no start."""
    if fit_data is None or not fit_data.records:
        return []
    t0 = fit_data.records[0].timestamp
    steps = watch_steps(fit_data)
    if t0 is None or not steps or any(step.start is None for step in steps):
        return []
    spans = []
    for step in steps:
        start = round((step.start - t0).total_seconds())
        end = round((step.end - t0).total_seconds()) + 1 if step.end is not None else start + round(step.timer_s)
        spans.append(StepSpan(start, end, str(step.split_type).removeprefix("interval_")))
    return spans


def protocol_test_lap_types(laps: list[ActivitySplit], plan: list[PlannedBout], steps: list[StepSpan]) -> list[str]:
    """The lap types of a planned protocol test whose sport has no anchor of its own to type
    them on (E-S169), one per lap, in order:

    1. with watch steps, the kind of the step each lap starts in: an active step is work, the
       others their own kinds (E-S122);
    2. else, with pressed laps, each lap the plan's next step matches takes that step's kind: a
       timed step within ``LAP_MATCH_TOLERANCE_S`` of the lap's timer time, the segment map's
       own tolerance (E-S131), a distance step within a metre of the lap's distance; so the
       test effort is work;
    3. else ``unclassified`` throughout: an auto-lapped test claims no structure, and no
       candidate is read off it (E-S123).

    The extractor's plausibility gates (E-S19, E-S141) still judge whatever is typed work."""
    if steps:
        types = []
        for lap in laps:
            kind = None
            start = lap.stream_offset_s
            if start is not None and start < steps[-1].end_s:
                for step in steps:
                    if step.start_s <= start + 1:  # a lap starts on its step's second, give or take one
                        kind = step.kind
            types.append(_STEP_LAP_TYPE.get(kind or "", "unclassified"))
        return types
    if any(lap.lap_trigger == PRESSED for lap in laps):
        types, next_step = [], 0
        for lap in laps:
            kind = "unclassified"
            for j in range(next_step, len(plan)):
                if _lap_is_step(lap, plan[j]):
                    kind = _INTENT_LAP_TYPE.get(plan[j].intent or "", "unclassified")
                    next_step = j + 1
                    break
            types.append(kind)
        return types
    return ["unclassified"] * len(laps)


def _lap_is_step(lap: ActivitySplit, step: PlannedBout) -> bool:
    """Whether a pressed lap is this plan step: a timed step by the lap's timer time, a distance
    step by the lap's distance (:func:`protocol_test_lap_types`)."""
    if step.duration_seconds:
        return abs(lap.duration_seconds - step.duration_seconds) <= LAP_MATCH_TOLERANCE_S
    if step.distance_meters:
        distance = lap.distance_meters
        return distance is not None and abs(distance - step.distance_meters) <= _LAP_MATCH_TOLERANCE_M
    return False


def type_protocol_test_laps(activity: ActivityResult, matched: dict, *, zone_sets: list, steps: list[StepSpan]) -> None:
    """Type the laps of an activity matched to a planned protocol test (``adherence.declares_test``)
    whose sport has no anchor in the transform's zone sets from its own structure
    (:func:`protocol_test_lap_types`, E-S169). Every other activity keeps the zone rule's types."""
    generated = matched.get("generated_data") or {}
    if not declares_test(generated.get("general_info") or {}):
        return
    sport = activity.sport_type
    if sport not in (SportType.RUN, SportType.BIKE, SportType.SWIM) or types_laps(zone_sets, sport):
        return
    laps = sorted(lap_splits(activity.splits), key=lambda lap: lap.split_order)
    plan = flatten_plan(sport, generated.get("session_structure") or [])
    for lap, split_type in zip(laps, protocol_test_lap_types(laps, plan, steps), strict=True):
        lap.split_type = split_type
