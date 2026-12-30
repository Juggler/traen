"""History for plan items: undo one write whole, or restore one item's earlier revision (P2 §4.2).

The core of ``plan_revert``'s item forms, which are not gated by the brief (P4 A.2). Both are
writes of their own: one transaction under the athlete's item lock (``write.lock_items``), a fresh
write id, one revision per item changed, each stamped (the stamp is injected, as the write's is), the
reason word for word.

**:func:`undo_item_write`** undoes one write: an item the write created gets status ``withdrawn``
(its content otherwise its own); an item it changed goes back to its revision before that write. It
is refused, nothing written, when an item of the write changed since (unless the write is already
undone: a repeat answers the undo in force and writes nothing, the rule of the session undo), or when
a restore is refused by the item rules. Against the sealed and frozen rules, per case:

- *withdrawing what the undone write created* is always allowed, whatever its kind or date: before
  that write there was nothing, so it rewrites no record (an import batch of ``after_the_fact``
  items included);
- *restoring a changed past week or ended phase* is refused (``FROZEN_PAST``): the frozen past wins;
- *reopening a hypothesis* by undoing the write that closed it is allowed, the one way past
  ``VERDICT_REWRITTEN``; its revision carries ``reverts_write_id``, so the wrong verdict and its
  correction both stay in history;
- *redoing a write* (undoing the undo of it) is allowed whatever the date, for one item, only when it
  restores exactly what the original write landed AND the undo's own restore of that item was itself
  exempt: it withdrew what the write created, or it was itself such a redo (:func:`_was_exempt`,
  judged per item from the revisions; a reopened verdict needs no redo case, since closing an open
  hypothesis is refused by no rule). So an import batch an undo withdrew comes back whole, while an edit
  undone and then redone once its week is past meets the frozen guard like any write (WORKLOG D136,
  a departure from the specification's two exemptions);
- every other restore meets ``SEALED``, ``VERDICT_REWRITTEN`` and the frozen guard as a write does;
- an item of a retired kind (``RETIRED_KINDS``: a gate) is never written again, so an undo or a
  restore that would write one is refused ``FORMAT`` with what replaces the kind.

A chain of undos (an undo of an undo of …) is followed iteratively up to :data:`UNDO_CHAIN_MAX` deep;
past it the undo is refused (``UNDO_CHAIN``).

**:func:`revert_item`** restores one item's earlier content as a new revision, checked by the item
rules alone (the format, its texts, its refs, ``SEALED``, ``VERDICT_REWRITTEN``, the frozen guard,
a week's uniqueness and a phase's overlap), so a closed verdict is never reopened this way.

Neither takes a ``today`` or a flag: the exemptions above are this module's, decided from the
revisions, never a parameter a caller passes.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import Engine, exists, func, select
from sqlalchemy.orm import Session

from traen.coach.items import checks, frozen
from traen.coach.items.checks import Fault
from traen.coach.items.write import (
    Landing,
    MeasureStamp,
    Placed,
    PlanItemsRefused,
    after_call_fault,
    canonical_of,
    check_reason,
    land,
    lock_items,
    no_longer_reads,
    reason_links,
    refuse,
    shown_id,
    stored_content,
)
from traen.coach.undo_chain import UndoChainTooDeep, undo_in_force
from traen.db.coach_models import WRITE_ID
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.db.session import session_scope
from traen.plan.items_read import revision_count
from traen.plan.revision import item_token
from traen.schemas.plan_items import RETIRED_KINDS, ItemFormat, canonical, is_item_id, parse_item
from traen.timezone import athlete_today


def is_item_write(session: Session, write_id: str) -> bool:
    """Whether ``write_id`` names an item write of this athlete's: how ``plan_revert`` picks the
    trail an undo runs on. Text that is no write id asks nothing of the database."""
    write_id = write_id.strip()
    if not WRITE_ID.fullmatch(write_id):
        return False
    return bool(session.execute(select(exists().where(PlanItemRevision.write_id == write_id))).scalar())


class UndoneItem(BaseModel):
    """What an undo did to one item of the undone write."""

    id: str
    #: ``withdrawn`` (the write created it), ``restored`` (back to its revision before the write),
    #: ``unchanged`` (it already stood so).
    status: Literal["withdrawn", "restored", "unchanged"]
    base_revision: str


class ItemUndoResult(BaseModel):
    """One undo of a whole item write. ``write_id`` is the undo's own when it changed something;
    on a repeat (``changed`` false) the undo already in force."""

    undid: str
    write_id: str | None = None
    changed: bool
    items: list[UndoneItem] = Field(default_factory=list)
    stamp: int


class ItemRevertResult(BaseModel):
    """One item restored to an earlier revision."""

    id: str
    to_revision: int
    write_id: str | None = None
    changed: bool
    base_revision: str
    measures: dict | None = None
    stamp: int


def _parsed(content: dict, item_id: str, *, what: str) -> ItemFormat:
    retired = RETIRED_KINDS.get(content.get("kind"))
    if retired is not None:
        raise refuse(Fault(code="FORMAT", message=retired), item_id=item_id)
    try:
        return parse_item({**content, "id": item_id})
    except ValidationError as exc:
        raise refuse(Fault(code="FORMAT", message=no_longer_reads(what, exc)), item_id=item_id) from None


def _undoing_writes(session: Session, write_id: str) -> list[str]:
    """The writes whose revisions carry ``reverts_write_id = write_id``, oldest first."""
    first = func.min(PlanItemRevision.ts)
    return [undo for undo, _ts in session.execute(
        select(PlanItemRevision.write_id, first).where(PlanItemRevision.reverts_write_id == write_id)
        .group_by(PlanItemRevision.write_id).order_by(first, PlanItemRevision.write_id)
    ).all()]


#: How deep a chain of undos (an undo of an undo of …) is followed before the undo is refused.
UNDO_CHAIN_MAX = 100


def _undo_in_force(session: Session, write_id: str) -> str | None:
    """The undo of ``write_id`` in force, or None (``traen.coach.undo_chain``, the session undo's
    rule too). A chain deeper than :data:`UNDO_CHAIN_MAX` is refused (``UNDO_CHAIN``)."""
    try:
        return undo_in_force(write_id, lambda write: _undoing_writes(session, write), max_depth=UNDO_CHAIN_MAX)
    except UndoChainTooDeep:
        raise refuse(Fault(code="UNDO_CHAIN", message=(
            f"write {write_id} sits in a chain of more than {UNDO_CHAIN_MAX} undos"))) from None


def _revision_of(session: Session, write_id: str, item_id: str) -> PlanItemRevision | None:
    return session.execute(select(PlanItemRevision).where(
        PlanItemRevision.write_id == write_id, PlanItemRevision.item_id == item_id)).scalars().first()


def _was_exempt(session: Session, undo: PlanItemRevision) -> bool:
    """Whether ``undo`` (an undo's revision of one item) was exempt from the frozen guard for that item:
    it withdrew what the undone write created, or it was a redo (it restored what the write before
    landed) whose own undone revision was exempt. Followed iteratively down the chain, refused past
    :data:`UNDO_CHAIN_MAX` (``UNDO_CHAIN``). A reopened verdict needs no case here: every reopen by an
    undo is the top-level ``reopening`` exemption, and closing an open hypothesis (a redo of a reopen)
    is refused by no rule."""
    for _depth in range(UNDO_CHAIN_MAX):
        if undo.reverts_write_id is None:
            return False
        undone = _revision_of(session, undo.reverts_write_id, undo.item_id)
        if undone is None:
            return False
        before_undone = _prior(session, undo.item_id, undone.revision)
        if before_undone is None:
            return undo.content.get("status") == "withdrawn"
        if undone.reverts_write_id is None:
            return False
        original = _revision_of(session, undone.reverts_write_id, undo.item_id)
        if original is None or canonical_of(original.content) != canonical_of(undo.content):
            return False
        undo = undone
    raise refuse(Fault(code="UNDO_CHAIN", message=f"a chain of more than {UNDO_CHAIN_MAX} undos"))


def _prior(session: Session, item_id: str, revision: int) -> PlanItemRevision | None:
    return session.execute(
        select(PlanItemRevision).where(PlanItemRevision.item_id == item_id, PlanItemRevision.revision < revision)
        .order_by(PlanItemRevision.revision.desc()).limit(1)
    ).scalars().first()


def undo_item_write(
    engine: Engine, write_id: str, *, author: str, reason: str, stamp_measures: MeasureStamp,
) -> ItemUndoResult:
    """Undo every item change one write made, as a write of its own (the module docstring).

    ``engine`` is adapter-owned; the athlete is the one the caller's context scopes (row-level
    security keeps another athlete's write unknown)."""
    write_id = write_id.strip()
    check_reason(reason)
    if not WRITE_ID.fullmatch(write_id):
        raise refuse(Fault(code="UNKNOWN_ID", message="the id is not a write id (w_ and 16 characters)"))
    with session_scope(engine) as s:
        lock_items(s)
        today = athlete_today()
        rows = s.execute(select(PlanItemRevision).where(PlanItemRevision.write_id == write_id)
                         .order_by(PlanItemRevision.item_id)).scalars().all()
        if not rows:
            raise refuse(Fault(code="UNKNOWN_ID", message=f"{write_id} names no item write of this plan"))
        current = {row.id: row for row in s.execute(
            select(PlanItem).where(PlanItem.id.in_([rev.item_id for rev in rows]))).scalars()}
        changed = [rev.item_id for rev in rows if stored_content(current[rev.item_id]) != canonical_of(rev.content)]
        if changed:
            in_force = _undo_in_force(s, write_id)
            if in_force is not None:
                return ItemUndoResult(undid=write_id, write_id=in_force, changed=False, stamp=revision_count(s))
            written = {rev.item_id: rev.revision for rev in rows}
            later = list(dict.fromkeys(
                rev.write_id for rev in s.execute(
                    select(PlanItemRevision).where(PlanItemRevision.item_id.in_(changed))
                    .order_by(PlanItemRevision.ts, PlanItemRevision.revision)).scalars()
                if rev.revision > written[rev.item_id]))
            raise refuse(Fault(code="STALE_ITEM", message=(
                f"write {write_id} cannot be undone whole: {', '.join(changed)} changed since (by "
                f"{', '.join(later)}); undo the newer write first, or restore one item at a time")))

        reverted = {r.reverts_write_id for r in rows if r.reverts_write_id}
        originals = {
            (rev.write_id, rev.item_id): canonical_of(rev.content) for rev in s.execute(select(PlanItemRevision).where(
                PlanItemRevision.write_id.in_(reverted),
                PlanItemRevision.item_id.in_([r.item_id for r in rows]))).scalars()
        } if reverted else {}
        landings: list[Landing] = []
        outcomes: list[UndoneItem] = []
        for rev in rows:
            row = current[rev.item_id]
            before = stored_content(row)
            prior = _prior(s, rev.item_id, rev.revision)
            if prior is None:
                # The write created it: withdrawn, whatever its kind or date (nothing stood before).
                if row.status == "withdrawn":
                    outcomes.append(UndoneItem(id=row.id, status="unchanged",
                                               base_revision=item_token(row.id, row.revision)))
                    continue
                item = _parsed({**dict(row.content), "status": "withdrawn"}, row.id, what=f"{row.id} withdrawn")
                landings.append(Landing(item_id=row.id, item=item, exists=True))
                outcomes.append(UndoneItem(id=row.id, status="withdrawn", base_revision=""))
                continue
            item = _parsed(dict(prior.content), row.id, what=f"{row.id} r{prior.revision}")
            after = canonical(item)
            if after == before:
                outcomes.append(UndoneItem(id=row.id, status="unchanged",
                                           base_revision=item_token(row.id, row.revision)))
                continue
            reopening = (item.kind == "hypothesis" and after.get("status") == "open"
                         and prior.content.get("status") == "open" and rev.content.get("status") != "open")
            # Undoing an undo: back to exactly what the original write landed, and only where that undo's
            # own restore of this item was itself exempt (``_was_exempt``).
            redoing = (rev.reverts_write_id is not None
                       and originals.get((rev.reverts_write_id, rev.item_id)) == after
                       and _was_exempt(s, rev))
            fault = checks.sealed(before, after, kind=item.kind)
            if fault is None and not (reopening or redoing):
                fault = checks.verdict_rewritten(before, after, kind=item.kind)
                if fault is None:
                    message = frozen.refusal(before, after, kind=item.kind, today=today)
                    fault = Fault(code="FROZEN_PAST", message=message) if message else None
            if fault is not None:
                raise refuse(fault, item_id=row.id)
            landings.append(Landing(item_id=row.id, item=item, exists=True))
            outcomes.append(UndoneItem(id=row.id, status="restored", base_revision=""))

        if not landings:
            return ItemUndoResult(undid=write_id, changed=False, items=outcomes, stamp=revision_count(s))
        found = after_call_fault(s, [Placed(item_id=landing.item_id, item=landing.item) for landing in landings])
        if found is not None:
            raise refuse(found[0], item_id=found[1].item_id)
        links = reason_links(s, reason)
        undo_id, stamped = land(s, landings, author=author, reason=reason, links=links,
                                stamp_measures=stamp_measures, today=today, reverts_write_id=write_id)
        outcomes = [
            o.model_copy(update={"base_revision": item_token(o.id, stamped[o.id][0])}) if o.id in stamped else o
            for o in outcomes
        ]
        return ItemUndoResult(undid=write_id, write_id=undo_id, changed=True, items=outcomes, stamp=revision_count(s))


def revert_item(
    engine: Engine, item_id: str, revision: int, *, author: str, reason: str, stamp_measures: MeasureStamp,
) -> ItemRevertResult:
    """Restore one item's content at ``revision`` as a new revision, checked by the item rules alone
    (the module docstring). Unchanged when the item already holds that content."""
    check_reason(reason)
    if not is_item_id(item_id):  # as the undo's write id: no lock taken, no query, for what names no item
        raise refuse(Fault(code="UNKNOWN_ID", message=f"{shown_id(item_id)} names no item of this plan"),
                     item_id=item_id)
    with session_scope(engine) as s:
        lock_items(s)
        today = athlete_today()
        row = s.execute(select(PlanItem).where(PlanItem.id == item_id)).scalar_one_or_none()
        if row is None:
            raise refuse(Fault(code="UNKNOWN_ID", message=f"{shown_id(item_id)} names no item of this plan"),
                         item_id=item_id)
        target = s.execute(select(PlanItemRevision).where(
            PlanItemRevision.item_id == item_id, PlanItemRevision.revision == revision)).scalar_one_or_none()
        if target is None:
            raise refuse(Fault(code="UNKNOWN_ID", message=f"{item_id} has no revision {revision}"), item_id=item_id)
        item = _parsed(dict(target.content), item_id, what=f"{item_id} r{revision}")
        before, after = stored_content(row), canonical(item)
        if before == after:
            return ItemRevertResult(id=item_id, to_revision=revision, changed=False,
                                    base_revision=item_token(item_id, row.revision), stamp=revision_count(s))
        fault = checks.required_texts(item) or checks.phase_bounds(item) or checks.closing_order(item)
        if fault is None:
            unknown = checks.refs_exist(s, item)
            if unknown:
                fault = Fault(code="UNKNOWN_ID", message=f"{', '.join(unknown)} names nothing of this plan")
        fault = (fault or checks.episode_fact(s, item) or checks.goal_fact(s, item)
                 or checks.sealed(before, after, kind=item.kind)
                 or checks.closing_dated(before, after, kind=item.kind)
                 or checks.verdict_rewritten(before, after, kind=item.kind))
        if fault is None:
            message = frozen.refusal(before, after, kind=item.kind, today=today)
            fault = Fault(code="FROZEN_PAST", message=message) if message else None
        if fault is None:
            found = after_call_fault(s, [Placed(item_id=item_id, item=item)])
            fault = found[0] if found is not None else None
        if fault is not None:
            raise refuse(fault, item_id=item_id)
        links = reason_links(s, reason)
        write_id, stamped = land(s, [Landing(item_id=item_id, item=item, exists=True)], author=author,
                                 reason=reason, links=links, stamp_measures=stamp_measures, today=today)
        new_revision, measures = stamped[item_id]
        return ItemRevertResult(id=item_id, to_revision=revision, write_id=write_id, changed=True,
                                base_revision=item_token(item_id, new_revision), measures=measures,
                                stamp=revision_count(s))


__all__ = ["ItemRevertResult", "ItemUndoResult", "PlanItemsRefused", "UndoneItem", "revert_item", "undo_item_write"]
