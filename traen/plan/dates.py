"""Plan dates at the tool boundary: an ISO date in, the stored ``(iso_week, day)`` out, and back.

The tools take and return ISO dates (the MCP pivot; ``wiki/architecture.md``,
"Tool rules"). Storage keeps the pair it has always kept: a session row's
``iso_week`` and its ``day`` — a weekday code (``mon`` … ``sun``) for every session this
boundary places, or, on some older rows, an ISO date inside that week.

**A stored ``day`` is never rewritten.** A session that keeps its date keeps its stored
pair byte for byte (:func:`storage_pair`), so a faithful resubmission of a past or done
session stores what it held and is no change to the past/done guard, which compares the
stored content (``traen.coach.past_guard.touch``); only a session that moves to another
date is stored under the pair of its new date.

The ISO-week and Monday computations in ``traen/`` are the functions below, but the overview
brief's own few, since it imports nothing under ``traen.plan`` (the check's allowlist names them).
``iso-week-home`` stops the usual copies (an ``isocalendar()``, a ``timedelta`` off ``weekday()``,
a weekday table read by ``weekday()``, a ``-W`` label built by hand), not every spelling: an
``isoweekday()`` or a ``%G-W%V`` strftime passes it, so a reviewer still looks for those. A
``schemas`` module may import this one, a leaf.

Pure: standard library only.
"""

from __future__ import annotations

import datetime as dt
import re

from traen.refusal import Refused

#: The stored weekday codes, Monday first — ``PlannedSession.day``'s vocabulary.
WEEKDAY_CODES: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

#: A weekday code's 0-6 index, as ``date.weekday()`` counts (mon = 0).
WEEKDAY_INDEX: dict[str, int] = {code: index for index, code in enumerate(WEEKDAY_CODES)}

#: The weekday names a view prints, Monday first, and their three-letter abbreviations.
WEEKDAY_NAMES: tuple[str, ...] = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
WEEKDAY_ABBRS: tuple[str, ...] = tuple(name[:3] for name in WEEKDAY_NAMES)
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def iso_week_of(day: dt.date) -> str:
    """The ISO week (``YYYY-Www``) that holds ``day``."""
    iso = day.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def week_monday(iso_week: str) -> dt.date:
    """The Monday of an ISO week label like ``2026-W42``; a ``ValueError`` for a week that
    does not exist (``2026-W54``) or a label of another shape."""
    year, week = iso_week.split("-W")
    return dt.date.fromisocalendar(int(year), int(week), 1)


def week_span(iso_week: str) -> tuple[dt.date, dt.date]:
    """The Monday and the Sunday of an ISO week label."""
    monday = week_monday(iso_week)
    return monday, monday + dt.timedelta(days=6)


def monday_of(day: dt.date) -> dt.date:
    """The Monday of the ISO week holding ``day``: the bucket every weekly series counts into."""
    return day - dt.timedelta(days=day.weekday())


def sunday_of(day: dt.date) -> dt.date:
    """The Sunday of the ISO week holding ``day``."""
    return monday_of(day) + dt.timedelta(days=6)


def iso_weeks_between(start: dt.date, end: dt.date) -> list[str]:
    """The ISO weeks holding a day of ``start`` … ``end``, oldest first; none when ``end`` is
    before ``start``."""
    if end < start:
        return []
    weeks, monday = [], monday_of(start)
    while monday <= end:
        weeks.append(iso_week_of(monday))
        monday += dt.timedelta(days=7)
    return weeks


def iso_weeks_back(end_iso_week: str, count: int) -> list[str]:
    """The ``count`` ISO weeks ending with (and holding) ``end_iso_week``, oldest first."""
    monday = week_monday(end_iso_week)
    return [iso_week_of(monday - dt.timedelta(weeks=back)) for back in range(count - 1, -1, -1)]


def weekday_code(day: dt.date) -> str:
    """The stored weekday code of ``day`` (``mon`` … ``sun``)."""
    return WEEKDAY_CODES[day.weekday()]


def weekday_name(day: dt.date) -> str:
    """``day``'s weekday as a view prints it (``Monday`` … ``Sunday``)."""
    return WEEKDAY_NAMES[day.weekday()]


def weekday_abbr(day: dt.date) -> str:
    """``day``'s weekday, abbreviated (``Mon`` … ``Sun``)."""
    return WEEKDAY_ABBRS[day.weekday()]


def session_date(iso_week: str, day: str) -> dt.date:
    """A stored session's calendar date, from its week and its ``day`` (a weekday code,
    or an ISO date inside the week)."""
    index = WEEKDAY_INDEX.get(day)
    if index is not None:
        return week_monday(iso_week) + dt.timedelta(days=index)
    return dt.date.fromisoformat(day)


def storage_pair(day: dt.date, stored: tuple[str, str] | None = None) -> tuple[str, str]:
    """The ``(iso_week, day)`` a session dated ``day`` is stored under.

    ``stored`` is the session's pair on record, when it has one. If it already names
    ``day`` it is returned verbatim — a weekday code stays a weekday code, a legacy ISO
    date stays an ISO date (see the module docstring). Otherwise the session is placed by its new date: the ISO
    week that holds it and the weekday code."""
    if stored is not None:
        iso_week, stored_day = stored
        if stored_day is not None and session_date(iso_week, stored_day) == day:
            return iso_week, stored_day
    return iso_week_of(day), weekday_code(day)


def parse_iso_date(value: object, *, what: str) -> dt.date:
    """``value`` as a calendar date: a ``date`` (an unquoted YAML date), or a string
    ``YYYY-MM-DD``. Anything else — a weekday code, a datetime, another format — is
    refused, naming ``what``, because without a week a weekday names no day."""
    if isinstance(value, dt.datetime):
        raise Refused(f"{what} must be a date (YYYY-MM-DD), not a date and time: {value.isoformat()}")
    if isinstance(value, dt.date):
        return value
    text = str(value).strip() if value is not None else ""
    if _ISO_DATE.match(text):
        try:
            return dt.date.fromisoformat(text)
        except ValueError:
            pass
    hint = " — a weekday names no day on its own" if text.lower() in WEEKDAY_INDEX else ""
    raise Refused(f"{what} must be an ISO date (YYYY-MM-DD), got {text!r}{hint}")
