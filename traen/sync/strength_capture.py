"""The strength capture: what the athlete entered, and the watch never measured, carried onto the
device result that superseded their self-report, and carried again on every retransform of it.

The device keeps its duration, heart rate and load; the set log rides along, and so do the athlete's
RPE, feel and notes while no post-session record speaks for the recording (:func:`apply_strength_capture`).
The supersession step (:mod:`traen.sync.supersede`) and the pick-up of a kept log
(:mod:`traen.sync.session_reports`) apply it once; :func:`restore_superseded_strength_capture` applies it
again on each transform of the recording, from the sources that keep it.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.models import ActivityResult, RawActivity
from traen.enums import SportType


def apply_strength_capture(activity: ActivityResult, payload: dict, *, words: bool = True) -> None:
    """Carry what the athlete entered, and the watch never measured, onto one device result.

    Device duration, heart rate and load remain authoritative. The watch cannot
    replace a set log — reps and load per set — so the strength sets survive the
    collision instead of keeping a second activity row and double-counting load.

    ``words`` says whether the athlete's RPE, feel and notes ride along too, and it is
    False whenever the device raw holds a post-session record (re-pointed onto it at
    supersession, or written on the device key before). The record is then the one
    place the athlete's account lives: a copy in these columns went stale — a
    correction on the device key never reached it — and once the athlete cleared the
    record, the resolution chain read the withdrawn rating back off the column, on every
    retransform (the pipeline bug hunt's BH-11). With no record anywhere (an import, a
    direct log) the columns are still the only home those words have, so they are
    carried, for every sport: the sport gate applies to the set log only.
    """
    from traen.transformers.manual import normalize_feel

    strength_sets = payload.get("strength_sets")
    if activity.sport_type == SportType.STRENGTH and strength_sets and not activity.strength_sets:
        activity.strength_sets = strength_sets
    if words:
        if activity.rpe is None:
            activity.rpe = payload.get("rpe")
        # `workout_rpe` is the DEVICE's own CR10 x 10 copy — never the athlete's
        # 1-10 value, which every reader would take as a tenth of what they said.
        if activity.feel is None:
            activity.feel = normalize_feel(payload.get("feel"))
        if not activity.athlete_notes:
            activity.athlete_notes = payload.get("notes")
    if not activity.planned_session_id and payload.get("planned_session_id"):
        activity.planned_session_id = str(payload["planned_session_id"])


def restore_superseded_strength_capture(db: Session, activity: ActivityResult, garmin_key: str) -> None:
    """Reapply capture after a Garmin retransform.

    The superseded manual raw is the durable source, so rebuilding the Garmin result
    cannot silently erase the carried-forward set log. The same rule as at
    supersession decides what rides along: the set log always, the athlete's RPE, feel
    and notes only while no post-session record on the device raw holds them
    (:func:`apply_strength_capture`) — a retransform must not bring back a rating the
    record corrected or cleared.

    **A kept log this recording took (** :func:`traen.sync.session_reports._take_kept_sets` **) is
    re-applied the same way**, sets only: nothing else holds them. Read here, moved nowhere: a replay
    takes nothing new. **It goes on first** (F66),
    because it went on first: the recording took it on its first transform, and a self-report superseded later
    found sets there and left its own off (:func:`apply_strength_capture` fills only an empty set log). Read
    after the superseded raws, a replay put that later self-report's sets on instead, and the sets flipped once
    on the next retransform. A superseded raw's sets still fill a recording that took no kept log, and its words
    ride along as before.
    """
    from traen.db.scoped import withdrawn_log_restored_to
    from traen.db.session_report_models import SessionReport

    raws = (
        db.execute(
            select(RawActivity)
            .where(
                RawActivity.provider == "manual",
                RawActivity.superseded_by == garmin_key,
            )
            .order_by(RawActivity.ingested_at.desc(), RawActivity.id.desc())
        )
        .scalars()
        .all()
    )
    if activity.sport_type == SportType.STRENGTH and not activity.strength_sets:
        kept = withdrawn_log_restored_to(db, garmin_key)
        if kept is not None:
            apply_strength_capture(
                activity, {"strength_sets": (kept.raw_data or {}).get("strength_sets")}, words=False
            )
    source = next(
        (raw.raw_data or {} for raw in raws if (raw.raw_data or {}).get("strength_sets")),
        raws[0].raw_data or {} if raws else None,
    )
    if source is not None:
        recorded = db.execute(
            select(SessionReport.id).where(SessionReport.raw_activity_id == activity.raw_activity_id)
        ).first()
        apply_strength_capture(activity, source, words=recorded is None)
