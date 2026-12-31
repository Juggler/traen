"""The Profile's My week: what the athlete can do when, which they edit there
(``traen.coach.items.schedule_edit``) and a coach writes only as they said it.

Their time per day, the sessions tied to a weekday, and the stretches of days that are not over. What an entry
means for a day is ``traen.plan.my_week``'s; the Calendar says where a planned day falls outside it. Everything
here is in the athlete's own terms, so each entry says who changed it last and what it was.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from typing import Any, Final

from sqlalchemy.orm import Session

from traen.pages.dashboard._text import author_label
from traen.pages.dashboard.cited import cited_ids, cited_names, in_words
from traen.pages.dashboard.own_touch import own_touch
from traen.pages.dashboard.plan_page import SHOWN_KINDS
from traen.plan.items_read import ItemRow, item_versions, own_items
from traen.plan.my_week import in_order, is_over
from traen.plan.own_changes import ItemVersion, left_by
from traen.plan.schedule_own import before_change, last_change, was
from traen.schemas.dashboard import MyWeek, OwnTouch, RemovedEntry, WeekEntry
from traen.schemas.plan_items import RETIRED_KINDS, SCHEDULE_OWN_FIELDS
from traen.timezone import athlete_day

#: How long an entry taken out of the week can be brought back from there. Memory keeps it for good.
REMOVED_SHOWN: Final = dt.timedelta(days=30)


#: The texts of an entry a coach may have cited an item or a session in.
_TEXTS: Final = ("title", "note")


def _said(text: str | None, names: Mapping[str, str]) -> str | None:
    return None if text is None else in_words(text, names)


def _shown(entry: ItemRow, names: Mapping[str, str]) -> dict[str, Any]:
    """What every view of an entry carries, its texts in words (``cited.in_words``)."""
    said = {name: getattr(entry.item, name) for name in ("schedule_type", *SCHEDULE_OWN_FIELDS)}
    return {**said, **{name: _said(said[name], names) for name in _TEXTS}, "id": entry.id, "revision": entry.revision}


def _touch(versions: Sequence[ItemVersion], names: Mapping[str, str], *, today: dt.date) -> OwnTouch | None:
    if not versions:
        return None
    change = last_change(versions)
    return own_touch(change, [(called, _said(text, names)) for called, text in was(change, versions[0].content)],
                     undo=before_change(versions, today=today) is not None)


def build_my_week(session: Session, *, as_of: dt.date) -> MyWeek:
    """The athlete's own week on their day ``as_of``: what stands and is not over, and what was taken out in the last
    :data:`REMOVED_SHOWN` and can be brought back. An ended time per day cannot while another stands."""
    read = own_items(session)
    entries = sorted((row for row in read.rows if row.kind == "schedule" and not is_over(row.item, as_of)),
                     key=lambda row: in_order(row.item))
    # Every entry has its revisions; one without any would show no last change, and take nothing else down.
    versions = item_versions(session, [entry.id for entry in entries])
    texts = [version.content.get(name) for revisions in versions.values() for version in revisions for name in _TEXTS]
    names = cited_names(session, cited_ids(texts), shown=(*SHOWN_KINDS, *RETIRED_KINDS, "schedule"))
    by_type: dict[str, list[WeekEntry]] = {"time": [], "fixed": [], "dates": []}
    for entry in entries:
        if entry.is_open:
            by_type[entry.item.schedule_type].append(WeekEntry(
                **_shown(entry, names), touched=_touch(versions.get(entry.id, []), names, today=as_of)))
    removed = []
    for entry in entries:
        if entry.is_open or not versions.get(entry.id) or (entry.item.schedule_type == "time" and by_type["time"]):
            continue
        out = left_by(versions[entry.id], "ended")
        if as_of - athlete_day(out.ts) <= REMOVED_SHOWN:
            removed.append(RemovedEntry(**_shown(entry, names), by=author_label(out.author),
                                        removed_on=athlete_day(out.ts)))
    return MyWeek(time=next(iter(by_type["time"]), None), fixed=by_type["fixed"], dates=by_type["dates"],
                  removed=removed, unreadable=read.unreadable.count("standing"))
