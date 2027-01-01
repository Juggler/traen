"""What the Profile says of the athlete's own goals and entries beside their fields: who changed one last and how, who
took one out, and its texts in words."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Final, NamedTuple

from sqlalchemy.orm import Session

from traen.pages.dashboard._text import author_label
from traen.pages.dashboard.cited import cited_ids, cited_names, in_words
from traen.pages.dashboard.plan_page import SHOWN_KINDS
from traen.plan.items_read import ItemRow, item_versions
from traen.plan.own_changes import ItemVersion, OwnChange, left_by
from traen.schemas.dashboard import OwnTouch, OwnWas
from traen.schemas.plan_items import RETIRED_KINDS
from traen.timezone import athlete_day

#: How long an entry taken out can be brought back from the Profile. Memory keeps it for good.
REMOVED_SHOWN: Final = dt.timedelta(days=30)
#: The texts of an entry, which a coach may have cited an item or a session in.
_TEXTS: Final = ("title", "note")


def own_touch(change: OwnChange, was: Iterable[tuple[str, str | None]], *, undo: bool) -> OwnTouch:
    """Who made ``change`` and when, what each field it changed ``was``, and whether it can be taken back."""
    return OwnTouch(by=author_label(change.author), on=athlete_day(change.ts), added=change.before is None,
                    was=[OwnWas(label=called.capitalize(), text=text) for called, text in was], undo=undo)


class EntryHistory(NamedTuple):
    """The entries of one kind across their revisions (:func:`entry_history`). One without a revision, which the store
    never writes, would show no last change and take nothing else down."""

    versions: Mapping[str, Sequence[ItemVersion]]
    #: What an id that a text cites reads as (``cited.in_words``).
    names: Mapping[str, str]

    def of(self, entry: ItemRow) -> Sequence[ItemVersion]:
        return self.versions.get(entry.id, [])

    def said(self, text: str | None) -> str | None:
        return None if text is None else in_words(text, self.names)

    def shown(self, entry: ItemRow) -> dict[str, Any]:
        """What every view of an entry carries: its id, the revision a change of it names, and its texts in words."""
        return {"id": entry.id, "revision": entry.revision,
                **{name: self.said(getattr(entry.item, name)) for name in _TEXTS}}

    def taken_out(self, entry: ItemRow, *, as_of: dt.date) -> dict[str, Any] | None:
        """Who took an ended entry out and when (``by``, ``removed_on``); None once that is longer ago than
        :data:`REMOVED_SHOWN`."""
        if entry.is_open or not self.of(entry):
            return None
        out = left_by(self.of(entry), "ended")
        day = athlete_day(out.ts)
        return {"by": author_label(out.author), "removed_on": day} if as_of - day <= REMOVED_SHOWN else None


def entry_history(session: Session, entries: Sequence[ItemRow], *, kind: str) -> EntryHistory:
    """The :class:`EntryHistory` of ``entries``, all of ``kind``."""
    versions = item_versions(session, [entry.id for entry in entries])
    texts = [version.content.get(name) for revisions in versions.values() for version in revisions for name in _TEXTS]
    return EntryHistory(versions, cited_names(session, cited_ids(texts), shown=(*SHOWN_KINDS, *RETIRED_KINDS, kind)))
