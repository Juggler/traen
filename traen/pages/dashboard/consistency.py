"""The consistency card (``cons.heatmap``): a GitHub-contributions-style calendar of daily load.

There is no streak: the voice guide bans streaks, and a streak counts rest days as breaks when they
are part of training (the redesign's §7).

Computed purely from the pre-fetched ``acts``. Every day is the ATHLETE'S: ``started_at`` reads back
naive UTC, and its own date put a session after local midnight on the day before (BH-61).
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

from traen.db.models import ActivityResult
from traen.pages.dashboard._card import nothing_yet
from traen.pages.dashboard._text import no_data
from traen.pages.dashboard.stats_context import StatsContext
from traen.schemas.dashboard import CardOption, HeatmapCell, HeatmapPlot, ViewPayload

#: A fixed 52 weeks, so the calendar reads like a year.
_DAYS = 52 * 7


def build_consistency_view(acts: list[ActivityResult], ctx: StatsContext) -> ViewPayload:
    as_of = ctx.today
    window_start = as_of - dt.timedelta(days=_DAYS - 1)

    # A "training day" is any day with >=1 activity in the window — even if the
    # session was unscored (load_score None) — so it never reads as a rest day.
    daily_load: dict[dt.date, float] = defaultdict(float)
    activity_days: set[dt.date] = set()
    for a in acts:
        day = ctx.day_of(a)
        if window_start <= day <= as_of:
            activity_days.add(day)
            daily_load[day] += a.load_score or 0.0
    if not activity_days:
        return nothing_yet(no_data("training load"))

    # value = summed load on training days (0.0 when sessions were unscored → rendered as the
    # faintest shade); None on rest days (no activity at all).
    cells: list[HeatmapCell] = []
    loads: list[float] = []
    for offset in range(_DAYS):
        day = window_start + dt.timedelta(days=offset)
        if day in activity_days:
            value = round(daily_load.get(day, 0.0), 1)
            cells.append(HeatmapCell(date=day.isoformat(), value=value))
            loads.append(value)
        else:
            cells.append(HeatmapCell(date=day.isoformat(), value=None))

    # vmax: the 95th percentile of daily load, so an outlier does not blow the scale.
    ordered = sorted(loads)
    vmax = ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]
    days = len(activity_days)
    return ViewPayload(options=[CardOption(
        key="all",
        value=str(days), unit="day" if days == 1 else "days", caption="with training, last 52 weeks",
        takeaway=(
            f"That is {100 * days / _DAYS:.0f}% of days, "
            f"at a mean of {sum(loads) / len(loads):.0f} TSS on those days."
        ),
        plot=HeatmapPlot(cells=cells, unit="load", vmax=vmax),
    )])
