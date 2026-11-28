"""Period bucketing for the windowed analytics reads (``distribution`` reads it).

A read that reports a metric per week or per month across a window has to answer one
question first: which buckets does this window contain, including the empty ones?
Reporting only the buckets that happen to hold an activity is how a chart silently
closes a gap the athlete took off — so the keys are generated from the window, not from
the data. ``distribution`` and ``benchmarks`` once carried byte-identical private
copies; a windowed read buckets by this one.
"""
from __future__ import annotations

import calendar
import datetime as dt

from traen.plan.dates import iso_week_of, monday_of, sunday_of


def generate_period_keys(start: dt.date, end: dt.date, aggregation: str) -> list[str]:
    """Every bucket start in ``[start, end]`` as an ISO date, oldest first.

    ``aggregation="week"`` buckets from the Monday on or before ``start``;
    anything else buckets by calendar month from ``start``'s first.
    """
    keys: list[str] = []
    if aggregation == "week":
        monday = monday_of(start)
        while monday <= end:
            keys.append(monday.isoformat())
            monday += dt.timedelta(weeks=1)
    else:
        d = start.replace(day=1)
        while d <= end:
            keys.append(d.isoformat())
            if d.month == 12:
                d = d.replace(year=d.year + 1, month=1)
            else:
                d = d.replace(month=d.month + 1)
    return keys


def compute_window(as_of: dt.date, lookback: int, aggregation: str) -> tuple[dt.date, dt.date]:
    """``(start, end)`` of the ``lookback`` weeks (Monday to the Sunday holding ``as_of``) or
    calendar months (``aggregation`` anything else) that end with ``as_of``'s."""
    if aggregation == "week":
        end = sunday_of(as_of)
        start = end - dt.timedelta(weeks=lookback) + dt.timedelta(days=1)
    else:
        _, last_day = calendar.monthrange(as_of.year, as_of.month)
        end = as_of.replace(day=last_day)
        m = as_of.month - (lookback - 1)
        y = as_of.year
        while m < 1:
            m += 12
            y -= 1
        start = dt.date(y, m, 1)
    return start, end


def period_label(key: str, aggregation: str) -> str:
    """A bucket's label: ``W45 (Nov 2–Nov 8)`` for a week key, ``Nov 2026`` for a month key."""
    d = dt.date.fromisoformat(key)
    if aggregation == "week":
        end = d + dt.timedelta(days=6)
        return f"W{int(iso_week_of(d)[6:])} ({d.strftime('%b')} {d.day}–{end.strftime('%b')} {end.day})"
    return d.strftime("%b %Y")
