"""The year-over-year card (``vol.year_over_year``): each calendar year's running total of hours,
kilometres or TSS, the current year continued through the drafted weeks by their planned hours or
load. Its sentence reads the same date last year. It opens on All's hours, as it always did.

Days are the athlete's calendar days (``athlete_day``), so a late-evening session lands on the day
it was done, not the UTC one. A distance is offered only for a sport that records one, never for All
(a swim's metres beside a ride's kilometres say nothing), and has no drafted continuation: a plan
states a distance for only some sessions.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from traen.db.models import ActivityResult
from traen.pages.dashboard._card import MEASURE_UNIT, MEASURES, chip_view
from traen.pages.dashboard._text import km_text, no_data
from traen.pages.dashboard.stats_context import StatsContext
from traen.schemas.dashboard import CardOption, ViewPayload, YearLine, YearOverYearPlot

YEARS = 3
SLOTS = 53
#: The sport chips. Strength has no earlier years to compare, so it has none; All still pools it.
_CHIPS = (("all", "All"), ("run", "Run"), ("bike", "Bike"), ("swim", "Swim"))
_SPORTS = ("run", "bike", "swim")
#: What a measure is called where there is none of it.
_NONE = {"hours": "No hours", "km": "No distance", "tss": "No TSS"}


def slot_of(day: dt.date) -> int:
    """The 7-day slot of the calendar year a day falls in: 1–7 January is slot 0."""
    return (day.timetuple().tm_yday - 1) // 7


def _same_date_last_year(day: dt.date) -> dt.date:
    try:
        return day.replace(year=day.year - 1)
    except ValueError:  # 29 February
        return day.replace(year=day.year - 1, day=28)


def _said(measure: str) -> Callable[[float], str]:
    if measure == "hours":
        return lambda value: f"{value:.0f} h"
    if measure == "km":
        return lambda value: f"{km_text(value)} km"
    return lambda value: f"{value:,.0f} TSS"


def _amount(a: ActivityResult, measure: str) -> float:
    if measure == "hours":
        return float(a.duration_minutes or 0)  # minutes: a reading divides by 60, as it always did
    if measure == "km":
        return float(a.distance_km or 0.0)
    return float(a.load_score or 0.0)


def build_year_over_year(acts: list[ActivityResult], ctx: StatsContext) -> ViewPayload:
    today = ctx.today
    years = [today.year - i for i in range(YEARS - 1, -1, -1)]
    last_year_to_date = _same_date_last_year(today)
    keys = [(sport, measure) for measure, _m in MEASURES for sport, _s in _CHIPS
            if not (measure == "km" and sport == "all")]
    # totals[(sport, measure)][year][slot]; "all" pools every sport, strength included.
    totals = {key: {y: [0.0] * SLOTS for y in years} for key in keys}
    by_this_date = dict.fromkeys(keys, 0.0)  # last year, 1 January to this date
    for a in acts:
        day = ctx.day_of(a)
        if day.year not in years or day > today:
            continue
        sport = getattr(a.sport_type, "value", str(a.sport_type))
        slot = slot_of(day)
        to_date = day.year == today.year - 1 and day <= last_year_to_date
        for measure, _m in MEASURES:
            amount = _amount(a, measure)
            for key in (("all", measure), (sport, measure)):
                if key in totals:  # a chip the card has: no distance for All, no Strength chip
                    totals[key][day.year][slot] += amount
                    if to_date:
                        by_this_date[key] += amount

    today_slot = slot_of(today)
    # The drafted weeks continue the current year: planned session minutes and load and the
    # commitments' expected minutes and load, for days after today.
    ahead = {key: [0.0] * SLOTS for key in keys}
    last_drafted = ctx.last_drafted_sunday()
    if last_drafted is not None:
        for p in ctx.planned:
            if today < p.date <= last_drafted and p.date.year == today.year:
                for sport in ("all", p.sport) if p.sport in _SPORTS else ("all",):
                    ahead[(sport, "hours")][slot_of(p.date)] += p.minutes or 0.0
                    ahead[(sport, "tss")][slot_of(p.date)] += p.tss
        for o in ctx.occurrences:
            if today < o.day <= last_drafted and o.day.year == today.year:
                for sport in ("all", o.sport) if o.sport in _SPORTS else ("all",):
                    ahead[(sport, "hours")][slot_of(o.day)] += o.duration_minutes
                    ahead[(sport, "tss")][slot_of(o.day)] += o.estimated_load or 0.0

    options: list[CardOption] = []
    for key in keys:
        sport, measure = key
        said = _said(measure)
        # Hours are summed as minutes and read as hours, so a slot's total is the minutes over 60.
        per = 60 if measure == "hours" else 1
        lines: list[YearLine] = []
        for y in years:
            if y != today.year and not any(totals[key][y]):
                continue
            running = 0.0
            cumulative: list[float | None] = []
            for s in range(SLOTS):
                running += totals[key][y][s] / per
                cumulative.append(None if y == today.year and s > today_slot else round(running, 1))
            lines.append(YearLine(year=y, current=y == today.year, cumulative=cumulative))
        if len(lines) <= 1 and not any(totals[key][today.year]):
            continue  # a chip with no data at all is left out

        now = sum(totals[key][today.year]) / per
        drafted: list[float | None] = []
        if measure != "km" and last_drafted is not None and any(ahead[key]):
            # From what is done through today's slot, adding each slot's planned hours or load
            # (today's slot adds only the days after today). A last drafted week that crosses New
            # Year ends this year's line on 31 December.
            running = sum(totals[key][today.year][: today_slot + 1]) / per
            last_slot = slot_of(min(last_drafted, dt.date(today.year, 12, 31)))
            for s in range(SLOTS):
                if today_slot <= s <= last_slot:
                    running += ahead[key][s] / per
                    drafted.append(round(running, 1))
                else:
                    drafted.append(None)

        then = by_this_date[key] / per
        if then > 0:
            change = 100 * (now - then) / then
            side = f"{abs(change):.0f}% {'over' if change > 0 else 'under'}" if round(change) else "Level with"
            takeaway = f"{side} the {said(then)} by this date in {today.year - 1}."
        else:
            takeaway = f"{_NONE[measure]} by this date in {today.year - 1}."
        value = km_text(now) if measure == "km" else f"{now:,.0f}" if measure == "tss" else f"{now:.0f}"
        options.append(CardOption(
            key=f"{measure}.{sport}", chips={"sport": sport, "measure": measure},
            value=value, unit=MEASURE_UNIT[measure], caption=f"so far in {today.year}", takeaway=takeaway,
            plot=YearOverYearPlot(unit=MEASURE_UNIT[measure], today=today, slot_today=today_slot, years=lines,
                                  drafted=drafted),
        ))
    return chip_view(
        options, [("sport", "Sport", list(_CHIPS)), ("measure", "Measure", list(MEASURES))],
        empty=no_data("volume"),
    )
