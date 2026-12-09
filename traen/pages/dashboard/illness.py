"""Stats' Illness card (``well.illness``) and the illness bands behind the night charts (WORKLOG D220).

Both read the recorded illnesses the body cards already hold (``wellness.build_wellness_views`` reads
them once, ``traen.plan.items_read.illness_spans``) and count by its rule alone: an illness's days run
from its first day through its last day with symptoms, an open one through today, each day once where
two overlap; an onset in words counts none.

The card answers how often and when the athlete is ill. Its number is the illnesses whose first day
falls this year, its caption the days ill this year. Its list holds each year with an illness or a day
ill, newest first, then every illness, newest first: an illness counts once, in its first day's year,
and its days count where they fall (Bahr 2020, E-S199), so an illness over the turn of a year adds days
to both. The words are "days ill": no time lost (it needs availability, which activities cannot show)
and no burden (E-S199). A month strip was left out: at a few illnesses a year it is mostly empty bars,
and a month has no page to open (D217); a row opens its first day's Calendar week instead (the
client's ``weekHref``). With no illness recorded the card says so, as every card with nothing yet does
(``_card.nothing_yet``); a role that cannot read the plan store gets no card at all (``wellness``).

A band is a span of days, not of steps, so it holds where a range draws each week's mean; bands that
touch or overlap are one, since each day is ill once.
"""
from __future__ import annotations

import datetime as dt

from traen.pages.dashboard._card import nothing_yet
from traen.pages.dashboard._text import day_label, day_span
from traen.pages.dashboard.plan_view import fmt_count
from traen.plan.items_read import IllnessSpan, ill_days
from traen.schemas.dashboard import (
    CardOption,
    IllnessBand,
    IllnessesPlot,
    IllnessRow,
    IllnessYear,
    ViewPayload,
)

#: The card's sentence with no illness recorded.
NO_ILLNESS = "No illness recorded."


def illness_bands(spans: list[IllnessSpan], start: dt.date, end: dt.date, *, today: dt.date) -> list[IllnessBand]:
    """The ill days of ``start`` … ``end`` as bands, oldest first: each run of consecutive ill days
    one band (``items_read.ill_days``, each day once)."""
    bands: list[IllnessBand] = []
    for day in ill_days(spans, start, end, today=today):
        if bands and day == bands[-1].last + dt.timedelta(days=1):
            bands[-1] = IllnessBand(first=bands[-1].first, last=day)
        else:
            bands.append(IllnessBand(first=day, last=day))
    return bands


def _illnesses(n: int) -> str:
    """"1 illness", "2 illnesses": the noun is not a regular plural (``fmt_count``'s)."""
    return f"{n} {'illness' if n == 1 else 'illnesses'}"


def _row(span: IllnessSpan, today: dt.date) -> IllnessRow:
    counted = span.counted(today)
    return IllnessRow(
        id=span.id, first_day=span.first_day, last_day=span.last_day, ongoing=span.is_open,
        days=(counted[1] - counted[0]).days + 1 if counted is not None else None, site=span.site,
    )


def _years(spans: list[IllnessSpan], today: dt.date) -> list[IllnessYear]:
    """Each year with an illness beginning in it or a day ill in it, newest first."""
    dated = [span for span in spans if span.first_day is not None]
    began: dict[int, int] = {}
    for span in dated:
        began[span.first_day.year] = began.get(span.first_day.year, 0) + 1
    days: dict[int, int] = {}
    if dated:
        for day in ill_days(dated, min(span.first_day for span in dated), today, today=today):
            days[day.year] = days.get(day.year, 0) + 1
    return [IllnessYear(year=year, illnesses=began.get(year, 0), days=days.get(year, 0))
            for year in sorted(set(began) | set(days), reverse=True)]


def _takeaway(rows: list[IllnessRow], years: dict[int, IllnessYear], today: dt.date) -> str:
    """One factual sentence with a number: an open illness's days so far; else this year's days ill
    against last year's, where last year has a record; else the newest illness's days; else how many
    are recorded with no date. It never names the card's title."""
    dated = [row for row in rows if row.first_day is not None and row.days is not None]
    ongoing = next((row for row in dated if row.ongoing), None)
    if ongoing is not None:
        return f"Ill since {day_label(ongoing.first_day)}, {fmt_count(ongoing.days, 'day')} so far."
    last_year = years.get(today.year - 1)
    if last_year is not None:
        now = years.get(today.year)
        return f"{fmt_count(now.days if now else 0, 'day')} ill this year, {last_year.days} in {last_year.year}."
    if dated:
        newest = dated[0]
        last = newest.first_day + dt.timedelta(days=newest.days - 1)
        return f"Last ill {day_span(newest.first_day, last, today=today)}, {fmt_count(newest.days, 'day')}."
    return f"{len(rows)} recorded, date not stated."


def illness_card(spans: list[IllnessSpan], *, today: dt.date) -> ViewPayload:
    """The Illness card: this year's illnesses and days ill, and the list (the module docstring)."""
    if not spans:
        return nothing_yet(NO_ILLNESS)
    # Newest first, an onset in words last: the reader's order reversed, its words-last kept.
    dated = [span for span in spans if span.first_day is not None]
    rows = [_row(span, today) for span in reversed(dated)]
    rows += [_row(span, today) for span in spans if span.first_day is None]
    years = _years(spans, today)
    by_year = {year.year: year for year in years}
    now = by_year.get(today.year, IllnessYear(year=today.year, illnesses=0, days=0))
    return ViewPayload(options=[CardOption(
        key="all", value=str(now.illnesses), unit="illness" if now.illnesses == 1 else "illnesses",
        caption=f"This year, {fmt_count(now.days, 'day')} ill",
        takeaway=_takeaway(rows, by_year, today),
        plot=IllnessesPlot(years=years, rows=rows),
    )])
