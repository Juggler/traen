"""Plan matching: which planned session a freshly transformed activity executed, and how well.

:meth:`traen.sync.service.SyncService._transform_raw` keeps the session a manual log named for itself
(:func:`keep_preset_link`), then ``SyncService._match_and_score_adherence`` runs
:func:`match_and_score_adherence` when the service was built with ``match_plan``, handing it the
anchors and zone sets the transform just ran on, the activity's day on the athlete's calendar and
the service's commitment filter (``SyncService._commitment_shaped``, which holds the run's standing
commitments).

The matcher takes the activity's plan week lock before it reads the plan (:func:`lock_plan_week`, which
says the rule once: who takes it, in what order, and what a wait that runs out costs).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, tzinfo

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.analytics.adherence import adherence_to_dict, classify, stage_evidence
from traen.analytics.threshold_state.config import PROTOCOL_EXTRACTION_RULES
from traen.analytics.zones_view import TrainingZones, to_resolver_dict
from traen.db.errors import loggable_traceback, safe_text
from traen.db.models import ActivityResult, RawActivity
from traen.db.scoped import bound_lock_wait, lock_week
from traen.plan.dates import iso_week_of
from traen.plan.match_source import prescribed_sessions_in
from traen.schemas.manual_activity import ManualActivityLog
from traen.timezone import athlete_day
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


def lock_plan_week(db: Session, day: date) -> bool:
    """Take the plan week lock of ``day``'s ISO week, the one a plan write holds (``db.scoped.lock_week``),
    for this transaction, after the week's link lock (below); False when the week has no row.

    **A session becomes done only under its week's lock** (WORKLOG D266). A plan write (``put_sessions``,
    ``plan_revert``'s restore and whole-write undo, the repredict) locks the weeks it touches
    (``coach.write.txn.lock_weeks``), runs the past/done guard (``traen.coach.past_guard``), which reads whether each
    session it changes already has its matched activity, and commits. So every transaction that decides an activity's
    link to a planned session takes this lock before it reads the plan and holds it until it commits: the transform's
    match (:func:`match_and_score_adherence`), whose transaction also writes the activity's row, re-derives it and
    carries a superseded self-report's link and records onto it (``SyncService._transform_raw``), and the supersession
    verdict after a pass (``SyncService._judge_after_pass``). A link then either commits before a plan write's guard
    reads, or waits for that write's commit and reads the plan as it wrote it.

    - **The activity's own week, one per transaction.** The week summary reads a session's executed state
      from its own week's activities only (``traen.analytics.week``), and the matcher's candidates are the
      activity's own week (``traen.transformers.matching``), so the week of the activity's day on the
      athlete's calendar is the one to lock. A week with no row has no session to match: the matcher
      reads nothing then, not even a week a plan write creates a moment later, whose sessions are new and
      so never read by a guard.
    - **Link writers also queue on a week with no row**: a transaction-level advisory lock keyed on the
      athlete and the week (the link lock), taken before the row. Without it a record write and a sync that
      supersedes its self-report in a week with no plan did not wait for each other, and the words landed
      on a new record of the superseded raw (BH-12). Plan writes take the row only. A savepoint's rollback
      lets go of both (``interactions.session_report_write.put_session_report``).
    - **Held to the commit, so the pass commits per activity** (``SyncService._transform_unprocessed``): a
      plan write waits for one activity's match, never for a batch, a FIT parse (the derive runs before
      the match) or a Garmin call (the fetch commits nothing under it).
    - **A wait is bounded by** ``db.scoped.LOCK_WAIT`` (:func:`~traen.db.scoped.bound_lock_wait`), as a
      plan write's is. One that runs out raises SQLSTATE 55P03 out of the transform, never into the
      matcher's best-effort ``try``: the activity's savepoint rolls back whole, so nothing is stored
      unlinked or linked without the lock, and its raw stays unprocessed, which the next pass transforms
      and matches (it reads every unprocessed raw). A request (``log_activity``, the dashboard's tick, a
      report write) writes nothing and answers busy, to be sent again: a tool ``BUSY``
      (``app.tools.plan_gate.refused_when_busy``), the dashboard 503 (``app.interactions_api.busy_as_503``).
    - **Lock order.** Plan writes take the athlete's item lock, then week rows in sorted order, and never
      a link lock or an activity's rows, so a link writer waiting for a week holds nothing a plan write
      waits for. A link writer takes a week's link lock, then its row. Among link writers: a recording's
      raw, then its week, then the post-session records, self-reports' raws and kept set logs; a
      self-report's week before its raw and its record. So a writer that holds a
      self-report's rows before it transforms the self-report takes its week first: the pass for a
      self-report it meets, the tick (``sync.manual.materialize_completion``), the record write
      (``interactions.session_report_write.put_session_report``), the strength refreeze
      (``sync.manual.refreeze_strength_plan_loads``, in day order) and the operator's flag and unflag
      (``sync.activity_flags``).
    - **A removal takes the week too, though it only takes a match away** (a guard that read the session done
      refused, and never let a write change a done session): an un-tick or ``delete_manual_activity`` locks the
      self-report's record and raw, which the form's save takes in the other order under this lock
      (``sync.manual._delete_rows_for_raw``). A transform built without ``match_plan`` (the operator's import
      of a pre-device log, unit tests) matches nothing and takes none.
    """
    bound_lock_wait(db)
    iso_week = iso_week_of(day)
    link = func.hashtextextended(
        func.concat("traen.plan_week:", func.current_setting("app.athlete_id"), ":", iso_week), 0
    )
    db.execute(select(func.pg_advisory_xact_lock(link)))
    return lock_week(db, iso_week) is not None


def self_report_day(raw: RawActivity, zone: tzinfo) -> date:
    """A self-report's day on the athlete's calendar, as its transform will store and match it: the start
    its payload states (``ManualActivityLog.started_at_utc``) in ``zone``. Read before its raw is locked,
    for the week :func:`lock_plan_week` takes first."""
    return athlete_day(ManualActivityLog.model_validate(raw.raw_data).started_at_utc(), zone)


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
    only when built with ``match_plan`` (``SyncService._match_and_score_adherence``).
    **The week is locked first** (:func:`lock_plan_week`), after the flush and outside the
    try, so a wait that runs out fails the transform rather than this match, and the
    sessions are read under the lock, in ``db`` (``match_source.prescribed_sessions_in``).
    Adherence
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
    if not lock_plan_week(db, activity_date):
        return
    try:
        with db.begin_nested():
            session_dicts = prescribed_sessions_in(db, activity_date)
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
