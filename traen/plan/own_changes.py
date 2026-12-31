"""The last change of what is the athlete's own in a plan item, across its revisions. Pure, over stored contents.

A goal's own part (``traen.plan.goal_own``) and an entry of the athlete's week, which is all theirs
(``traen.plan.schedule_own``), are changed by the athlete in the app and by a coach who records what they said. Either
way the screen says who changed it last, when and what it was, and the athlete may take that change back. Which fields
are theirs is each module's; how a change is found in the revisions is here.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping, Sequence
from itertools import pairwise
from typing import Any, NamedTuple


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
