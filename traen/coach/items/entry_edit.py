"""The athlete's own write of an entry that is theirs whole, from their Profile: one of their week (``schedule_edit``)
or of their profile (``profile_edit``). Add one, change it, take it out or bring it back, and take the last change back.

What such a write rests on is ``own_edit``'s. A change is the entry as it should read from now on. One taken out is
``ended``, never deleted. No planned session moves: what a change means for the plan is the coach's to work out. What
differs between the two kinds is each one's :class:`OwnKind`.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Final, NamedTuple, Protocol

from pydantic import ValidationError
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from traen.coach.items.own_edit import OwnEditRefused, land_own, own_row
from traen.coach.items.write import Landing, lock_items, new_item_id, stored_content
from traen.db.plan_item_models import PlanItem
from traen.db.session import session_scope
from traen.plan.items_read import item_versions
from traen.plan.own_changes import ENTRY_STANDS, Changed, ItemVersion, moved_since
from traen.schemas.entry_edits import EntryChange
from traen.schemas.plan_items import ItemFormat, canonical, parse_item
from traen.schemas.storable import StorableBody
from traen.timezone import athlete_today

CHANGED: Final = "This changed while you had it open. Check how it stands now, then try again."
INVALID: Final = "This can't be saved like this. Check what you filled in, then try again."


class Why(Protocol):
    """Why the athlete's own write was made, for its revision (``schedule_own.reason``)."""

    def __call__(self, before: Mapping[str, Any], after: Mapping[str, Any], *, undoing: bool = False) -> str: ...


class OwnKind(NamedTuple):
    """A kind whose entries are the athlete's whole, as their write needs to know it."""

    kind: str
    #: Every field of an entry beside its status.
    fields: tuple[str, ...]
    changed_fields: Changed
    #: An entry, over its versions, with its last change taken back; None where that cannot be on the day given.
    before_change: Callable[[Sequence[ItemVersion], dt.date], dict[str, Any] | None]
    reason: Why
    #: What the athlete reads where the entry is no longer there.
    gone: str
    #: What the kind refuses beside its format (:class:`OwnEditRefused`): the entry's id, its stored content, None for
    #: a new one, and as it would read, on the athlete's day.
    guard: Callable[[Session, str, Mapping[str, Any] | None, ItemFormat, dt.date], None] = lambda *_: None


def _entry_row(session: Session, own: OwnKind, entry_id: str) -> PlanItem:
    row = own_row(session, entry_id, own.kind)
    if row is None or row.status not in ENTRY_STANDS:
        raise OwnEditRefused("NO_SUCH_ENTRY", own.gone)
    return row


def _parsed(content: Mapping[str, Any], entry_id: str | None = None) -> ItemFormat:
    try:
        return parse_item({**content, "id": entry_id})
    except ValidationError:
        raise OwnEditRefused("ENTRY_INVALID", INVALID) from None


def _write(session: Session, own: OwnKind, entry_id: str, before: Mapping[str, Any] | None, item: ItemFormat, *,
           why: str, author: str, today: dt.date) -> None:
    own.guard(session, entry_id, before, item, today)
    land_own(session, Landing(item_id=entry_id, item=item, exists=before is not None), why=why, author=author,
             today=today)


def add_entry(engine: Engine, own: OwnKind, entry: StorableBody, *, author: str) -> str:
    """Add an entry; its id. One that stands and already says exactly this is answered instead of a second one."""
    with session_scope(engine) as session:
        lock_items(session)
        item = _parsed({**entry.model_dump(mode="json"), "kind": own.kind, "status": "standing"})
        for row in session.scalars(select(PlanItem).where(PlanItem.kind == own.kind, PlanItem.status == "standing")):
            if stored_content(row) == canonical(item):
                return row.id
        entry_id = new_item_id()
        _write(session, own, entry_id, None, item, why="Added on the Profile.", author=author, today=athlete_today())
        return entry_id


def change_entry(engine: Engine, own: OwnKind, entry_id: str, change: EntryChange, *, author: str) -> None:
    """Have an entry read as the athlete now sends it, take it out, or bring it back."""
    with session_scope(engine) as session:
        lock_items(session)
        before = stored_content(_entry_row(session, own, entry_id))
        after = ({**before, "status": "ended" if change.removed else "standing"} if change.entry is None
                 else {**before, **change.entry.model_dump(mode="json")})
        _replace(session, own, entry_id, before, after, revision=change.revision, author=author,
                 today=athlete_today())


def undo_entry_change(engine: Engine, own: OwnKind, entry_id: str, revision: int, *, author: str) -> None:
    """Take back the last change of an entry, whoever made it, as the screen showed it at ``revision``."""
    with session_scope(engine) as session:
        lock_items(session)
        today = athlete_today()
        before = stored_content(_entry_row(session, own, entry_id))
        shown = [version for version in item_versions(session, [entry_id]).get(entry_id, [])
                 if version.revision <= revision]
        earlier = own.before_change(shown, today) if shown else None
        if earlier is None:
            raise OwnEditRefused("ENTRY_NOT_UNDONE", "This change can't be undone any more. Edit it instead.")
        after = {**before, **{name: earlier.get(name) for name in (*own.fields, "status")}}
        _replace(session, own, entry_id, before, after, revision=revision, author=author, today=today, undoing=True)


def _replace(session: Session, own: OwnKind, entry_id: str, before: Mapping[str, Any], after: Mapping[str, Any], *,
             revision: int, author: str, today: dt.date, undoing: bool = False) -> None:
    """Write ``after`` over ``before``, unless it already stands or the entry moved since ``revision``."""
    item = _parsed(after, entry_id)
    if not own.changed_fields(before, canonical(item)):
        return
    if moved_since(item_versions(session, [entry_id]).get(entry_id, []), revision, own.changed_fields):
        raise OwnEditRefused("ENTRY_CHANGED", CHANGED)
    _write(session, own, entry_id, before, item, why=own.reason(before, after, undoing=undoing), author=author,
           today=today)
