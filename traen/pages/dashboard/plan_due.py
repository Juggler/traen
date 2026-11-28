"""The Plan page's due and gap rules: pure predicates over dates, no read.

They restate, for the page, what the brief (``traen.coach.items.brief``) lists as due and as gaps,
since a page may import neither the brief (it names the call recorder and reads check-ins) nor the
measure printers (``page-cache-reads``). ``tests/traen/pages/dashboard/test_plan_page.py`` holds
the two equal on one fixture, boundary days included: what the brief prints as due on or before
today and as coming due within ``COMING_DAYS`` is what the page marks overdue, due today and soon; a
goal no phase covers and a gap between two phases are the same ids. The page differs by design in
three places, each named in that test: it lists no ask and no check-in (the screen's "waits on you"
line comes from the client's own check-in read), and it looks for weeks without a role over the
current phase's coming weeks, where the brief looks four weeks ahead whatever the phase.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from typing import Literal

#: What falls due within these days after today is "soon" (the brief's ``COMING_DAYS``).
COMING_DAYS = 14

DueState = Literal["overdue", "today", "soon"]


def due_state(due_on: dt.date | None, today: dt.date, *, coming_days: int = COMING_DAYS) -> DueState | None:
    """An open item's place in the due list by its derived ``due_on``: before today is overdue, on
    today is due today, within ``coming_days`` after it is soon; None when it has no day or lies
    further out."""
    if due_on is None:
        return None
    if due_on < today:
        return "overdue"
    if due_on == today:
        return "today"
    if due_on <= today + dt.timedelta(days=coming_days):
        return "soon"
    return None


def current_phase(phases: Iterable[tuple[dt.date, dt.date, str]], today: dt.date) -> str | None:
    """The id of the phase whose ``starts_on`` … ``ends_on`` holds today (phases never overlap),
    the earliest id first when stored ones do."""
    holding = sorted(pid for start, end, pid in phases if start <= today <= end)
    return holding[0] if holding else None


def uncovered_goals(goals: Iterable[tuple[str, dt.date]], phases: Iterable[tuple[dt.date, dt.date, str]]) -> list[str]:
    """The ids of the goals whose day lies in no phase's span, by id."""
    spans = [(start, end) for start, end, _ in phases]
    return sorted(gid for gid, on in goals if not any(start <= on <= end for start, end in spans))


def phase_gaps(
    phases: Iterable[tuple[dt.date, dt.date, str]], today: dt.date,
) -> list[tuple[str, str, dt.date, dt.date]]:
    """Each gap of a day or more between two phases in date order whose last day is today or later
    (a gap stays listed until it has passed): ``(earlier id, later id, first day without a phase,
    last day)``."""
    ordered = sorted(phases)
    out: list[tuple[str, str, dt.date, dt.date]] = []
    for (_, end, first), (start, _, second) in zip(ordered, ordered[1:], strict=False):
        if (start - end).days > 1 and start - dt.timedelta(days=1) >= today:
            out.append((first, second, end + dt.timedelta(days=1), start - dt.timedelta(days=1)))
    return out


def weeks_without_role(iso_weeks: Iterable[str], set_weeks: Iterable[str]) -> list[str]:
    """The ISO weeks of ``iso_weeks`` that no ``set`` week item names, in order."""
    named = set(set_weeks)
    return [week for week in iso_weeks if week not in named]
