"""What the athlete says of themselves on their Profile: their own limits, their preferences and their equipment, which
they edit there (``traen.coach.items.profile_edit``) and a coach writes only as they said it.

Each entry says who changed it last and what it was. Their shoes are not here: they have a list of their own, with how
far each has run (``traen.shoes``). What an injury or an illness sets stands with it
(``profile``); a clinician's rule that names neither is on the Plan. Both are the coach's to keep.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy.orm import Session

from traen.pages.dashboard.own_touch import EntryHistory, entry_history, own_touch
from traen.plan.items_read import ItemRow, own_items
from traen.plan.profile_own import before_change, in_order, last_change, was
from traen.schemas.dashboard import OwnTouch, ProfileEntries, ProfileEntry, RemovedProfileEntry


def _shown(entry: ItemRow, history: EntryHistory) -> dict[str, Any]:
    """What every view of an entry carries."""
    return {"profile_type": entry.item.profile_type, **history.shown(entry)}


def _touch(entry: ItemRow, history: EntryHistory) -> OwnTouch | None:
    versions = history.of(entry)
    if not versions:
        return None
    change = last_change(versions)
    return own_touch(change, [(called, history.said(text)) for called, text in was(change)],
                     undo=before_change(versions) is not None)


def build_profile_entries(session: Session, *, as_of: dt.date) -> ProfileEntries:
    """The entries of the athlete's profile on their day ``as_of``: those that stand, and those taken off it lately
    (``own_touch.REMOVED_SHOWN``), which can be brought back."""
    read = own_items(session)
    entries = sorted((row for row in read.rows if row.kind == "profile"),
                     key=lambda row: in_order(row.item, row.created_at))
    history = entry_history(session, entries, kind="profile")
    return ProfileEntries(
        standing=[ProfileEntry(**_shown(entry, history), touched=_touch(entry, history))
                  for entry in entries if entry.is_open],
        removed=[RemovedProfileEntry(**_shown(entry, history), **out) for entry in entries
                 if (out := history.taken_out(entry, as_of=as_of)) is not None],
        unreadable=read.unreadable.count(("profile", "standing")))
