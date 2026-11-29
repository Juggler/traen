"""Plan matching: which planned session a freshly transformed activity executed, and how well.

:meth:`traen.sync.service.SyncService._transform_raw` keeps the session a manual log named for itself
(:func:`keep_preset_link`), then ``SyncService._match_and_score_adherence`` runs
:func:`match_and_score_adherence` when the service was built with ``match_plan``, handing it the
anchors and zone sets the transform just ran on, the activity's day on the athlete's calendar and
the service's commitment filter (``SyncService._commitment_shaped``, which holds the run's standing
commitments).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

import structlog
from sqlalchemy.orm import Session

from traen.analytics.adherence import adherence_to_dict, classify, stage_evidence
from traen.analytics.threshold_state.config import PROTOCOL_EXTRACTION_RULES
from traen.analytics.zones_view import TrainingZones, to_resolver_dict
from traen.db.errors import loggable_traceback, safe_text
from traen.db.models import ActivityResult, RawActivity
from traen.plan.match_source import prescribed_sessions_for_date
from traen.transformers.base import lap_splits
from traen.transformers.matching import match_session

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
    zone_sets: list[TrainingZones],
    activity_date: date,
    *,
    commitment_shaped: Callable[[ActivityResult], bool],
    preset_link: str | None = None,
) -> None:
    """Match a freshly-transformed activity to a plan session and,
    when matched, compute interval-level adherence.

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

    ``athlete_metrics`` and ``zone_sets`` are the inputs the transform just
    derived the activity on (``SyncService._transform_inputs_for``, the day's
    ``scoring_horizon``), so the adherence is stored on the anchors the row was
    scored on, never on a second read made after the new row is flushed.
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

            adherence = _score_adherence(activity, matched, athlete_metrics, zone_sets)
            # Assign only after the full pipeline succeeds — a failure above
            # leaves both fields at None, keeping the activity clean.
            activity.planned_session_id = matched["id"]
            activity.interval_adherence = adherence_to_dict(adherence)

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


def _score_adherence(activity: ActivityResult, matched: dict, athlete_metrics: dict, zone_sets: list[TrainingZones]):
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
        # The day's zone sets, the transform's own: a percent-targeted easy lead-in
        # reads against the athlete's own bands, as the live reads do (adherence.rep_plan).
        zone_sets=to_resolver_dict({(zones.sport, zones.metric_type): zones for zones in zone_sets}),
    )
