"""The athlete's own write of their week, from their Profile (``traen.app.schedule_api``): add an entry, change it,
take it out or bring it back, and take the last change back.

What such a write rests on is ``own_edit``'s. All of an entry is the athlete's (``traen.plan.schedule_own``), so a
change is the entry as it should read. One taken out is ``ended``, never deleted. No planned session moves: what a
changed week means for the plan is the coach's to work out, and a planned day that now falls outside it says so
(``traen.plan.my_week``).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from typing import Any, Final

from pydantic import ValidationError
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from traen.coach.items import frozen
from traen.coach.items.own_edit import OwnEditRefused, land_own, own_row
from traen.coach.items.write import Placed, after_call_fault, lock_items, new_item_id, stored_content
from traen.db.plan_item_models import PlanItem
from traen.db.session import session_scope
from traen.plan.items_read import item_versions
from traen.plan.own_changes import moved_since
from traen.plan.schedule_own import STANDS, before_change, changed_fields, days_past, reason
from traen.schemas.plan_items import SCHEDULE_OWN_FIELDS, ScheduleFormat, canonical, parse_item
from traen.schemas.schedule_edits import ScheduleChange, ScheduleEntry
from traen.timezone import athlete_today

_GONE: Final = "This is no longer in your week."
_CHANGED: Final = "This changed while you had it open. Check how it stands now, then try again."
_OVER: Final = "These days are over, so they can't be changed any more."
_DAY_PAST: Final = "The last day has passed. Choose today or a later day."
_INVALID: Final = "This can't be saved like this. Check what you filled in, then try again."


def _entry_row(session: Session, entry_id: str) -> PlanItem:
    row = own_row(session, entry_id, "schedule")
    if row is None or row.status not in STANDS:
        raise OwnEditRefused("NO_SUCH_SCHEDULE", _GONE)
    return row


def _parsed(content: Mapping[str, Any], entry_id: str | None = None) -> ScheduleFormat:
    try:
        return parse_item({**content, "id": entry_id})
    except ValidationError:
        raise OwnEditRefused("SCHEDULE_INVALID", _INVALID) from None


def _write(session: Session, entry_id: str, before: Mapping[str, Any] | None, item: ScheduleFormat, *,
           why: str, author: str, today: dt.date) -> None:
    """Cut one revision of the entry, once the frozen guard and the week as a whole take it."""
    after = canonical(item)
    if before is not None and frozen.refusal(dict(before), after, kind="schedule", today=today) is not None:
        raise OwnEditRefused("SCHEDULE_CLOSED", _OVER)
    if days_past(after, today):
        raise OwnEditRefused("SCHEDULE_DAY_PAST", _DAY_PAST)
    if after_call_fault(session, [Placed(item_id=entry_id, item=item)]) is not None:
        raise OwnEditRefused("SCHEDULE_CHANGED", _CHANGED)  # another time per day stands by now
    land_own(session, entry_id, item, exists=before is not None, why=why, author=author, today=today)


def add_entry(engine: Engine, entry: ScheduleEntry, *, author: str) -> str:
    """Add an entry to the athlete's week; its id. One that stands and already says exactly this is answered instead
    of a second one."""
    with session_scope(engine) as session:
        lock_items(session)
        item = _parsed({**entry.model_dump(mode="json"), "kind": "schedule", "status": "standing"})
        for row in session.scalars(select(PlanItem).where(PlanItem.kind == "schedule", PlanItem.status == "standing")):
            if stored_content(row) == canonical(item):
                return row.id
        entry_id = new_item_id()
        _write(session, entry_id, None, item, why="Added on the Profile.", author=author, today=athlete_today())
        return entry_id


def change_entry(engine: Engine, entry_id: str, change: ScheduleChange, *, author: str) -> None:
    """Have an entry read as the athlete now sends it, take it out of their week, or bring it back."""
    with session_scope(engine) as session:
        lock_items(session)
        before = stored_content(_entry_row(session, entry_id))
        if change.entry is None:
            after = {**before, "status": "ended" if change.removed else "standing"}
        elif change.entry.schedule_type == before.get("schedule_type"):
            after = {**before, **change.entry.model_dump(mode="json")}
        else:
            raise OwnEditRefused("SCHEDULE_INVALID", _INVALID)
        _replace(session, entry_id, before, after, revision=change.revision, author=author, today=athlete_today())


def undo_entry_change(engine: Engine, entry_id: str, revision: int, *, author: str) -> None:
    """Take back the last change of an entry, whoever made it, as the screen showed it at ``revision``
    (``schedule_own.before_change``)."""
    with session_scope(engine) as session:
        lock_items(session)
        today = athlete_today()
        before = stored_content(_entry_row(session, entry_id))
        shown = [version for version in item_versions(session, [entry_id]).get(entry_id, [])
                 if version.revision <= revision]
        earlier = before_change(shown, today=today) if shown else None
        if earlier is None:
            raise OwnEditRefused("SCHEDULE_NOT_UNDONE", "This change can't be undone any more. Edit it instead.")
        after = {**before, **{name: earlier.get(name) for name in (*SCHEDULE_OWN_FIELDS, "status")}}
        _replace(session, entry_id, before, after, revision=revision, author=author, today=today, undoing=True)


def _replace(session: Session, entry_id: str, before: Mapping[str, Any], after: Mapping[str, Any], *, revision: int,
             author: str, today: dt.date, undoing: bool = False) -> None:
    """Write ``after`` over ``before``, unless it already stands or the entry moved since ``revision``."""
    item = _parsed(after, entry_id)
    if not changed_fields(before, canonical(item)):
        return
    if moved_since(item_versions(session, [entry_id]).get(entry_id, []), revision, changed_fields):
        raise OwnEditRefused("SCHEDULE_CHANGED", _CHANGED)
    _write(session, entry_id, before, item, why=reason(before, after, undoing=undoing), author=author, today=today)
