"""The range row (3m, 6m, 1y, 2y): which ranges a card offers, and the words a sentence names one by.

A card opens on today's window, its default range, and each card keeps the window it always had for
it (twelve weeks of load history, 26 weeks of bars, 90 nights), so its spans are in its own unit and
the default's is unchanged. Ranges up to the default are offered whenever the card has data; a
longer one only where the card's data reaches its start, give or take a week. A row of fewer than two
ranges is not drawn, and the card then shows its default window alone.

The plot is built once, at the longest range offered, and the client draws the part that starts
where the chosen range does; the number and sentence of each range are built here, on the server
(D27).
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from traen.schemas.dashboard import CardOption, OptionText, RangeChip

RANGE_KEYS: tuple[str, ...] = ("3m", "6m", "1y", "2y")
#: A range as a sentence names it: "in the last 6 months".
RANGE_WORDS = {"3m": "3 months", "6m": "6 months", "1y": "12 months", "2y": "2 years"}
#: A range before a noun: "the 6-month mean".
RANGE_ADJECTIVE = {"3m": "3-month", "6m": "6-month", "1y": "12-month", "2y": "2-year"}
#: How close to a range's start a card's first data must come for the range to count as reached.
REACH_GRACE = dt.timedelta(days=7)

#: Weeks, through the current one: the bar and weekly-trend cards (6m is their 26 weeks).
WEEKS = {"3m": 13, "6m": 26, "1y": 52, "2y": 104}
#: Days, through today: the night and reading cards (3m is the body's 90 nights, 6m weight's 180).
DAYS = {"3m": 90, "6m": 180, "1y": 365, "2y": 730}


def week_starts(this_monday: dt.date, weeks: dict[str, int] = WEEKS) -> dict[str, dt.date]:
    """Each range's first Monday, for a range of N weeks through the current one."""
    return {key: this_monday - dt.timedelta(weeks=n - 1) for key, n in weeks.items()}


def day_starts(today: dt.date, days: dict[str, int] = DAYS) -> dict[str, dt.date]:
    """Each range's first day, for a range of N days through today."""
    return {key: today - dt.timedelta(days=n - 1) for key, n in days.items()}


def offered(starts: dict[str, dt.date], default: str, earliest: dt.date | None) -> list[str]:
    """The ranges a card offers, shortest first: those up to its default, and each longer one its data
    reaches. Empty for a card with no data, or with fewer than two ranges to choose between."""
    if earliest is None:
        return []
    ranked = list(starts)
    keys = [
        key for key in ranked
        if ranked.index(key) <= ranked.index(default) or earliest <= starts[key] + REACH_GRACE
    ]
    return keys if len(keys) >= 2 else []


def range_row(starts: dict[str, dt.date], keys: list[str]) -> list[RangeChip]:
    return [RangeChip(key=key, start=starts[key]) for key in keys]


def longest(keys: list[str], default: str) -> str:
    """The range a card's plot is built at: its longest offered, or its default with no row."""
    return keys[-1] if keys else default


def with_ranges(
    option: CardOption, keys: list[str], default: str, text: Callable[[str], OptionText],
) -> CardOption:
    """``option`` with its words at the default range, and at each other offered range where they
    differ (``CardOption.by_range``)."""
    own = text(default)
    by_range = {}
    for key in keys:
        if key == default:
            continue
        words = text(key)
        if words != own:
            by_range[key] = words
    return option.model_copy(update={
        "value": own.value, "unit": own.unit, "caption": own.caption, "takeaway": own.takeaway,
        "by_range": by_range,
    })
