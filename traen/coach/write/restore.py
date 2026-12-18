"""``revert``: one session's earlier revision restored as a new one (``plan_revert``'s session form;
the path's rules: ``traen.coach.write``). The module is ``restore``, so the package's ``revert`` is
only ever the function."""

from __future__ import annotations

from pydantic import BaseModel, ValidationError
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from traen.coach import past_guard
from traen.coach.derived import baseline, derive_intensity_into
from traen.coach.write.revisions import (
    ensure_week,
    next_ordinal,
    session_content_of,
    upsert_session,
)
from traen.coach.write.txn import (
    AnchorReader,
    ExecutedReader,
    PlanWriteError,
    Stamp,
    guard_past_or_done,
    lock_weeks,
    reason_links,
    refuse_unstorable_reason,
    write_anchors,
    write_txn,
)
from traen.coach.write.validate import derive_duration_checked, refuse_not_finite, refuse_structure_in_prose
from traen.db.coach_models import PlanRevision, new_write_id
from traen.db.scoped import get_plan_session
from traen.db.session import session_scope
from traen.plan.file_io import pydantic_error_message
from traen.plan.revision import NEW, session_token_for
from traen.plan.schema import PlannedSession
from traen.plan.session_row import CONTENT_FIELDS, revision_content
from traen.plan.validation import (
    require_fuelling_structured,
    require_intensity_targets_valid,
    require_strength_duration_realistic,
    require_test_protocol_markers,
)


class PutResult(BaseModel):
    entity_ids: list[str]
    #: The ISO week the restored session landed in.
    iso_week: str | None = None
    #: The written object's token AFTER this write — hand it straight to the next
    #: write of the same object instead of re-reading. A delete returns ``new``,
    #: which is the honest answer: the object is gone and its id is free again.
    base_revision: str = NEW
    #: False when the submission matched what was already stored: no row changed,
    #: no revision advanced, and ``base_revision`` is the one
    #: that came in. A no-op write is a success, and saying so is what stops a
    #: caller reading "written" into a call that wrote nothing.
    changed: bool = True
    #: The id stamped on every revision this write cut; None when it changed nothing.
    write_id: str | None = None
    #: The class name of the error the athlete's anchor read raised, when it raised
    #: (session stimulus W3e). The write LANDED, every run, bike and swim session
    #: derived as if no anchor were usable: percent and zone bouts from the
    #: prescription, distance and offset bouts on their authored minutes. Distinct
    #: from an anchor that is merely missing, which is no failure. ``None`` when the
    #: read worked or the write read no anchors.
    anchor_read_failed: str | None = None


def revert(
    engine: Engine,
    entity_id: str,
    *,
    to_revision: int,
    author: str,
    reason: str,
    read_anchors: AnchorReader,
    read_executed: ExecutedReader,
) -> PutResult:
    """Re-apply a session's prior revision as a NEW revision — never destructive
    (``plan_revert``).

    Held to the past/done guard like any session write (``read_executed`` as on
    ``put_sessions``), with no override, and run again under the week locks: it may not
    change a session dated before today, or one that already has its matched activity, nor
    restore one onto a day before today. It restores the revision's stored ``(iso_week,
    day)`` verbatim, and when that week's container row is gone it creates it rather than
    refusing. It does not restore the revision's ordinal: the session keeps its place when
    it is in that week, and otherwise joins the week at its end, so no other session changes
    place and no two share an ordinal (a place is no part of an activity's link, which names
    the session by its id).

    The restored session is validated as ``put_sessions`` validates what it writes: the four
    submission guards, its duration and effective intensity derived again, and
    ``STRUCTURE_IN_PROSE`` (:func:`refuse_structure_in_prose`), each refusing; nothing else
    in the plan and no season row is read (plan-store package 5).

    A session id the caller's ``reason`` names must be this athlete's (:func:`reason_links`),
    checked before the suffix is appended; the revisions it cuts carry one write id.

    Takes no ``base_revision``: the content comes from the session's OWN history,
    not from a document a caller read and edited, so there is no stale copy to
    guard — "restore r3" means r3 whatever landed since. It still takes the
    week write locks (:func:`lock_weeks`, a bounded wait), so it cannot interleave with a
    concurrent put, in the write transaction (:func:`write_txn`): a restore that recreates a
    removed session another restore recreated first is a conflict.

    ``engine`` is an adapter-owned coach-store engine (never built/disposed here)."""
    refuse_unstorable_reason(reason, verb="plan_revert")
    with session_scope(engine) as s:
        rev = s.execute(
            select(PlanRevision).where(
                PlanRevision.entity_kind == "session",
                PlanRevision.entity_id == entity_id,
                PlanRevision.revision == to_revision,
            )
        ).scalars().first()
        if rev is None or rev.content is None:
            raise PlanWriteError(f"no revision {to_revision} recorded for session {entity_id}")
        content = revision_content(rev.content)
        links = reason_links(s, reason, verb="plan_revert")

    reason = f"{reason} (revert to r{to_revision})"
    where = f"plan_revert session:{entity_id}"
    try:  # an old revision against today's schema, refused as the whole-write undo refuses it
        model = PlannedSession.model_validate({k: v for k, v in content.items() if k not in ("iso_week", "ordinal")})
    except ValidationError as exc:
        raise PlanWriteError(pydantic_error_message(where, exc)) from exc
    try:
        require_test_protocol_markers([model], scope=f"revert session:{entity_id}")
        require_fuelling_structured([model], scope=f"revert session:{entity_id}")
        require_strength_duration_realistic([model], scope=f"revert session:{entity_id}")
        require_intensity_targets_valid([model], scope=f"revert session:{entity_id}")
    except ValueError as exc:
        raise PlanWriteError(str(exc)) from exc
    target_week = content["iso_week"]
    refuse_not_finite(model, where=where)
    anchor_read = write_anchors(read_anchors, [model])
    anchors = anchor_read.on(past_guard.content_date(content))  # the set of the day it comes back to
    derive_duration_checked(model, content.get("prescription"), anchors, where=where)
    derive_intensity_into(model, content.get("prescription"), anchors)
    restored = {field: content[field] for field in CONTENT_FIELDS}

    def guard_restore(s: Session) -> frozenset[str]:
        """The past/done guard over the restore, against the session as ``s`` reads it now: refused,
        or the record (the session, when the restore leaves it as authored and it is past or done)."""
        existing = get_plan_session(s, entity_id)
        stored = baseline(session_content_of(existing), anchors) if existing is not None else None
        # The revision's ordinal is not restored: it is a place, not something authored, and
        # another session may hold it by now. The session keeps its place in the week, or joins
        # it at its end. No touch: the session exists, and the restore leaves it as authored.
        touch = past_guard.touch(entity_id, stored, restored)
        kept = {entity_id: past_guard.content_date(stored)} if touch is None else None
        return guard_past_or_done([touch], verb="plan_revert", s=s, read_executed=read_executed, allow=False,
                                  kept=kept)

    with session_scope(engine) as s:
        guard_restore(s)  # a first pass, before any lock: it refuses early

    refuse_structure_in_prose({target_week: [model]})

    # A container week that is gone is created with the write, not refused: the session is the
    # entity being restored, and the week only holds it.
    with write_txn(engine, conflict=(
        f"CONFLICT: another write to session {entity_id} or its week landed first, so nothing was written. "
        f"Re-read it with plan_history('{entity_id}') and call plan_revert again if the restore is still wanted."
    )) as s:
        stamp = Stamp(author=author, reason=reason, write_id=new_write_id(), reason_links=links)
        lock_weeks(s, [target_week], [model.id])
        # Again under the locks, on the session as it stands now: it may have been matched to an
        # activity, or changed by another write, since the first pass.
        record = guard_restore(s)
        ensure_week(s, target_week, stamp=stamp)
        live = get_plan_session(s, model.id)
        ordinal = live.ordinal if live is not None and live.iso_week == target_week else next_ordinal(
            s, target_week, {},
        )
        sess_content = {**restored, "ordinal": ordinal}
        changed = upsert_session(s, model.id, sess_content, stamp, anchors=anchors,
                                  prediction=anchor_read.prediction(model, past_guard.content_date(content)),
                                  record=model.id in record)
        written = session_token_for(s, model.id)
    return PutResult(
        entity_ids=[model.id], iso_week=target_week, base_revision=written, changed=changed,
        write_id=stamp.write_id if changed else None, anchor_read_failed=anchor_read.failed,
    )
