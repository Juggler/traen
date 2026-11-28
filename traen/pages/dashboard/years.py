"""The Years chapter's own cards: year by year, and months by year.

**Year by year** (``vol.year_by_year``) is a bar per calendar year, from the first year with an
activity to this one; this year's bar is so far, and its drafted weeks still to come are outlined on
it. **Months by year** (``vol.months_by_year``) is a grid of those years by their months, shaded by
volume: the month holding today is partial, and the months after it are empty. Both take a sport and
a measure: hours, kilometres (for a sport that records a distance) or TSS.

One pass over the activities the snapshot already holds, on the athlete's calendar, summed as
``athlete_overview``'s yearly table sums them (``traen.analytics.period_volume``), so the two never
disagree about a year. A load on a flat per-hour rate (every swim's) measured nothing (``load_basis``
duration, as ``load_basis_mix`` splits it): its part of a TSS bar is drawn apart, and the card's
TSS options' note names the years whose TSS is mostly that, for the option's sport; Hours and Km have
none, since the estimate is a load's alone.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Callable

from traen.analytics.period_volume import Counts, SportVolume, calendar_years, counts_of, volume_from
from traen.db.models import ActivityResult
from traen.pages.dashboard._card import MEASURE_UNIT, MEASURES, chip_view
from traen.pages.dashboard._text import km_text, no_data
from traen.pages.dashboard.stats_context import StatsContext
from traen.pages.dashboard.volume import DISTANCE_SPORTS
from traen.schemas.dashboard import CardOption, MonthGridPlot, MonthRow, ViewPayload, YearBar, YearBarsPlot

_SPORTS = (("all", "All"), ("run", "Run"), ("bike", "Bike"), ("swim", "Swim"), ("strength", "Strength"))
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")
_MON = tuple(month[:3] for month in _MONTHS)
#: A year whose TSS is mostly this share estimated is named in a TSS option's note.
_MOSTLY = 0.5


def _amount(volume: SportVolume | None, measure: str) -> float:
    if volume is None:
        return 0.0
    return volume.minutes / 60 if measure == "hours" else volume.km if measure == "km" else volume.load


def _said(measure: str) -> Callable[[float], str]:
    if measure == "hours":
        return lambda value: f"{value:,.0f} h"
    if measure == "km":
        return lambda value: f"{km_text(value)} km"
    return lambda value: f"{value:,.0f} TSS"


def _number(measure: str, value: float) -> tuple[str, str]:
    return (km_text(value) if measure == "km" else f"{value:,.0f}"), MEASURE_UNIT[measure]


class _Rollup:
    """Each year's and each month's volume by sport, and All's, on the athlete's calendar."""

    def __init__(self, acts: list[ActivityResult], ctx: StatsContext) -> None:
        self.today = ctx.today
        # What each activity adds, counted once, gathered by year and by month for its sport and All's
        # in their order, then each set summed once (``volume_from``).
        years: dict[tuple[int, str], list[Counts]] = defaultdict(list)
        months: dict[tuple[int, int, str], list[Counts]] = defaultdict(list)
        first: dt.date | None = None
        for a in acts:
            day = ctx.day_of(a)
            if day > self.today:
                continue
            first = day if first is None else min(first, day)
            counts = counts_of(a)
            for sport in ("all", a.sport_type.value):
                years[(day.year, sport)].append(counts)
                months[(day.year, day.month, sport)].append(counts)
        self.by_year = {key: volume_from(group) for key, group in years.items()}
        self.by_month = {key: volume_from(group) for key, group in months.items()}
        self.years = [year for year, _start, _end in calendar_years(first, self.today)]
        # What the drafted weeks add to this year after today: planned minutes and load, sessions and
        # commitments alike. A distance has none: a plan states one for only some sessions.
        self.ahead: dict[tuple[str, str], float] = {}
        last = ctx.last_drafted_sunday()
        if last is not None:
            end = min(last, dt.date(self.today.year, 12, 31))
            for p in ctx.planned:
                if self.today < p.date <= end:
                    for key in ("all", p.sport):
                        self._add_ahead(key, minutes=p.minutes or 0.0, load=p.tss)
            for o in ctx.occurrences:
                if self.today < o.day <= end:
                    for key in ("all", o.sport):
                        self._add_ahead(key, minutes=o.duration_minutes, load=o.estimated_load or 0.0)

    def _add_ahead(self, sport: str, *, minutes: float, load: float) -> None:
        self.ahead[(sport, "hours")] = self.ahead.get((sport, "hours"), 0.0) + minutes / 60
        self.ahead[(sport, "tss")] = self.ahead.get((sport, "tss"), 0.0) + load

    def year(self, year: int, sport: str) -> SportVolume | None:
        return self.by_year.get((year, sport))

    def month(self, year: int, month: int, sport: str) -> SportVolume | None:
        return self.by_month.get((year, month, sport))

    def offered(self, sport: str, measure: str) -> bool:
        """Whether a sport and a measure have anything to show: a distance only for a sport that
        records one, and that recorded one."""
        if measure == "km" and sport not in DISTANCE_SPORTS:
            return False
        return any(_amount(self.year(year, sport), measure) > 0 for year in self.years)

    def estimated_note(self, sport: str) -> str | None:
        """The years whose TSS of ``sport`` is mostly estimated from duration, named; None when there are
        none."""
        years = [
            year for year in self.years
            if (v := self.year(year, sport)) is not None and v.load > 0 and v.estimated_load >= _MOSTLY * v.load
        ]
        if not years:
            return None
        spans: list[list[int]] = []
        for year in years:
            if spans and year == spans[-1][-1] + 1:
                spans[-1].append(year)
            else:
                spans.append([year])
        named = [str(span[0]) if len(span) == 1 else f"{span[0]}–{span[-1]}" for span in spans]
        listed = named[0] if len(named) == 1 else ", ".join(named[:-1]) + " and " + named[-1]
        return f"TSS in {listed} is mostly estimated from duration, not measured."


def year_sentence(bars: list[YearBar], said: Callable[[float], str]) -> str:
    """Year by year's sentence: the last whole year against the most of the earlier ones, or this year
    so far once it has passed them all."""
    *whole, now = bars
    best = max(whole, key=lambda bar: bar.done, default=None)
    if best is None or best.done <= 0:
        return "No earlier year recorded."
    if now.done > best.done:
        return f"Already past {best.year}'s {said(best.done)}, the most of any earlier year."
    last = whole[-1]
    if last.done >= best.done:
        return f"{last.year} was the most, at {said(last.done)}."
    return f"{last.year}: {said(last.done)}; the most was {said(best.done)} in {best.year}."


def _year_option(rollup: _Rollup, sport: str, measure: str) -> CardOption:
    today = rollup.today
    said = _said(measure)
    bars = []
    for year in rollup.years:
        volume = rollup.year(year, sport)
        current = year == today.year
        bars.append(YearBar(
            year=year, done=round(_amount(volume, measure), 1),
            estimated=round(volume.estimated_load, 1) if measure == "tss" and volume is not None else 0.0,
            partial=current,
            planned=round(ahead, 1) if current and (ahead := rollup.ahead.get((sport, measure))) else None,
        ))
    value, unit = _number(measure, bars[-1].done)
    return CardOption(
        key=f"{measure}.{sport}", chips={"sport": sport, "measure": measure},
        value=value, unit=unit, caption=f"so far in {today.year}", takeaway=year_sentence(bars, said),
        plot=YearBarsPlot(unit=MEASURE_UNIT[measure], today=today, years=bars),
        note=rollup.estimated_note(sport) if measure == "tss" else None,
    )


def _month_option(rollup: _Rollup, sport: str, measure: str) -> CardOption:
    today = rollup.today
    said = _said(measure)
    rows = []
    for year in rollup.years:
        months: list[float | None] = []
        estimated: list[float | None] = []
        for month in range(1, 13):
            if (year, month) > (today.year, today.month):
                months.append(None)
                estimated.append(None)
                continue
            volume = rollup.month(year, month, sport)
            months.append(round(_amount(volume, measure), 1))
            estimated.append(round(volume.estimated_load, 1) if volume is not None else 0.0)
        rows.append(MonthRow(year=year, months=months, estimated=estimated if measure == "tss" else None))
    now = rows[-1].months[today.month - 1] or 0.0
    value, unit = _number(measure, now)
    whole = [
        (row.year, month, amount)
        for row in rows for month, amount in enumerate(row.months, start=1)
        if amount is not None and (row.year, month) < (today.year, today.month)
    ]
    if whole and (best := max(whole, key=lambda cell: cell[2]))[2] > 0:
        year, month, amount = best
        takeaway = f"The most in a month was {said(amount)}, in {_MON[month - 1]} {year}."
    else:
        takeaway = "No earlier month recorded."
    return CardOption(
        key=f"{measure}.{sport}", chips={"sport": sport, "measure": measure},
        value=value, unit=unit, caption=f"so far in {_MONTHS[today.month - 1]}", takeaway=takeaway,
        plot=MonthGridPlot(unit=MEASURE_UNIT[measure], today=today, rows=rows),
        note=rollup.estimated_note(sport) if measure == "tss" else None,
    )


def build_years_views(acts: list[ActivityResult], ctx: StatsContext) -> dict[str, ViewPayload]:
    rollup = _Rollup(acts, ctx)
    pairs = [
        (sport, measure)
        for measure, _m in MEASURES for sport, _s in _SPORTS if rollup.offered(sport, measure)
    ]
    rows = [("sport", "Sport", list(_SPORTS)), ("measure", "Measure", list(MEASURES))]
    return {
        "vol.year_by_year": chip_view(
            [_year_option(rollup, sport, measure) for sport, measure in pairs], rows, empty=no_data("volume"),
        ),
        "vol.months_by_year": chip_view(
            [_month_option(rollup, sport, measure) for sport, measure in pairs], rows, empty=no_data("volume"),
        ),
    }
