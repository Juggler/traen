"""The Profile's My week: what the athlete can do when, which they edit there
(``traen.coach.items.schedule_edit``) and a coach writes only as they said it.

Their time per day, the sessions tied to a weekday, and the stretches of days that are not over. What an entry
means for a day is ``traen.plan.my_week``'s; the Calendar says where a planned day falls outside it. Everything
here is in the athlete's own terms, so each entry says who changed it last and what it was.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy.orm import Session

from traen.pages.dashboard.own_touch import EntryHistory, entry_history, own_touch
from traen.plan.items_read import ItemRow, own_items
from traen.plan.my_week import in_order, is_over
from traen.plan.schedule_own import before_change, last_change, was
from traen.schemas.dashboard import MyWeek, OwnTouch, RemovedEntry, WeekEntry
from traen.schemas.plan_items import SCHEDULE_OWN_FIELDS


def _shown(entry: ItemRow, history: EntryHistory) -> dict[str, Any]:
    """What every view of an entry carries."""
    return {name: getattr(entry.item, name) for name in ("schedule_type", *SCHEDULE_OWN_FIELDS)} | history.shown(entry)


def _touch(entry: ItemRow, history: EntryHistory, *, today: dt.date) -> OwnTouch | None:
    versions = history.of(entry)
    if not versions:
        return None
    change = last_change(versions)
    return own_touch(change, [(called, history.said(text)) for called, text in was(change, versions[0].content)],
                     undo=before_change(versions, today=today) is not None)


def build_my_week(session: Session, *, as_of: dt.date) -> MyWeek:
    """The athlete's own week on their day ``as_of``: what stands and is not over, and what was taken out of it lately
    (``own_touch.REMOVED_SHOWN``) and can be brought back. An ended time per day cannot while another stands."""
    read = own_items(session)
    entries = sorted((row for row in read.rows if row.kind == "schedule" and not is_over(row.item, as_of)),
                     key=lambda row: in_order(row.item))
    history = entry_history(session, entries, kind="schedule")
    by_type: dict[str, list[WeekEntry]] = {"time": [], "fixed": [], "dates": []}
    for entry in entries:
        if entry.is_open:
            by_type[entry.item.schedule_type].append(WeekEntry(
                **_shown(entry, history), touched=_touch(entry, history, today=as_of)))
    removed = [RemovedEntry(**_shown(entry, history), **out) for entry in entries
               if (out := history.taken_out(entry, as_of=as_of)) is not None
               and not (entry.item.schedule_type == "time" and by_type["time"])]
    return MyWeek(time=next(iter(by_type["time"]), None), fixed=by_type["fixed"], dates=by_type["dates"],
                  removed=removed, unreadable=read.unreadable.count(("schedule", "standing")))
