"""The rows a session write cuts (the path's rules: ``traen.coach.write``).

The content shapes of a session and a week, the container week a write lands in, a session's
place at the end of its week, and the ``plan_revisions`` row every change records: a session
upserted (a derived-only change cuts none), a removal tombstoned.
"""

from __future__ import annotations

import copy
from typing import Callable

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from traen.analytics.prediction.record import same_inputs
from traen.coach.derived import WriteAnchors, baseline
from traen.coach.write.txn import Stamp
from traen.db.coach import next_plan_revision
from traen.db.coach_models import PlanRevision, PlanSession, PlanWeek
from traen.db.scoped import get_plan_session, lock_week
from traen.plan.drift import TOMBSTONE_SUFFIX
from traen.plan.schema import PlannedSession
from traen.plan.session_change import change_kind
from traen.plan.session_row import CONTENT_FIELDS, session_of
from traen.timezone import utc_stamp

#: The week row's authored columns beside ``iso_week``, in revision-content order — the
#: content of the bare week a session write creates (``ensure_week``).
WEEK_FIELDS = ("notes", "structure", "readiness_rules", "rule_outcomes")


def week_content(iso_week: str, fields: dict) -> dict:
    """A week revision's content: ``iso_week`` plus every authored column."""
    return {"iso_week": iso_week, **{field: fields.get(field) for field in WEEK_FIELDS}}


def ensure_week(s: Session, iso_week: str, *, stamp: Stamp) -> bool:
    """The container week a session write lands in, created when it has none, then locked.
    Returns whether this write created it.

    A week is a container (the session's composite foreign key, the write lock, the
    loader's grouping): a session write creates a bare one — no notes, structure or rules
    — with its first revision, rather than being refused. ``ON CONFLICT DO NOTHING``
    makes a concurrent writer's creation of the same week a container to share, not a
    conflict; only the writer whose row landed records the revision."""
    if lock_week(s, iso_week) is not None:
        return False
    revision = next_plan_revision(s, "week", iso_week)
    created = s.execute(
        pg_insert(PlanWeek)
        .values(iso_week=iso_week, revision=revision, updated_at=utc_stamp())
        .on_conflict_do_nothing()
        .returning(PlanWeek.iso_week)
    ).scalar_one_or_none()
    if created is not None:
        plan_rev(s, "week", iso_week, revision, week_content(iso_week, {}), stamp)
    lock_week(s, iso_week)
    return created is not None


def plan_rev(
    s: Session, kind: str, entity_id: str, revision: int, content: dict | None, stamp: Stamp,
    *, reason: str | None = None, prediction: dict | None = None,
) -> None:
    """One ``plan_revisions`` row, stamped with its write; the governance columns keep their
    defaults. ``reason`` overrides the stamp's (a removal's suffixed reason)."""
    s.add(
        PlanRevision(
            entity_kind=kind, entity_id=entity_id, revision=revision, content=content, author=stamp.author,
            reason=stamp.reason if reason is None else reason, prediction=prediction, ts=utc_stamp(),
            write_id=stamp.write_id, reason_links=stamp.reason_links, reverts_write_id=stamp.reverts_write_id,
        )
    )


def session_content(iso_week: str, ordinal: int, model: PlannedSession, raw_prescription: dict) -> dict:
    return {
        "iso_week": iso_week,
        "ordinal": ordinal,
        "day": model.day,
        "sport": model.sport,
        "title": model.title,
        "purpose": model.purpose,
        "export_to_garmin": model.export_to_garmin,
        "export_zwo": model.export_zwo,
        "prescription": raw_prescription,
    }


def upsert_session(
    s: Session, session_id: str, content: dict, stamp: Stamp, *,
    record: bool, anchors: WriteAnchors | None = None, prediction: Callable[[], dict | None] | None = None,
) -> bool:
    """Insert/update one session row + its revision. Returns True when it changed.

    ``anchors`` are the write's one anchor read, when it derived ``content`` against
    them. The stored row is compared AS THIS WRITE WOULD STORE IT (``session_change.change_kind``
    against ``derived.baseline``): a difference in derived values alone is not a change
    (the owner's ruling of 2026-10-02), so no revision is cut, the row's ``revision`` is
    untouched (a caller's token stays valid) and False is returned, so no push. The row then
    takes the refreshed derived values in place, unless ``record``: a session the past/done
    guard names as the record (``past_guard.Verdict.record``) keeps the values it holds, so
    the write stores nothing for it (``traen.coach.past_guard``). ``record`` has no default:
    every writer states it, from its own guard's verdict, so none can leave the rule out.

    ``prediction`` issues the session's prediction record (session stimulus W2c), called
    only when a revision is cut that creates the session or changes what that prediction record
    is computed from (``prediction.record.same_inputs``, against the baseline). Any other revision
    (an ordinal shift, a new title) carries the prediction record in force forward instead: the same
    stored value, neither edited nor recomputed, or nothing when the session has none (the
    owner's D1, 2026-10-03). A derived-only or unchanged write cuts no revision, so it
    issues and carries nothing.
    """
    row = get_plan_session(s, session_id)
    rev_content = {"id": session_id, **content}
    if row is None:
        # A tombstoned id coming back (revert, a put with the same id) must
        # CONTINUE its history — max(plan_revisions)+1, never a fresh 1.
        revision = next_plan_revision(s, "session", session_id)
        s.add(PlanSession(id=session_id, revision=revision, updated_at=utc_stamp(), **content))
        plan_rev(s, "session", session_id, revision, rev_content, stamp,
                  prediction=prediction() if prediction is not None else None)
        return True
    current = {field: getattr(row, field) for field in CONTENT_FIELDS}
    if current == content:
        return False
    like = baseline({"id": session_id, **current}, anchors)
    if change_kind(current, content, like) == "derived":
        if record:
            return False
        for field, value in content.items():
            if current[field] != value:
                setattr(row, field, copy.deepcopy(value))  # a new object, so the JSON column is flushed
        return False
    if same_inputs(like, content):
        prediction_record = latest_revision_prediction(s, session_id)
    else:
        prediction_record = prediction() if prediction is not None else None
    for field, value in content.items():
        setattr(row, field, value)
    row.revision += 1
    row.updated_at = utc_stamp()
    plan_rev(s, "session", session_id, row.revision, rev_content, stamp, prediction=prediction_record)
    return True


def latest_revision_prediction(s: Session, session_id: str) -> dict | None:
    """The prediction record on the session's latest revision, as stored: what a revision
    with the same prediction input carries forward (None when it has none)."""
    return s.execute(
        select(PlanRevision.prediction)
        .where(PlanRevision.entity_kind == "session", PlanRevision.entity_id == session_id)
        .order_by(PlanRevision.revision.desc())
        .limit(1)
    ).scalar()


def tombstone_session(s: Session, row: PlanSession, stamp: Stamp) -> None:
    plan_rev(s, "session", row.id, row.revision + 1, session_content_of(row), stamp,
             reason=f"{stamp.reason} {TOMBSTONE_SUFFIX}")
    s.delete(row)


def session_content_of(row: PlanSession) -> dict:
    """A row's revision content (``plan.session_row.session_of``, placed): what a revision of it
    holds, and what the write path and the draft overlay compare a write with."""
    return session_of(row, placed=True)


def next_ordinal(s: Session, iso_week: str, appended: dict[str, int]) -> int:
    """The next free ordinal at the end of ``iso_week``: a session lands AFTER every one
    on record, so ordinals stay unique and no other session of the week changes place. (A
    place is no part of an activity's link, which names the session by its own id:
    ``traen.plan.match_source``.)"""
    if iso_week not in appended:
        top = s.execute(select(func.max(PlanSession.ordinal)).where(PlanSession.iso_week == iso_week)).scalar()
        appended[iso_week] = 0 if top is None else top + 1
    ordinal = appended[iso_week]
    appended[iso_week] = ordinal + 1
    return ordinal
