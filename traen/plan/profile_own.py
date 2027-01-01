"""An entry of the athlete's own profile across its revisions, and a value they state of themselves, in words. Pure,
over the stored contents.

All of a ``profile`` entry is the athlete's (``traen.schemas.plan_items.ProfileFormat``), as all of their week is
(``traen.plan.schedule_own``): the last change is shown with who made it and what it was, whoever that was, and the
athlete may take it back. The Profile (``traen.pages.dashboard.profile_entries``) and the undo
(``traen.coach.items.profile_edit``) both read it here, so the screen offers no undo the write refuses.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from typing import Any, Final, get_args

from traen.plan import own_changes
from traen.plan.own_changes import ENTRY_STANDS, ItemVersion, OwnChange
from traen.schemas.plan_items import ProfileFormat, ProfileType

#: The order the entries are listed in: what binds the plan first, then how it is done, then what with.
TYPES: Final[tuple[ProfileType, ...]] = get_args(ProfileType)
#: Each field and what the athlete reads it as, in the order a change names them.
_NAMES: Final = {"profile_type": "type", "title": "name", "note": "note"}

#: The words that state a value of the athlete's and nothing else, by what a fact's ``declares`` calls it.
_VALUE_SAID: Final = {"born_on": "Born on: {}", "height_cm": "Height: {} cm", "weight_kg": "Weight: {} kg",
                      "resting_hr": "Resting HR: {} bpm", "hrv_ms": "HRV: {} ms"}


def value_said(name: str, value: Any) -> str:
    """The words that state a value and nothing else ("Height: 171.5 cm", "Born on: 1991-03-08")."""
    return _VALUE_SAID[name].format(f"{value:g}" if isinstance(value, int | float) else value)


def says_only_a_value(fact: Mapping[str, Any]) -> bool:
    """Whether a fact's stored content states a value the Profile shows and nothing else. A quote in the athlete's own
    words may say more beside it, so it stays one of their words."""
    declared = fact.get("declares")
    return (isinstance(declared, Mapping) and declared.get("name") in _VALUE_SAID
            and fact.get("quote") == value_said(declared["name"], declared.get("value")))


def in_order(entry: ProfileFormat, created_at: dt.datetime) -> tuple[int, dt.datetime]:
    """The key that lists entries: by type (:data:`TYPES`), then the oldest first, so a new one goes last and a new
    name moves nothing."""
    return TYPES.index(entry.profile_type), created_at


def changed_fields(before: Mapping[str, Any], after: Mapping[str, Any]) -> tuple[str, ...]:
    """The fields that differ between two contents of an entry, ``status`` last and only where it went from standing to
    ended or back."""
    return own_changes.changed_of(_NAMES, ENTRY_STANDS, before, after)


def last_change(versions: Sequence[ItemVersion]) -> OwnChange:
    """The last change of an entry, over its ``versions``, the newest first."""
    return own_changes.last_change(versions, changed_fields)


def before_change(versions: Sequence[ItemVersion]) -> dict[str, Any] | None:
    """The entry with its last change taken back. None where nothing was changed since it was first written."""
    change = last_change(versions)
    if change.before is None:
        return None
    return {**versions[0].content, **{name: change.before.get(name) for name in change.fields}}


def was(change: OwnChange) -> list[tuple[str, str | None]]:
    """What a change replaced, field by field: what the field is called and what it said ("type", "limit"; "name", "No
    hill runs"), None where it stated nothing. An entry removed or brought back is not here: its state says so."""
    return [(called, change.before.get(name)) for name, called in _NAMES.items() if name in change.fields]


def written(versions: Sequence[ItemVersion]) -> dt.datetime:
    """When the entry first said what it says now, over its ``versions``, the newest first. Taking it out, bringing it
    back and confirming it are writes that say nothing new, and a change taken back leaves the day it had: the last
    write is no record of when something was said (E-S127)."""
    now = versions[0].content
    return next(version.ts for version in reversed(versions)
                if all(version.content.get(name) == now.get(name) for name in _NAMES))


def reason(before: Mapping[str, Any], after: Mapping[str, Any], *, undoing: bool = False) -> str:
    """Why the athlete's own write was made, for its revision: a coach reads it in the brief's changes, the athlete in
    Memory. A text is named alone, since the revision before holds its words: "Changed on the Profile: type (was
    limit), note."."""
    fields = changed_fields(before, after)
    did = ("Undone" if undoing else "Changed") if "status" not in fields else (
        "Removed" if after.get("status") == "ended" else "Brought back")
    named = ", ".join(f"{called} (was {before.get(name)})" if name == "profile_type" else called
                      for name, called in _NAMES.items() if name in fields)
    return f"{did} on the Profile{f': {named}' if named else ''}."
