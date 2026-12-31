"""What of a goal is the athlete's own, across its revisions: pure, over the stored contents.

A goal has two owners. Its name, day, priority, target and target time (``GOAL_OWN_FIELDS``), and whether it still
stands, are the athlete's; the rest is the coach's. The athlete's part is shown with who changed it last and what it
was, whoever that was: a coach records there what the athlete told it, and the athlete may take that back. The Profile
(``traen.pages.dashboard.goals``) and the undo (``traen.coach.items.goal_edit``) both read the last change here, so the
screen offers no undo the write refuses.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping, Sequence
from itertools import pairwise
from typing import Any, Final, NamedTuple

from traen.clock_text import clock_text
from traen.schemas.plan_items import GOAL_OWN_FIELDS

#: The statuses the athlete moves a goal between. The others say how it ended, which a coach records.
STANDS: Final = frozenset({"planned", "dropped"})
#: The athlete's part of a goal, whole.
OWN: Final = (*GOAL_OWN_FIELDS, "status")
#: The athlete's fields and what each is called, in the order a change names them: the texts last.
_NAMES: Final = {"on": "day", "priority": "priority", "target_time_s": "target time", "title": "name",
                 "target": "target"}
#: The fields named alone in a write's reason: the revision holds their words.
_TEXTS: Final = frozenset({"title", "target"})


class GoalVersion(NamedTuple):
    """One revision of a goal: its number, who wrote it and when (naive UTC), its content as stored, and what the goal's
    measures stood at then (its stamp), None where it has none."""

    revision: int
    author: str
    ts: dt.datetime
    content: Mapping[str, Any]
    stamp: dict[str, Any] | None = None


class OwnChange(NamedTuple):
    """The last change of the athlete's part of a goal: who made it and when, the fields it changed and the goal's
    content before it. With nothing changed since the goal was first written, that writing: no field, and nothing
    before."""

    author: str
    ts: dt.datetime
    fields: tuple[str, ...]
    before: Mapping[str, Any] | None


def changed_fields(before: Mapping[str, Any], after: Mapping[str, Any]) -> tuple[str, ...]:
    """The athlete's fields that differ between two contents of a goal, ``status`` last and only where the goal went
    from planned to dropped or back. A field the format gained since a content was stored reads as not stated."""
    differs = [name for name in GOAL_OWN_FIELDS if before.get(name) != after.get(name)]
    stood, stands = before.get("status"), after.get("status")
    return (*differs, "status") if stood != stands and {stood, stands} <= STANDS else tuple(differs)


def last_change(versions: Sequence[GoalVersion]) -> OwnChange:
    """The last change of the athlete's part of a goal, over its ``versions``, the newest first."""
    for newer, older in pairwise(versions):
        if fields := changed_fields(older.content, newer.content):
            return OwnChange(newer.author, newer.ts, fields, older.content)
    first = versions[-1]
    return OwnChange(first.author, first.ts, (), None)


def dropped_by(versions: Sequence[GoalVersion]) -> GoalVersion:
    """The version that dropped a goal which is dropped now: the oldest of its latest run of dropped ones."""
    dropping = versions[0]
    for version in versions:
        if version.content.get("status") != "dropped":
            break
        dropping = version
    return dropping


def day_is_over(fields: Iterable[str], after: Mapping[str, Any], today: dt.date) -> bool:
    """Whether a change of ``fields`` is one a goal cannot take because its day, as it is ``after``, lies before
    ``today``: to stand on that day, or to be dropped, since it could not be brought back and how a race went is the
    coach's to record. The rest of a goal whose day has passed can still be corrected."""
    moved = "status" in fields or ("on" in fields and after.get("status") == "planned")
    return moved and after.get("on") is not None and dt.date.fromisoformat(after["on"]) < today


def before_change(versions: Sequence[GoalVersion], *, today: dt.date) -> dict[str, Any] | None:
    """The goal's newest content with the last change of the athlete's part taken back, the coach's part as it is now.
    None where that cannot be: nothing was changed since the goal was first written, it was of another type before,
    or its day is past (:func:`day_is_over`)."""
    now, change = versions[0].content, last_change(versions)
    if change.before is None or change.before.get("goal_type", "event") != now.get("goal_type", "event"):
        return None
    back = {**now, **{name: change.before.get(name) for name in change.fields}}
    return None if day_is_over(change.fields, back, today) else back


def said(name: str, value: Any) -> str | None:
    """One of the athlete's fields in words: "Sat 12 Jun 2027", "5:10:00", a text as it is; None for none."""
    if value is None:
        return None
    if name == "target_time_s":
        return clock_text(value, hours=True)
    if name == "on":
        day = dt.date.fromisoformat(value)
        return f"{day:%a} {day.day} {day:%b} {day.year}"
    return str(value)


def was(change: OwnChange) -> list[tuple[str, str | None]]:
    """What a change replaced, field by field: what the field is called and what it said ("day", "Sat 12 Jun 2027"),
    None where it stated nothing. A goal dropped or brought back is not here: the goal's state says so."""
    return [(called, said(name, change.before.get(name))) for name, called in _NAMES.items() if name in change.fields]


def reason(before: Mapping[str, Any], after: Mapping[str, Any], *, undoing: bool = False) -> str:
    """Why the athlete's own write was made, for its revision: a coach reads it in the brief's changes, the athlete in
    Memory. "Changed on the Profile: day (was Sat 12 Jun 2027), target time (was none), target."."""
    fields = changed_fields(before, after)
    did = ("Undone" if undoing else "Changed") if "status" not in fields else (
        "Dropped" if after.get("status") == "dropped" else "Brought back")
    named = [called if name in _TEXTS else f"{called} (was {said(name, before.get(name)) or 'none'})"
             for name, called in _NAMES.items() if name in fields]
    return f"{did} on the Profile{': ' if named else ''}{', '.join(named)}."
