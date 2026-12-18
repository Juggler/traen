"""``undo_write``: every session change one write made, inverted as a write of its own
(``plan_revert``'s ``write_id`` form; the path's rules: ``traen.coach.write``).

The inverse of each change, whether the undo goes ahead (:func:`_settle`), each session's place,
and the undo as its steps: a first pass outside the locks that validates and derives the restored
sessions, chooses their places and runs the past/done guard, then one transaction that takes the
week locks, checks again what must hold at the write, and removes and restores.
"""

from __future__ import annotations

import copy
import datetime as dt
from collections.abc import Iterable, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from traen.coach import past_guard
from traen.coach.derived import baseline, derive_intensity_into
from traen.coach.undo_chain import undo_in_force
from traen.coach.write.revisions import (
    ensure_week,
    next_ordinal,
    session_content_of,
    tombstone_session,
    upsert_session,
)
from traen.coach.write.txn import (
    AnchorRead,
    AnchorReader,
    ExecutedReader,
    PlanWriteConflict,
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
from traen.db.coach_models import WRITE_ID, PlanRevision, PlanSession, new_write_id
from traen.db.scoped import get_plan_session
from traen.db.session import session_scope
from traen.plan.dates import session_date
from traen.plan.drift import is_removal, marked_removed, same_session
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


class UndoneSession(BaseModel):
    """What an undo of a whole write did to one session of that write."""

    session_id: str
    #: Where the session is now; for a removal, the date it was on.
    date: dt.date
    #: ``restored`` (back to its revision before the write) | ``removed`` (the write created
    #: it) | ``recreated`` (the write removed it; it is back as its last state) | ``unchanged``
    #: (the restore differed from the stored row in derived values only, so no revision).
    status: Literal["restored", "removed", "recreated", "unchanged"]
    #: Its token after the undo; ``new`` for a removal.
    base_revision: str
    #: True when the session could not go back to its place in its week and joined the week at its
    #: end instead (:func:`_choose_places`); left out otherwise.
    at_week_end: bool | None = None


class UndoResult(BaseModel):
    """One undo of a whole write (:func:`undo_write`)."""

    #: The write undone.
    undid: str
    #: The undo's own write id when it changed something; on a repeat (``changed`` false)
    #: the undo already in force; None when it changed nothing for another reason.
    write_id: str | None = None
    changed: bool
    #: Per session of the undone write, in the order that write cut them; empty on a repeat.
    sessions: list[UndoneSession] = Field(default_factory=list)
    #: As on :class:`PutResult`: the anchor read raised, and the undo still landed.
    anchor_read_failed: str | None = None


def _undoing_writes(s: Session, write_id: str) -> list[str]:
    """The writes that undid ``write_id`` (their rows carry ``reverts_write_id = write_id``),
    oldest first. A write can have more than one over time: undone, the undo undone, undone again."""
    first_row = func.min(PlanRevision.id)
    return [
        undo for undo, _first in s.execute(
            select(PlanRevision.write_id, first_row)
            .where(PlanRevision.reverts_write_id == write_id)
            .group_by(PlanRevision.write_id).order_by(first_row)
        ).all()
    ]


def _undo_in_force(s: Session, write_id: str) -> str | None:
    """The undo of ``write_id`` in force, or None (``traen.coach.undo_chain``, the item undo's rule
    too): undone when SOME write U carries ``reverts_write_id = write_id`` and U is not itself
    undone; the newest such U is the one named. The session trail sets no depth cap."""
    return undo_in_force(write_id, lambda write: _undoing_writes(s, write))


def _prior_revision(s: Session, session_id: str, revision: int) -> PlanRevision | None:
    """The session's revision just before ``revision``, or None when it has none."""
    return s.execute(
        select(PlanRevision)
        .where(PlanRevision.entity_kind == "session", PlanRevision.entity_id == session_id,
               PlanRevision.revision < revision)
        .order_by(PlanRevision.revision.desc()).limit(1)
    ).scalars().first()


def _is_removal(s: Session, revision: PlanRevision) -> bool:
    """``drift.is_removal``, reading the revision before ``revision`` only when its reason is
    marked."""
    return marked_removed(revision) and is_removal(
        revision, _prior_revision(s, revision.entity_id, revision.revision))


class _Inverse(BaseModel):
    """One session of the undone write on its way back."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    session_id: str
    #: The write's own revision of the session, its content and whether it was a removal: what the
    #: write left.
    write_revision: int
    write_content: dict
    write_removed: bool
    #: The revision before the write's, which the session goes back to, and its content (None: the
    #: write created the session, so the undo removes it).
    from_revision: int | None = None
    content: dict | None = None
    model: PlannedSession | None = None
    #: Where it goes: its week and ordinal (``_APPENDED + n``: the end of the week), and whether it
    #: had to join the week's end instead of its place before the write.
    place: tuple[str, int] | None = None
    at_week_end: bool = False


def _inverses(s: Session, rows: Sequence[PlanRevision]) -> list[_Inverse]:
    """What each session of the write goes back to: the revision before the write's own revision
    of it; when there is none, or that one is a removal, the write created the session and the undo
    removes it. A write's rows never change, so this holds outside the locks."""
    out: list[_Inverse] = []
    for row in rows:
        prior = _prior_revision(s, row.entity_id, row.revision)
        created = prior is None or _is_removal(s, prior)
        out.append(_Inverse(
            session_id=row.entity_id, write_revision=row.revision,
            write_content=copy.deepcopy(revision_content(row.content)), write_removed=_is_removal(s, row),
            from_revision=None if created else prior.revision,
            content=None if created else copy.deepcopy(revision_content(prior.content)),
        ))
    return out


def _live_sessions(s: Session, ids: Iterable[str]) -> dict[str, dict]:
    """The live sessions among ``ids``, revision-shaped, by id."""
    return {
        row.id: session_content_of(row)
        for row in s.execute(select(PlanSession).where(PlanSession.id.in_(list(ids)))).scalars()
    }


def _changed_since(inverses: Sequence[_Inverse], live: dict[str, dict]) -> list[_Inverse]:
    """The sessions of the write no longer as the write left it: live with the same content as the
    write's revision of it (``drift.same_session``), or gone where the write removed it. Changed and
    changed back is not a change."""
    return [
        inv for inv in inverses
        if not (live.get(inv.session_id) is None if inv.write_removed
                else same_session(inv.write_content, live.get(inv.session_id)))
    ]


def _settle(s: Session, inverses: Sequence[_Inverse], live: dict[str, dict], write_id: str, *, verb: str) -> str | None:
    """Whether the undo goes ahead, in the orchestrator's order (2026-11-19, the alignment amended):
    every session as the write left it, an ordinary undo, whatever was undone before (None); else,
    when the write is undone (:func:`_undo_in_force`), the undo in force, for a ``changed`` false
    answer; else the "changed since" refusal (:func:`_refuse_changed_since`)."""
    changed = _changed_since(inverses, live)
    if not changed:
        return None
    in_force = _undo_in_force(s, write_id)
    if in_force is not None:
        return in_force
    _refuse_changed_since(s, changed, write_id, verb=verb)
    return None  # unreachable: the refusal raises


def _refuse_changed_since(s: Session, changed: Sequence[_Inverse], write_id: str, *, verb: str) -> None:
    """Refuse the undo for the sessions ``changed`` since the write, naming each and the write ids of
    its revisions after the write's (a revision without one is named as such), and the repair: undo
    first the newest of those writes that is still in force, that is neither undone itself nor an
    undo of another of them (undoing it moves the sessions back toward the write's state), or restore
    one session at a time."""
    newer: dict[str, list[str | None]] = {}
    seen: dict[str, int] = {}  # write id -> its newest revision row among them
    for inv in changed:
        later = s.execute(
            select(PlanRevision.id, PlanRevision.write_id)
            .where(PlanRevision.entity_kind == "session", PlanRevision.entity_id == inv.session_id,
                   PlanRevision.revision > inv.write_revision)
            .order_by(PlanRevision.revision)
        ).all()
        newer[inv.session_id] = list(dict.fromkeys(w for _id, w in later)) or [None]
        for rev_id, w in later:
            if w is not None:
                seen[w] = max(rev_id, seen.get(w, rev_id))
    undoes = dict(s.execute(
        select(PlanRevision.write_id, PlanRevision.reverts_write_id)
        .where(PlanRevision.write_id.in_(list(seen)), PlanRevision.reverts_write_id.is_not(None))
    ).all()) if seen else {}
    candidates = [
        w for w in sorted(seen, key=seen.__getitem__, reverse=True)
        if undoes.get(w) not in seen and _undo_in_force(s, w) is None
    ]
    named = "; ".join(
        f"{sid} (changed since by {', '.join(w or 'a change without a write id' for w in writes)})"
        for sid, writes in newer.items()
    )
    repair = (
        f'Undo the newer write first (plan_revert(write_id="{candidates[0]}", reason=…)), or restore '
        "sessions one at a time with session_id and to_revision (plan_history lists them)."
        if candidates else
        "Restore the sessions one at a time with session_id and to_revision (plan_history lists them)."
    )
    raise PlanWriteError(
        f"{verb} refused: write {write_id} cannot be undone whole, because a session of it changed since: {named}. "
        f"{repair} Nothing was written."
    )


def _week_layout(s: Session, weeks: Iterable[str]) -> dict[str, list[tuple[int, str, int]]]:
    """Each week's live sessions as ``(ordinal, id, revision)`` in place order: what the undo's
    places were chosen against, compared again under the locks."""
    out: dict[str, list[tuple[int, str, int]]] = {week: [] for week in weeks}
    for week, ordinal, sid, revision in s.execute(
        select(PlanSession.iso_week, PlanSession.ordinal, PlanSession.id, PlanSession.revision)
        .where(PlanSession.iso_week.in_(list(out)))
    ).all():
        out[week].append((ordinal, sid, revision))
    return {week: sorted(rows) for week, rows in out.items()}


#: The ordinal a session joining the end of its week sorts at in an undo's placements: after
#: every session on record there (the write itself then takes ``max + 1``, :func:`next_ordinal`).
_APPENDED = 1 << 40


def _choose_places(
    s: Session, inverses: Sequence[_Inverse], live: dict[str, dict],
) -> dict[str, tuple[str, int] | None]:
    """Where each session of the undo lands: ``(iso_week, ordinal)``, or None for a removal.

    A session that is in its week already keeps its place there. One coming back to a week (the
    write removed it, or moved it out) goes back to the place it had before the write, its ordinal
    then, unless another session holds that ordinal now: then it joins the end of its week
    (``at_week_end``), as a restore does. A place is no part of an activity's link
    (``traen.plan.match_source``), so a return moves no link."""
    placements: dict[str, tuple[str, int] | None] = {}
    for inv in inverses:
        if inv.content is None:
            placements[inv.session_id] = None
    returning: list[_Inverse] = []
    for n, inv in enumerate(inverses):
        if inv.content is None:
            continue
        week, now = inv.content["iso_week"], live.get(inv.session_id)
        if now is not None and now["iso_week"] == week:
            placements[inv.session_id] = (week, now["ordinal"])
        else:
            placements[inv.session_id] = (week, _APPENDED + n)
            returning.append(inv)
    if not returning:
        return placements

    layout = _week_layout(s, {inv.content["iso_week"] for inv in returning})
    for inv in returning:
        week, ordinal = inv.content["iso_week"], inv.content["ordinal"]
        # The ordinals the week holds after the undo, but this session's: every session there it does
        # not move, and every place it gives (a session it removes or moves out frees its own).
        taken = {o for o, sid, _r in layout.get(week, []) if sid not in placements}
        taken |= {place[1] for sid, place in placements.items()
                  if place is not None and place[0] == week and sid != inv.session_id}
        if ordinal in taken:
            inv.at_week_end = True
        else:
            placements[inv.session_id] = (week, ordinal)
    return placements


def undo_write(
    engine: Engine,
    write_id: str,
    *,
    author: str,
    reason: str,
    read_anchors: AnchorReader,
    read_executed: ExecutedReader,
) -> UndoResult:
    """Undo every session change one write made, as a write of its own (``plan_revert``'s
    ``write_id`` form).

    The write's session rows are found by its id (row-level security keeps another athlete's
    unknown). Each change is inverted (:func:`_inverses`): a session goes back to its revision before
    the write's; one the write created is removed; one it removed comes back as its last state. So an
    undo of an undo is an ordinary undo. A week row the write created stays (a week row is never
    deleted). Only a write that carries a write id can be undone whole.

    When every session is as the write left it, it is an ordinary undo, whatever was undone before;
    when one is not, a write already undone answers ``changed`` false with the undo in force, and any
    other is refused (:func:`_settle`). The undo is also refused, nothing written, when the past/done guard refuses any
    session's change (with no override), when a restored session
    fails what ``put_sessions`` runs on what it writes (the four submission guards, the derived
    duration, ``STRUCTURE_IN_PROSE`` on the restored sessions alone), and when the reason names an unknown session id
    (:func:`reason_links`). Each session goes back to its place in its week unless another session
    holds it now (:func:`_choose_places`), and its derived values and prediction record are computed again
    as any write computes them (``write_anchors``, ``upsert_session``), never copied.

    Like ``put_sessions`` and ``revert``, the reads the write path makes outside its locks are made
    outside them here: the anchor read, the activity-match read (the guard) and the
    validation, in a first, non-authoritative pass. Then ONE transaction takes the week
    locks and checks again what must hold at the write: :func:`_settle`, that the weeks the undo
    lands in still hold the sessions it judged (else :class:`PlanWriteConflict`, and the same call
    can be sent again), and the past/done guard over the same changes and places, since a session
    can be matched to an activity in between. The undo mints its own write id and stamps ``reverts_write_id``
    on every row it cuts; a restore's reason gets ``revert``'s suffix, a removal's the tombstone
    suffix.

    ``engine`` is an adapter-owned coach-store engine (never built/disposed here)."""
    verb = "plan_revert"
    write_id = write_id.strip()
    if not WRITE_ID.fullmatch(write_id):
        raise PlanWriteError(_unknown_write(write_id))
    refuse_unstorable_reason(reason, verb=verb)

    # ── the first pass: what the undo does, and every check that reads outside the locks ──
    with session_scope(engine) as s:
        rows = _revisions_of(s, write_id)
        links = reason_links(s, reason, verb=verb)
        inverses = _inverses(s, rows)
        ids = [inv.session_id for inv in inverses]
        live = _live_sessions(s, ids)
        in_force = _settle(s, inverses, live, write_id, verb=verb)
        if in_force is not None:
            return UndoResult(undid=write_id, write_id=in_force, changed=False)
        _validate_restores(inverses, verb=verb)
    anchor_read = _derive_restores(inverses, read_anchors, verb=verb)  # it reads in a session of its own

    with session_scope(engine) as s:
        # ── places, then the past/done guard over them, with no override ──
        placements = _place_inverses(s, inverses, live)
        touches, kept = _undo_touches(inverses, live, anchor_read)
        guard_past_or_done(touches, verb=verb, s=s, read_executed=read_executed, allow=False)
        weeks_touched, layout = _weeks_judged(s, placements, live)

    restoring = {inv.session_id: inv for inv in inverses if inv.model is not None}
    _refuse_restores_structure_in_prose(restoring)

    # ── one transaction, under the week locks ──
    with write_txn(engine, conflict=(
        "CONFLICT: another write to a session this undo restores, or to its week, landed first, so nothing was "
        "written. Re-read each with plan_history(<session_id>) and call plan_revert again if the undo is still wanted."
    )) as s:
        lock_weeks(s, weeks_touched, ids)
        in_force = _settle(s, inverses, _live_sessions(s, ids), write_id, verb=verb)
        if in_force is not None:
            return UndoResult(undid=write_id, write_id=in_force, changed=False)
        _refuse_moved_weeks(s, weeks_touched, layout, write_id)
        # No plan row moved, but a session may have been matched to an activity since the first pass:
        # the past/done guard again, over the same changes (one activity-match read), naming too the
        # sessions the undo leaves as authored that are the record, which keep their stored values.
        record = guard_past_or_done(touches, verb=verb, s=s, read_executed=read_executed, allow=False, kept=kept)

        stamp = Stamp(author=author, reason=reason, write_id=new_write_id(), reason_links=links,
                       reverts_write_id=write_id)
        for week in sorted({inv.content["iso_week"] for inv in restoring.values()}):
            ensure_week(s, week, stamp=stamp)
        changed, outcomes = _write_inverses(s, inverses, restoring, stamp, anchor_read, record, reason=reason)
    return UndoResult(
        undid=write_id, write_id=stamp.write_id if changed else None, changed=changed,
        sessions=[outcomes[sid] for sid in ids], anchor_read_failed=anchor_read.failed,
    )


def _revisions_of(s: Session, write_id: str) -> Sequence[PlanRevision]:
    """The session revisions ``write_id`` cut, in the order it cut them; refused when it names none."""
    rows = s.execute(
        select(PlanRevision)
        .where(PlanRevision.entity_kind == "session", PlanRevision.write_id == write_id)
        .order_by(PlanRevision.id)
    ).scalars().all()
    if not rows:
        raise PlanWriteError(_unknown_write(write_id))
    return rows


def _validate_restores(inverses: Sequence[_Inverse], *, verb: str) -> None:
    """Each session coming back, parsed and held to the submission guards, its model on its inverse."""
    for inv in inverses:
        if inv.content is None:
            continue
        try:
            inv.model = PlannedSession.model_validate(
                {k: v for k, v in inv.content.items() if k not in ("iso_week", "ordinal")}
            )
        except ValidationError as exc:
            raise PlanWriteError(pydantic_error_message(f"{verb} session:{inv.session_id}", exc)) from exc
        try:
            for guard in (require_test_protocol_markers, require_fuelling_structured,
                          require_strength_duration_realistic, require_intensity_targets_valid):
                guard([inv.model], scope=f"revert session:{inv.session_id}")
        except ValueError as exc:
            raise PlanWriteError(str(exc)) from exc
        refuse_not_finite(inv.model, where=f"{verb} session:{inv.session_id}")


def _derive_restores(inverses: Sequence[_Inverse], read_anchors: AnchorReader, *, verb: str) -> AnchorRead:
    """The undo's one anchor read, and each session coming back derived against it."""
    anchor_read = write_anchors(read_anchors, [inv.model for inv in inverses if inv.model is not None])
    for inv in inverses:
        if inv.model is not None:
            anchors = anchor_read.on(past_guard.content_date(inv.content))
            derive_duration_checked(inv.model, inv.content.get("prescription"), anchors,
                                    where=f"{verb} session:{inv.session_id}")
            derive_intensity_into(inv.model, inv.content.get("prescription"), anchors)
    return anchor_read


def _place_inverses(
    s: Session, inverses: Sequence[_Inverse], live: dict[str, dict],
) -> dict[str, tuple[str, int] | None]:
    """Each session's place (:func:`_choose_places`), set on its inverse too."""
    placements = _choose_places(s, inverses, live)
    for inv in inverses:
        inv.place = placements[inv.session_id]
    return placements


def _undo_touches(
    inverses: Sequence[_Inverse], live: dict[str, dict], anchor_read: AnchorRead,
) -> tuple[list[past_guard.SessionTouch | None], dict[str, dt.date]]:
    """What the undo changes, per session, for the past/done guard, and the live sessions it leaves
    as authored (no touch), by their stored date. A live session is re-derived on the set of the
    day it comes back to (its own, for a removal)."""
    touches: list[past_guard.SessionTouch | None] = []
    kept: dict[str, dt.date] = {}
    for inv in sorted(inverses, key=lambda inv: inv.content is not None):  # removals first, as written
        now = live.get(inv.session_id)
        coming = inv.content if inv.content is not None else now
        day = past_guard.content_date(coming) if coming is not None else None
        touch = past_guard.touch(inv.session_id, baseline(now, anchor_read.on(day)),
                                 None if inv.content is None else {"id": inv.session_id, **inv.content})
        touches.append(touch)
        if touch is None and now is not None:
            kept[inv.session_id] = past_guard.content_date(now)
    return touches, kept


def _weeks_judged(
    s: Session, placements: dict[str, tuple[str, int] | None], live: dict[str, dict],
) -> tuple[set[str], dict[str, list[tuple[int, str, int]]]]:
    """Every week the undo lands in or leaves, and those weeks' layout as its places were chosen."""
    weeks_touched = {place[0] for place in placements.values() if place is not None}
    weeks_touched |= {content["iso_week"] for content in live.values()}
    layout = _week_layout(s, weeks_touched)
    return weeks_touched, layout


def _refuse_restores_structure_in_prose(restoring: dict[str, _Inverse]) -> None:
    """``STRUCTURE_IN_PROSE`` over the restored sessions alone, by the week each returns to."""
    restored_by_week: dict[str, list[PlannedSession]] = {}
    for inv in restoring.values():
        restored_by_week.setdefault(inv.content["iso_week"], []).append(inv.model)
    refuse_structure_in_prose(restored_by_week)


def _refuse_moved_weeks(
    s: Session, weeks_touched: set[str], layout: dict[str, list[tuple[int, str, int]]], write_id: str,
) -> None:
    """Under the locks: a week the undo lands in that changed since its places were chosen refuses it."""
    if _week_layout(s, weeks_touched) != layout:
        raise PlanWriteConflict(
            f"CONFLICT: a week this undo lands in changed while it was checked, so nothing was written. "
            f'Recovery: send the same plan_revert(write_id="{write_id}", reason=…) again.'
        )


def _write_inverses(
    s: Session, inverses: Sequence[_Inverse], restoring: dict[str, _Inverse], stamp: Stamp,
    anchor_read: AnchorRead, record: frozenset[str], *, reason: str,
) -> tuple[bool, dict[str, UndoneSession]]:
    """Remove what the write created, then restore the rest in place (a session of ``record`` keeps its
    stored values): changed, and each session's outcome."""
    changed = False
    outcomes: dict[str, UndoneSession] = {}
    for inv in inverses:
        if inv.content is not None:
            continue
        row = get_plan_session(s, inv.session_id)
        was_on = session_date(row.iso_week, str(row.day))
        tombstone_session(s, row, stamp)
        changed = True
        outcomes[inv.session_id] = UndoneSession(session_id=inv.session_id, date=was_on, status="removed",
                                                 base_revision=NEW)
    # Back to a place first, then the week's end, so an appended session never takes an
    # ordinal a returning one is owed.
    appended: dict[str, int] = {}
    for inv in sorted(restoring.values(), key=lambda inv: inv.place[1] >= _APPENDED):
        week, ordinal = inv.place
        if ordinal >= _APPENDED:
            ordinal = next_ordinal(s, week, appended)
        restored = {**{field: inv.content[field] for field in CONTENT_FIELDS}, "ordinal": ordinal}
        wrote = upsert_session(
            s, inv.session_id, restored,
            stamp.model_copy(update={"reason": f"{reason} (revert to r{inv.from_revision})"}),
            anchors=anchor_read.on(past_guard.content_date(inv.content)),
            prediction=anchor_read.prediction(inv.model, past_guard.content_date(inv.content)),
            record=inv.session_id in record,
        )
        changed |= wrote
        outcomes[inv.session_id] = UndoneSession(
            session_id=inv.session_id, date=session_date(week, str(restored["day"])),
            status=("recreated" if inv.write_removed else "restored") if wrote else "unchanged",
            base_revision=session_token_for(s, inv.session_id), at_week_end=inv.at_week_end or None,
        )
    return changed, outcomes


def _unknown_write(write_id: str) -> str:
    """The refusal for a write id that names no write of this athlete's: one wording whether it
    names nothing or another athlete's write (row-level security hides those alike)."""
    return (
        f"plan_revert refused: no write {write_id} is recorded in this plan. A write id comes from put_plan_items, "
        "put_sessions or plan_history; a revision from before write ids has none, and is restored one session at a "
        "time (session_id and to_revision). Nothing was written."
    )
