"""An entry of the athlete's own week across its revisions, in words. Pure, over the stored contents.

All of a ``schedule`` entry is the athlete's (``traen.schemas.plan_items.ScheduleFormat``): a coach writes one only to
record what they said. So the last change is shown with who made it and what it was, whoever that was, and the athlete
may take it back. The Profile (``traen.pages.dashboard.schedule``) and the undo (``traen.coach.items.schedule_edit``)
both read it here, so the screen offers no undo the write refuses.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from typing import Any, Final

from traen.plan import own_changes
from traen.plan.dates import WEEKDAY_CODES, WEEKDAY_INDEX, WEEKDAY_NAMES
from traen.plan.my_week import time_text, week_text
from traen.plan.own_changes import ItemVersion, OwnChange, said_day
from traen.schemas.plan_items import USUAL_TIME

#: The statuses the athlete moves an entry between; ``withdrawn`` is a write taken back.
STANDS: Final = frozenset({"standing", "ended"})
#: Each field and what the athlete reads it as, in the order a change names them: the texts last.
_NAMES: Final = {
    "day_minutes": "time per day", "weekday": "day", "sport": "sport", "starts_on": "first day", "ends_on": "last day",
    "when": "when", "minutes": "length", "sports_closed": "can't do", "coached": "with a coach", "title": "name",
    "note": "note",
}
#: The texts, which a write's reason names alone: the revision holds their words.
_TEXTS: Final = frozenset({"title", "note", "when"})


def changed_fields(before: Mapping[str, Any], after: Mapping[str, Any]) -> tuple[str, ...]:
    """The fields that differ between two contents of an entry, ``status`` last and only where it went from standing to
    ended or back."""
    differs = [name for name in _NAMES if before.get(name) != after.get(name)]
    stood, stands = before.get("status"), after.get("status")
    return (*differs, "status") if stood != stands and {stood, stands} <= STANDS else tuple(differs)


def last_change(versions: Sequence[ItemVersion]) -> OwnChange:
    """The last change of an entry, over its ``versions``, the newest first."""
    return own_changes.last_change(versions, changed_fields)


def before_change(versions: Sequence[ItemVersion], *, today: dt.date) -> dict[str, Any] | None:
    """The entry with its last change taken back. None where that cannot be: nothing was changed since it was first
    written, it was of another type before, or its last day would then lie before ``today``."""
    now, change = versions[0].content, last_change(versions)
    if change.before is None or change.before.get("schedule_type") != now.get("schedule_type"):
        return None
    back = {**now, **{name: change.before.get(name) for name in change.fields}}
    return None if days_past(back, today) else back


def days_past(content: Mapping[str, Any], today: dt.date) -> bool:
    """Whether the last day a stored entry states lies before ``today``."""
    return content.get("ends_on") is not None and dt.date.fromisoformat(content["ends_on"]) < today


def said(name: str, content: Mapping[str, Any]) -> str | None:
    """One field of an entry in words: "Mon to Fri 1 h", "Tuesday", "1:15 h", a text as it is; None for none."""
    value = content.get(name)
    if name == "coached":
        return "yes" if value else "no"
    if value is None or value in ([], {}):
        return None
    if name == "day_minutes":
        return week_text(value)
    if name == "minutes":
        return "as usual" if value == USUAL_TIME else time_text(value)
    if name == "weekday":
        return WEEKDAY_NAMES[WEEKDAY_INDEX[value]]
    if name == "sports_closed":
        return ", ".join(value)
    return said_day(value) if name in ("starts_on", "ends_on") else str(value)


def _was(change: Mapping[str, Any], after: Mapping[str, Any], name: str) -> str | None:
    """What a field said before a change of it. Of a week's time, the days that moved alone: "Tue 45 min"."""
    if name != "day_minutes":
        return said(name, change)
    before, now = change.get(name) or {}, after.get(name) or {}
    return week_text({code: before.get(code) for code in WEEKDAY_CODES if before.get(code) != now.get(code)}) or None


def _called(name: str, content: Mapping[str, Any]) -> str:
    """What the athlete reads a field as; a stretch's minutes are its time per day."""
    return "time per day" if name == "minutes" and content.get("schedule_type") == "dates" else _NAMES[name]


def was(change: OwnChange, after: Mapping[str, Any]) -> list[tuple[str, str | None]]:
    """What a change replaced, field by field: what the field is called and what it said ("time per day",
    "Tue 45 min"), None where it stated nothing. ``after`` is the entry as the change left it. An entry removed or
    brought back is not here: its state says so."""
    return [(_called(name, after), _was(change.before, after, name)) for name in _NAMES if name in change.fields]


def reason(before: Mapping[str, Any], after: Mapping[str, Any], *, undoing: bool = False) -> str:
    """Why the athlete's own write was made, for its revision: a coach reads it in the brief's changes, the athlete in
    Memory. "Changed on the Profile: last day (was Sun 4 Apr 2027), note."."""
    fields = changed_fields(before, after)
    did = ("Undone" if undoing else "Changed") if "status" not in fields else (
        "Removed" if after.get("status") == "ended" else "Brought back")
    named = [_called(name, after) if name in _TEXTS
             else f"{_called(name, after)} (was {_was(before, after, name) or 'not set'})"
             for name in _NAMES if name in fields]
    return f"{did} on the Profile{': ' if named else ''}{', '.join(named)}."
