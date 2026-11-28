"""The Stats payload's compact plots read back as rows, for a test to assert on.

A long series travels as columns from a start (``traen.schemas.dashboard``), and no builder,
route or screen reads one back as rows, so the read-back lives here, with the tests that use it.
Each row is the plot's own value, built as it is (``model_construct``), not validated again, as
``WeekBarsPlot.bars`` builds its weeks (the one read-back a builder uses).
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict

from traen.schemas.dashboard import CardOption, IntensityWeeksPlot, LoadDay, LoadSeries, OptionText, TrendPlot


class IntensityWeek(BaseModel):
    """A week's minutes in the three domains, plus the minutes with no zone data."""

    model_config = ConfigDict(extra="forbid")
    start: dt.date
    state: Literal["past", "current"]
    low: float = 0.0
    moderate: float = 0.0
    high: float = 0.0
    unread: float = 0.0


class TrendPoint(BaseModel):
    """One reading of a trend; None where the line breaks."""

    model_config = ConfigDict(extra="forbid")
    date: dt.date
    value: float | None = None


def load_days(series: LoadSeries) -> list[LoadDay]:
    """A load series' days, from its ``start``; none without one."""
    if series.start is None:
        return []
    return [
        LoadDay.model_construct(date=series.start + dt.timedelta(days=i), ctl=c, atl=a, tsb=t)
        for i, (c, a, t) in enumerate(zip(series.ctl, series.atl, series.tsb, strict=True))
    ]


def intensity_weeks(plot: IntensityWeeksPlot) -> list[IntensityWeek]:
    """An intensity plot's weeks, from its ``start``; the last is the current one."""
    last = len(plot.low) - 1
    return [
        IntensityWeek.model_construct(start=plot.start + dt.timedelta(weeks=i),
                                      state="current" if i == last else "past",
                                      low=lo, moderate=mo, high=hi, unread=un)
        for i, (lo, mo, hi, un) in enumerate(zip(plot.low, plot.moderate, plot.high, plot.unread, strict=True))
    ]


def trend_points(plot: TrendPlot) -> list[TrendPoint]:
    """A trend's readings as dated points: a sparse one's days, a dense one's steps from ``start``."""
    if plot.sparse:
        return [TrendPoint.model_construct(date=plot.start + dt.timedelta(days=d), value=v)
                for d, v in zip(plot.days or [], plot.values, strict=True)]
    width = dt.timedelta(weeks=1) if plot.step == "week" else dt.timedelta(days=1)
    return [TrendPoint.model_construct(date=plot.start + i * width, value=v) for i, v in enumerate(plot.values)]


def option_at(option: CardOption, range_key: str | None) -> OptionText:
    """What an option says at a range: its own words at the default one."""
    return option.by_range.get(range_key or "") or OptionText(
        value=option.value, unit=option.unit, caption=option.caption, takeaway=option.takeaway)
