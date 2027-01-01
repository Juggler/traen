"""The last change of what is the athlete's own in a plan item, across its revisions. Pure, over stored contents.

A goal's own part (``traen.plan.goal_own``), and an entry of the athlete's week (``traen.plan.schedule_own``) or of
their profile (``traen.plan.profile_own``), which is all theirs, are changed by the athlete in the app and by a coach
who records what they said. Either way the screen says who changed it last, when and what it was, and the athlete may
take that change back. Which fields are theirs is each module's; how a change is found in the revisions is here.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable, Mapping, Sequence
from itertools import pairwise
from typing import Any, Final, NamedTuple


class ItemVersion(NamedTuple):
    """One revision of an item: its number, who wrote it and when (naive UTC), its content as stored, and what its
    measures stood at then (its stamp), None where it has none."""

    revision: int
    author: str
    ts: dt.datetime
    content: Mapping[str, Any]
    stamp: dict[str, Any] | None = None


class OwnChange(NamedTuple):
    """The last change of the athlete's part of an item: who made it and when, the fields it changed and the item's
    content before it. With nothing changed since the item was first written, that writing: no field, and nothing
    before."""

    author: str
    ts: dt.datetime
    fields: tuple[str, ...]
    before: Mapping[str, Any] | None


#: The athlete's fields that differ between two contents of an item, before and after.
Changed = Callable[[Mapping[str, Any], Mapping[str, Any]], tuple[str, ...]]
#: The statuses the athlete moves an entry that is all theirs between; ``withdrawn`` is a write taken back.
ENTRY_STANDS: Final = frozenset({"standing", "ended"})


def changed_of(fields: Iterable[str], stands: frozenset[str], before: Mapping[str, Any],
               after: Mapping[str, Any]) -> tuple[str, ...]:
    """Which of ``fields`` differ between two contents of an item, in that order, with ``status`` last and only where
    it went from one of ``stands`` to another."""
    differs = tuple(name for name in fields if before.get(name) != after.get(name))
    stood, stands_now = before.get("status"), after.get("status")
    return (*differs, "status") if stood != stands_now and {stood, stands_now} <= stands else differs


def last_change(versions: Sequence[ItemVersion], changed: Changed) -> OwnChange:
    """The last change of the athlete's part of an item, over its ``versions``, the newest first."""
    for newer, older in pairwise(versions):
        if fields := changed(older.content, newer.content):
            return OwnChange(newer.author, newer.ts, fields, older.content)
    first = versions[-1]
    return OwnChange(first.author, first.ts, (), None)


def moved_since(versions: Sequence[ItemVersion], revision: int, changed: Changed) -> bool:
    """Whether the athlete's part of an item moved since ``revision``, the one their screen showed."""
    shown = next((version.content for version in versions if version.revision == revision), None)
    return shown is None or bool(changed(shown, versions[0].content))


def left_by(versions: Sequence[ItemVersion], status: str) -> ItemVersion:
    """The version that brought an item to the ``status`` it has now: the oldest of its latest run of it."""
    leaving = versions[0]
    for version in versions:
        if version.content.get("status") != status:
            break
        leaving = version
    return leaving


def said_day(value: str | None) -> str | None:
    """A stored day as the athlete reads it: "Sat 12 Jun 2027"."""
    if value is None:
        return None
    day = dt.date.fromisoformat(value)
    return f"{day:%a} {day.day} {day:%b} {day.year}"
