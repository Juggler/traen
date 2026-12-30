"""The post-session record and the kept set log follow the row the athlete's session lives on.

A record is keyed on ``raw_activity_id``. When a device recording supersedes a self-report, the record
moves or merges onto the recording (:func:`repoint_session_reports`, which :mod:`traen.sync.supersede`
calls). When a recording arrives for a planned session an un-tick left a detached report and a kept set
log for, its first transform picks them up (:func:`pick_up_detached_report`, which
``SyncService._transform_raw`` calls). Nothing here deletes a record.
"""

from __future__ import annotations

from datetime import tzinfo

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.db.errors import loggable_traceback, safe_text
from traen.db.models import ActivityResult, RawActivity
from traen.plan.match_source import prescribed_sessions_in
from traen.sync.strength_capture import apply_strength_capture
from traen.sync.supersession import is_the_planned_session
from traen.sync.transform import swim_clock
from traen.timezone import athlete_day

logger = structlog.get_logger(__name__)

#: A post-session record's content — what a merge carries. ``source`` (who entered a
#: record) is never part of it: the surviving record keeps its own (G2).
_RECORD_FIELDS = (
    "session_rpe", "feel", "notes", "carbs_g", "fluid_ml", "sodium_mg", "gi_severity", "gi_note",
    "fuelling_note",
)
#: Its answers about the session's hardest part (D308): one account of one effort, so a merge
#: carries them together, the label's record first.
_HARDEST_PART = ("effort_label", "fresh", "minutes_in_reserve")


def repoint_session_reports(db: Session, activity: ActivityResult, superseded_raws: list[RawActivity]) -> bool:
    """Put the athlete's post-session record on the raw that survives supersession, and
    say whether that raw holds one now.

    A record is keyed on ``raw_activity_id``. When a device sync supersedes a
    self-report the manual raw survives but stops producing a result, so a record left
    on it vanishes from every read: ``activity_detail``, ``list_interactions`` and the
    week review all join a record through a live result. The athlete's own words are
    not device data and are never superseded by it (device precedence is about
    measurements, not about what somebody said), so:

    - with no record on the device raw, the newest superseded record MOVES onto it,
      and any other superseded record merges into that one;
    - with one already there — the athlete filled both — they MERGE field by field
      (:func:`_merge_records`). The manual one used to be left on its own raw, which no
      read reaches (the pipeline bug hunt's BH-12).

    Nothing is deleted: a record merged FROM stays on its own raw as it was written.
    The surviving record keeps the stamp of the athlete's latest write, never the
    sync's, because ``list_interactions`` reads records by when they were written and
    a re-point is not the athlete saying anything new.

    The records are locked and written here, under the recording's raw and its week, before
    ``supersede_overlapping_manual`` (:mod:`traen.sync.supersede`) flags the raws (the lock order:
    ``traen.db.locks``).
    """
    from sqlalchemy.orm.attributes import flag_modified

    from traen.db.session_report_models import SessionReport

    # Read under the rows' locks: a merge reads both records before it writes one, and
    # a dashboard autosave on the device key between the two would otherwise be
    # overwritten with the values read before it. The locked read is also the first
    # load of these records in a transform's session (nothing else on the path loads a
    # record entity), so what it returns is the committed row it waited for.
    on_device = db.execute(
        select(SessionReport)
        .where(SessionReport.raw_activity_id == activity.raw_activity_id)
        .with_for_update()
    ).scalar_one_or_none()
    ids = [raw.id for raw in superseded_raws]
    superseded = (
        list(
            db.execute(
                select(SessionReport)
                .where(SessionReport.raw_activity_id.in_(ids))
                .order_by(SessionReport.updated_at.desc(), SessionReport.id.desc())
                .with_for_update()
            ).scalars()
        )
        if ids
        else []
    )
    if not superseded:
        return on_device is not None
    if on_device is None:
        on_device, *others = superseded
        stamp = on_device.updated_at
        on_device.raw_activity_id = activity.raw_activity_id
        # The UPDATE would otherwise take `onupdate=now()`: the move is not a write.
        on_device.updated_at = stamp
        flag_modified(on_device, "updated_at")
    else:
        others = superseded
    if others:
        _merge_records(on_device, others)
    db.flush()
    logger.info(
        "put the post-session record of superseded manual raw(s) %s on synced activity %s",
        ", ".join(raw.provider_activity_id for raw in superseded_raws),
        activity.raw_activity_id,
    )
    return True


def _merge_records(target, sources: list) -> None:
    """Fold ``sources`` into ``target`` field by field, the latest write winning.

    A record says only when it was last written (``updated_at``), so each field takes
    the value of the most recently written record that HOLDS one: an empty field is
    not read as a clear — on a record nobody filled in, it is merely unfilled — and a
    value is never lost to an empty field. The answers about the hardest part move as one
    (``_HARDEST_PART``): one record's label beside another's reserve is an effort nobody
    described. A tie goes to ``target``, the record already on the device raw. The merged
    record carries the latest writer and its stamp, and the latest moment any of them was given words (``words_at``).
    """
    from sqlalchemy.orm.attributes import flag_modified

    records = [target, *sources]

    def written(record) -> tuple:
        return (record.updated_at, record is target)

    for name in _RECORD_FIELDS:
        holders = [r for r in records if getattr(r, name) is not None]
        if holders:
            setattr(target, name, getattr(max(holders, key=written), name))
    said = [r for r in records if any(getattr(r, name) is not None for name in _HARDEST_PART)]
    if said:
        source = max(said, key=lambda r: (r.effort_label is not None, *written(r)))
        for name, answer in {name: getattr(source, name) for name in _HARDEST_PART}.items():
            setattr(target, name, answer)
    latest = max(records, key=written)
    target.updated_by = latest.updated_by or target.updated_by
    target.updated_at = latest.updated_at
    flag_modified(target, "updated_at")
    target.words_at = max((r.words_at for r in records if r.words_at is not None), default=None)


def pick_up_detached_report(db: Session, activity: ActivityResult, raw: RawActivity, *, zone: tzinfo) -> None:
    """Give a recording arriving for a planned session the report an un-tick left detached.

    What supersession would have moved onto it, had the athlete not un-ticked first (OD-8):
    the newest detached report of the session, as a re-tick would bring back, stamp and
    writer kept, if and only if nothing speaks for this recording yet. A record already on
    it (just moved here from a self-report it superseded) is never overwritten and never
    merged, and neither are words carried from one, which are that session's account.

    **Only a recording the rule would take for the session** (:mod:`traen.sync.supersession`,
    as it judges a tick, on the plan's minutes): the matcher links a commute on a ride's day
    on the calendar alone, and a report on it would wear the ride's words (BH-04). The rule's
    "two recordings fit" is not asked: it keeps a self-report because a wrong retirement loses
    a session, and a report on the other ride of that day loses nothing and can be corrected.

    **Only on a recording's first transform.** A retransform is a replay, and moves no report.

    **The kept set log comes along under the same gates, and on its own terms** (WORKLOG D23,
    :func:`_take_kept_sets`): the report's early returns are the report's, because sets say nothing a
    record or a carried word says. The sets only, so no word and no stale plan link ride along.

    Enrichment, like the plan match it follows: a failure costs this and never the activity. What
    the transform has pending (supersession's mark on the recording) is flushed first, outside the
    try, so its failure is the transform's, as :func:`traen.sync.plan_match.match_and_score_adherence`
    says. Its locks (the kept row, under the recording's raw and its week) follow ``traen.db.locks``.
    """
    if not activity.planned_session_id:
        return
    db.flush()
    try:
        with db.begin_nested():
            _attach_waiting_report(db, activity, raw, zone)
    except Exception as exc:
        logger.warning(
            "could not look for what an un-tick left for activity %s; left as it was",
            raw.provider_activity_id,
            error=safe_text(exc),
            exc_info=loggable_traceback(exc),
        )


def _attach_waiting_report(db: Session, activity: ActivityResult, raw: RawActivity, zone: tzinfo) -> None:
    """:func:`pick_up_detached_report`, whose docstring is the rule. Two reads of the waiting
    sessions when none waits, which is nearly always; the plan only when one does."""
    from traen.db.scoped import detached_sessions, withdrawn_log_sessions

    waiting = detached_sessions(db) | withdrawn_log_sessions(db)
    if not waiting:
        return
    link = activity.planned_session_id
    if link not in waiting:
        return
    planned = next(
        (s for s in prescribed_sessions_in(db, athlete_day(activity.started_at, zone)) if s["id"] == link),
        None,
    )
    if planned is None:
        return
    if not is_the_planned_session(
        sport=activity.sport_type,
        planned_minutes=planned["duration_minutes"],
        planned_title=planned["title"],
        minutes=activity.duration_minutes,
        clock_minutes=swim_clock(activity, raw),
        title=activity.title,
        type_key=((raw.raw_data or {}).get("activityType") or {}).get("typeKey"),
    ):
        return
    _take_detached_report(db, activity, raw, link)
    _take_kept_sets(db, activity, raw, link)


def _take_detached_report(db: Session, activity: ActivityResult, raw: RawActivity, session_id: str) -> None:
    """The report half of the pick-up: only while nothing speaks for this recording yet."""
    from traen.db.scoped import newest_detached_report
    from traen.db.session_report_models import SessionReport
    from traen.sync.manual import carried_fields

    attached = db.execute(
        select(SessionReport.id).where(SessionReport.raw_activity_id == activity.raw_activity_id)
    ).first()
    if attached is not None or carried_fields(activity, raw, frozenset({"session_rpe", "feel", "notes"})):
        return
    report = newest_detached_report(db, session_id)
    if report is None:
        return
    report.attach(activity.raw_activity_id)
    db.flush()
    logger.info(
        "put the detached post-session record of planned session %s on synced activity %s",
        session_id,
        raw.provider_activity_id,
    )


def _take_kept_sets(db: Session, activity: ActivityResult, raw: RawActivity, session_id: str) -> None:
    """The set-log half of the pick-up: the newest kept log of the session, if it fits the plan and this
    recording holds no sets of its own. One that holds some has them from a self-report it superseded, which
    is this session's account.

    The row names the recording, which is what a retransform finds it by
    (:func:`traen.sync.strength_capture.restore_superseded_strength_capture`)."""
    from traen.db.scoped import newest_withdrawn_log
    from traen.sync.manual import find_plan_session, kept_log_that_fits

    if activity.strength_sets:
        return
    kept = newest_withdrawn_log(db, session_id)
    if kept is None:
        return
    found = find_plan_session(db, session_id)
    log = kept_log_that_fits(kept, found[1]) if found is not None else None
    if log is None:
        return
    apply_strength_capture(
        activity, {"strength_sets": [s.model_dump(mode="json") for s in log.strength_sets]}, words=False
    )
    kept.restored_to = raw.provider_activity_id
    kept.restored_at = func.now()
    db.flush()
    logger.info(
        "put the kept set log of planned session %s on synced activity %s",
        session_id,
        raw.provider_activity_id,
    )
