"""The manual supersession's queries: a synced recording retires the self-reports it IS, and keeps
beside it the ones it may not be.

The rule is :mod:`traen.sync.supersession` (pure, no database). This module finds the candidates, asks
the rule, and retires what it corroborates: the records move onto the recording
(:mod:`traen.sync.session_reports`), the set log is carried (:mod:`traen.sync.strength_capture`), and the
self-report's result is deleted while its raw stays, flagged ``superseded_by``.
``SyncService._transform_raw`` runs it on every Garmin transform.
"""

from __future__ import annotations

from datetime import timedelta, tzinfo
from datetime import timezone as dt_timezone

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.models import ActivityResult, RawActivity
from traen.sync.session_reports import repoint_session_reports
from traen.sync.strength_capture import apply_strength_capture
from traen.sync.supersession import MANUAL_OVERLAP_KEPT, overlaps, uncorroborated
from traen.sync.transform import delete_results_for_raw, swim_clock
from traen.timezone import athlete_day

logger = structlog.get_logger(__name__)


def supersede_overlapping_manual(
    db: Session, activity: ActivityResult, garmin_key: str, *, zone: tzinfo, unreached: dict,
    judged_after_pass: list,
) -> None:
    """Retire the self-reports this synced activity IS, and keep the ones it may not be.

    A candidate is a live self-report of the activity's sport that overlaps it: by
    wall clock when the report carried a start time, by ATHLETE-LOCAL day otherwise
    (the 12:00 placeholder carries no time — and the day it names is the athlete's
    calendar day, so a 00:30 local session still meets its same-day report across the
    UTC boundary). A report the athlete confirmed as a separate session
    (``confirmed_distinct``) is never a candidate.

    A candidate is superseded only when :mod:`traen.sync.supersession`'s rule
    corroborates it (:func:`_is_its_session`, and for a time-less report no second
    recording that fits it as well; within a transform pass a recording the pass has not
    reached yet may be that second one, so the verdict waits for the pass's end,
    :meth:`SyncService._judge_after_pass`): its result is deleted and its raw flagged
    ``superseded_by``, so a retransform never resurrects it (the manual transformer
    emits nothing for a superseded raw). "The same sport that day" used to be enough,
    and a 20-minute commute retired a 90-minute trainer ride (the pipeline bug hunt's
    BH-04). A candidate nothing corroborates is kept beside the activity, which carries
    ``MANUAL_OVERLAP_KEPT`` so the possible double count is visible.

    Runs on every Garmin transform, a retransform included, so a kept report is
    judged again each time; one already superseded is not a candidate again.
    ``unreached`` and ``judged_after_pass`` are the transform pass's (``SyncService``'s
    ``_unreached`` and ``_judged_after_pass``): the recordings it has yet to reach, and the
    list a recording joins when its verdict waits for them.
    """
    g_start = activity.started_at
    if g_start.tzinfo is not None:  # DB reads are naive UTC; normalise fresh rows
        g_start = g_start.astimezone(dt_timezone.utc).replace(tzinfo=None)
    # The device raw is the one this transform holds the lock on (identity-mapped).
    device_raw = db.get(RawActivity, activity.raw_activity_id)
    # A swim lasts to the later of its timer's end and its clock's.
    g_minutes = max(activity.duration_minutes, swim_clock(activity, device_raw) or 0)
    g_end = g_start + timedelta(minutes=g_minutes)

    rows = _candidates(db, activity, g_start, g_end)
    overlapping, kept = _judge_candidates(
        db, activity, device_raw, rows, g_start, g_minutes, zone=zone, unreached=unreached,
        judged_after_pass=judged_after_pass,
    )
    if kept:
        _keep_beside(activity, kept, garmin_key)
    if not overlapping:
        return
    _carry_onto_recording(db, activity, overlapping)
    _retire(db, overlapping, garmin_key, zone=zone)


def _candidates(db: Session, activity: ActivityResult, g_start, g_end) -> list:
    """The live self-reports of the activity's sport within a day of its span, newest first."""
    return db.execute(
        select(ActivityResult, RawActivity)
        .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        .where(
            RawActivity.provider == "manual",
            RawActivity.superseded_by.is_(None),
            ActivityResult.sport_type == activity.sport_type,
            ActivityResult.id != activity.id,
            ActivityResult.started_at >= g_start - timedelta(days=1),
            ActivityResult.started_at <= g_end + timedelta(days=1),
        )
        .order_by(RawActivity.ingested_at.desc(), RawActivity.id.desc())
        # As they are now, not as an earlier read in this session left them (`SyncService._judge_after_pass`).
        .execution_options(populate_existing=True)
    ).all()


def _judge_candidates(
    db: Session,
    activity: ActivityResult,
    device_raw: RawActivity | None,
    rows: list,
    g_start,
    g_minutes: float,
    *,
    zone: tzinfo,
    unreached: dict,
    judged_after_pass: list,
) -> tuple[list[tuple[ActivityResult, RawActivity, dict]], list[RawActivity]]:
    """The candidates the rule corroborates as this recording's session, and the ones it keeps beside it."""
    overlapping: list[tuple[ActivityResult, RawActivity, dict]] = []
    kept: list[RawActivity] = []
    for manual_act, manual_raw in rows:
        payload = manual_raw.raw_data or {}
        if payload.get("confirmed_distinct"):
            continue
        timed = bool(payload.get("start_time"))
        # The one candidate definition, shared with the read that finds the kept pairs
        # (`sync_health.kept_overlaps`): wall clock when timed, athlete-local day if not.
        if not overlaps(
            timed=timed, report_start=manual_act.started_at, report_minutes=manual_act.duration_minutes,
            recording_start=g_start, recording_minutes=g_minutes, zone=zone,
        ):
            continue
        # Met by a swim's clock and not by its timer: inside a pause, where it may be another swim.
        clock_only = timed and not overlaps(
            timed=timed, report_start=manual_act.started_at, report_minutes=manual_act.duration_minutes,
            recording_start=g_start, recording_minutes=activity.duration_minutes, zone=zone,
        )
        corroborated = _is_its_session(
            activity, device_raw, manual_act, manual_raw, timed=timed, clock_only=clock_only,
        )
        if corroborated and not timed:
            if _another_recording_fits(db, activity, manual_act, manual_raw, zone=zone):
                corroborated = False  # two recordings fit the report: nothing says which it was
            elif _unreached_may_fit(activity, manual_act, unreached=unreached, zone=zone):
                judged_after_pass.append(activity.raw_activity_id)
                continue  # neither taken nor kept until the pass has transformed the other
        if corroborated:
            overlapping.append((manual_act, manual_raw, payload))
        else:
            kept.append(manual_raw)
    return overlapping, kept


def _keep_beside(activity: ActivityResult, kept: list[RawActivity], garmin_key: str) -> None:
    """Mark the recording ``MANUAL_OVERLAP_KEPT``: the self-reports kept beside it may count twice."""
    anomalies = list(activity.anomalies or [])
    if MANUAL_OVERLAP_KEPT not in anomalies:
        activity.anomalies = [*anomalies, MANUAL_OVERLAP_KEPT]
    logger.info(
        "kept manual activities %s beside synced activity %s: nothing says they are one session",
        ", ".join(raw.provider_activity_id for raw in kept),
        garmin_key,
    )


def _carry_onto_recording(
    db: Session, activity: ActivityResult, overlapping: list[tuple[ActivityResult, RawActivity, dict]]
) -> None:
    """Move the retired self-reports' records onto the recording, and carry their set log and words."""
    recorded = repoint_session_reports(db, activity, [raw for _, raw, _ in overlapping])
    source = next(
        (payload for _, _, payload in overlapping if payload.get("strength_sets")),
        overlapping[0][2],
    )
    apply_strength_capture(activity, source, words=not recorded)


def _retire(
    db: Session, overlapping: list[tuple[ActivityResult, RawActivity, dict]], garmin_key: str, *, zone: tzinfo
) -> None:
    """Flag each corroborated self-report superseded by the recording, and delete its result."""
    for manual_act, manual_raw, _ in overlapping:
        # Flag first, and flush: the UPDATE takes the manual raw's row lock,
        # so a transform of that raw in flight on another connection (a
        # retransform, a capture upgrade) is waited out here rather than
        # raced. Then delete by RAW id — whatever result the raw carries
        # once the wait is over, which may not be the `manual_act` read
        # above. The other side of the same handshake is `SyncService._lock_raw`: a
        # transform that wins the row after this commits re-reads
        # `superseded_by` and emits nothing. Lock order stays report → raw,
        # the order `put_session_report` takes (report row, then the
        # mirrored raw), so the two cannot deadlock each other.
        manual_raw.superseded_by = garmin_key
        db.flush()
        delete_results_for_raw(db, manual_raw.id)
        # Its sport, never its title: a self-report's title is the athlete's text.
        logger.info(
            "superseded manual activity %s (%s, %s) with synced activity %s",
            manual_raw.provider_activity_id,
            manual_act.sport_type.value,
            athlete_day(manual_act.started_at, zone),
            garmin_key,
        )


def _is_its_session(
    activity: ActivityResult,
    device_raw: RawActivity | None,
    manual_act: ActivityResult,
    manual_raw: RawActivity,
    *,
    timed: bool,
    clock_only: bool = False,
) -> bool:
    """Whether a recording corroborates an overlapping self-report as its session:
    :func:`traen.sync.supersession.uncorroborated` finds no reason it does not.

    The plan link it compares is the one ``SyncService._match_and_score_adherence`` gave the
    recording a moment ago; the sessions the athlete named are the tick's
    ``completion_claim`` and a preset ``planned_session_id`` in the payload.
    ``clock_only``: a timed report overlaps it through a swim's clock alone.
    """
    payload = manual_raw.raw_data or {}
    device_payload = (device_raw.raw_data if device_raw is not None else None) or {}
    return uncorroborated(
        sport=activity.sport_type,
        timed=timed,
        named_links={link for link in (manual_raw.completion_claim, payload.get("planned_session_id")) if link},
        matched_link=manual_act.planned_session_id,
        recording_link=activity.planned_session_id,
        report_minutes=manual_act.duration_minutes,
        recording_minutes=activity.duration_minutes,
        recording_clock_minutes=swim_clock(activity, device_raw),
        clock_overlap_only=clock_only,
        report_title=manual_act.title,
        recording_title=activity.title,
        type_key=(device_payload.get("activityType") or {}).get("typeKey"),
    ) is None


def _another_recording_fits(
    db: Session, activity: ActivityResult, manual_act: ActivityResult, manual_raw: RawActivity, *, zone: tzinfo
) -> bool:
    """Whether a second recording of the sport on a time-less report's day corroborates
    it as well as ``activity`` does — when two could both be it, neither retires it."""
    day = athlete_day(manual_act.started_at, zone)
    others = db.execute(
        select(ActivityResult, RawActivity)
        .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        .where(
            RawActivity.provider == "garmin",
            ActivityResult.sport_type == activity.sport_type,
            ActivityResult.id != activity.id,
            ActivityResult.started_at >= manual_act.started_at - timedelta(days=1),
            ActivityResult.started_at <= manual_act.started_at + timedelta(days=1),
        )
    ).all()
    return any(
        athlete_day(other.started_at, zone) == day
        and _is_its_session(other, other_raw, manual_act, manual_raw, timed=False)
        for other, other_raw in others
    )


def _unreached_may_fit(activity: ActivityResult, manual_act: ActivityResult, *, unreached: dict, zone: tzinfo) -> bool:
    """Whether the pass holds a recording of ``activity``'s sport on a time-less report's day
    that it has not transformed yet: one that may fit the report as well, and that
    :func:`_another_recording_fits` cannot judge before it has a result."""
    return (athlete_day(manual_act.started_at, zone), activity.sport_type) in unreached.values()
