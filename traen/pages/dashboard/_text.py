"""Shared athlete-facing copy for dashboard builders.

A view with nothing to show still has to say something, and what it says is the
athlete's entire experience of that panel. Six builders had written this sentence
out privately. Five agreed; ``consistency.py`` had dropped a word, so one panel
told the athlete "No training load data in this window" while the panel beside it
said "No zone data yet in this window" — the same emptiness reported as two
different states. One helper is what keeps a wording change reaching every view
at once.

A view that reads the PLAN (plan completion) says something else when it is empty:
that is not missing DATA, it is a missing PLAN, and the sentence points at the plan
rather than at the window — ``no_plan``.

Who made a change reads one closed set of labels (``author_label``). The rest is how a card
prints a number, by ``DESIGN.md``'s micro-formatting: a date as
"Sat 10 Oct", a true minus, and a duration in minutes under an hour and h:mm from one.
"""
from __future__ import annotations

import datetime as dt

from traen.clock_text import clock_text

_MINUS = "−"

#: What a threshold view says when the threshold read failed (m003 ARCH-005): the threshold
#: history card, the zone tables and a goal measured by a threshold. A degraded page is stored until the
#: athlete's data version moves or the day turns, so it states what happened and promises no time.
THRESHOLDS_UNREADABLE = "Your thresholds couldn't be read when this page was built."


def no_data(metric: str) -> str:
    """The empty-state takeaway for a view whose window holds no ``metric``."""
    return f"No {metric} data yet in this window."


def no_plan(label: str) -> str:
    """The empty-state takeaway for a view with no plan behind it. It points at the
    plan, because waiting for data would never fill it."""
    return f"No {label} yet — build or update your plan to fill it."


def lead_order(count: int) -> list[tuple[int, bool]]:
    """The periods a card may speak for, in the order it tries them: each whole period from the
    newest back, then the one still running, the last, marked as such (it is said "so far")."""
    return [(i, False) for i in range(count - 2, -1, -1)] + ([(count - 1, True)] if count else [])


def day_label(d: dt.date) -> str:
    """"Sat 10 Oct" — the date form the takeaways use."""
    return f"{d:%a} {d.day} {d:%b}"


def day_span(first: dt.date, last: dt.date, *, today: dt.date) -> str:
    """Days ``first`` to ``last`` as the screens write a span (``DESIGN.md``'s ranges, ``dates.js``'
    ``dayRange``): "8–11 Dec", "28 Nov – 2 Dec", one day as its label ("Tue 8 Dec"). A year is named
    where it is not ``today``'s: "8–11 Mar 2025", "30 Dec 2025 – 2 Jan", and one day's year takes its
    weekday's place ("8 Dec 2025"), so a card's sentence is no longer in January than in December."""
    year = f" {last.year}" if last.year != today.year else ""
    if first == last:
        return f"{first.day} {first:%b}{year}" if year else day_label(first)
    if (first.year, first.month) == (last.year, last.month):
        return f"{first.day}–{last.day} {last:%b}{year}"
    lead = f"{first.day} {first:%b}" + (f" {first.year}" if first.year != last.year else "")
    return f"{lead} – {last.day} {last:%b}{year}"


def latest_caption(day: dt.date, today: dt.date) -> str:
    """Under a number that is a sparse measure's newest reading."""
    return "Latest reading, today" if day == today else f"Latest reading, {day_label(day)}"


def signed(value: float, digits: int = 0) -> str:
    """"+2.4" / "−1.1" with a true minus, and a bare "0" for nothing."""
    text = f"{abs(value):.{digits}f}"
    if float(text) == 0:
        return text
    return ("+" if value > 0 else _MINUS) + text


def duration_parts(minutes: float) -> tuple[str, str]:
    """A duration as a card's number and unit: ("45", "min") under an hour, ("1:30", "h") from one."""
    whole = round(minutes)
    if whole < 60:
        return str(whole), "min"
    return f"{whole // 60}:{whole % 60:02d}", "h"


def duration_text(minutes: float) -> str:
    """A duration read on its own carries its unit: "45 min", "1:30 h"."""
    value, unit = duration_parts(minutes)
    return f"{value} {unit}"


def km_text(km: float) -> str:
    """A distance's number: a tenth under 10 km, where a swim's week lives ("2.5"), and whole from
    there ("42", "1,204"). The chart kit writes its axis and readout the same way (``units.js``'s
    ``km``)."""
    return f"{km:.1f}" if round(km, 1) < 10 else f"{km:,.0f}"


def pace_parts(speed: float, sport: str) -> tuple[str, str]:
    """A speed in m/s as a card's number and unit: ("4:18", "/km"), ("1:38", "/100 m")."""
    per, unit = (100.0, "/100 m") if sport == "swim" else (1000.0, "/km")
    return clock_text(per / speed), unit


def measure_parts(value: float, unit: str, sport: str) -> tuple[str, str]:
    """A threshold or best effort as a card's number and unit: watts, or a speed as its pace."""
    return (f"{value:,.0f}", "W") if unit == "W" else pace_parts(value, sport)


def anchor_words(anchor: str) -> str:
    """"5km" → "5 km", "20min" → "20 min", "1mile" → "1 mile"."""
    digits = len(anchor) - len(anchor.lstrip("0123456789"))
    return f"{anchor[:digits]} {anchor[digits:]}" if 0 < digits < len(anchor) else anchor


#: Who made a change, as the session page's changes and the Plan page's change list name them: one
#: closed table from the stored ``author`` (a surface name) to a short label. ``mcp`` reads as the
#: dashboard names the athlete's assistant elsewhere ("your Claude": the Notifications and Shoes
#: copy). The values are the ones production's ``plan_revisions`` hold for sessions (a counts-only
#: read, 2026-11-19; a plan item's revision takes the same, the D166 carry-over's having written ``operator``),
#: and where each came from:
#: ``mcp`` the athlete's own Claude on /mcp (``traen.app.surface.write_author``); ``coach`` the
#: in-app coach chat that came back on 2026-12-20 (``traen.chat``, D298); ``chatgpt`` and
#: ``codex`` another vendor's assistant that wrote the plan before the plugin; ``interactive`` the
#: in-app coach chat and ``routine:<name>`` its scheduled routines (the in-app agents removed on
#: 2026-10-29); ``human``, ``owner``, ``operator`` and ``cli`` a person through the command line. The
#: athlete's own change of a goal on their Profile is ``dashboard`` (``traen.app.goals_api``).
AUTHOR_LABELS = {
    "dashboard": "You",
    "mcp": "Your Claude",
    "coach": "In-app coach",
    "chatgpt": "Another assistant",
    "codex": "Another assistant",
    "interactive": "Earlier in-app coach",
    "routine": "Earlier in-app coach",
    "human": "By hand",
    "owner": "By hand",
    "operator": "By hand",
    "cli": "By hand",
}
#: A routine's author names the routine after this prefix (``routine:weekly``).
ROUTINE_PREFIX = "routine:"
#: Any other stored author (the tests' ``test`` seeds among them): neutral, never the raw value.
OTHER_AUTHOR = "Other source"


def author_label(author: str | None) -> str:
    """The short label for a stored author; one the table does not hold reads ``OTHER_AUTHOR``."""
    if (author or "").startswith(ROUTINE_PREFIX):
        return AUTHOR_LABELS["routine"]
    return AUTHOR_LABELS.get(author or "", OTHER_AUTHOR)
