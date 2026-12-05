"""What the done-and-planned cards share: the week axis, the week a number speaks for, one card's
number and sentence for a load, a time or a distance, and a card built from its options.

A card's number follows its chips, so each option is built whole, here or in its view's module, and
none of it is derived on the client.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from traen.pages.dashboard.stats_context import StatsContext, WeekSlot
from traen.plan.dates import iso_week_of
from traen.schemas.dashboard import CardOption, Chip, ChipRow, ViewPayload, WeekBar, WeekBarsPlot, WeekSession

#: How far back a done-and-planned card's "average" reads, in whole weeks.
RECENT_WEEKS = 4
#: The measure chips of the year cards, and each measure's unit.
MEASURES = (("hours", "Hours"), ("km", "Km"), ("tss", "TSS"))
MEASURE_UNIT = {"hours": "h", "km": "km", "tss": "TSS"}


def nothing_yet(takeaway: str) -> ViewPayload:
    """A view with nothing yet: one option, no plot, and the sentence says why."""
    return ViewPayload(options=[CardOption(key="all", takeaway=takeaway)])


def chip_view(
    options: list[CardOption], rows: list[tuple[str, str, list[tuple[str, str]]]], *,
    empty: str, **view: object,
) -> ViewPayload:
    """A card from its options, the one it opens on first. ``rows`` are the candidate rows, each
    ``(key, label, [(chip, label)])``, every option naming its chip on each: a row keeps the chips
    some option names, in the row's order, and a row left with fewer than two is not drawn (its chip
    then chooses nothing). With no option at all the card says ``empty``."""
    if not options:
        return nothing_yet(empty)
    kept: list[ChipRow] = []
    dropped: list[str] = []
    for key, label, chips in rows:
        named = {option.chips[key] for option in options}
        row = [Chip(key=chip, label=chip_label) for chip, chip_label in chips if chip in named]
        if len(row) >= 2:
            kept.append(ChipRow(key=key, label=label, chips=row))
        else:
            dropped.append(key)
    if dropped:
        options = [
            option.model_copy(update={"chips": {k: v for k, v in option.chips.items() if k not in dropped}})
            for option in options
        ]
    return ViewPayload(rows=kept, options=options, **view)


def week_bars(
    ctx: StatsContext, *, unit: str, weeks_back: int,
    done: Callable[[dt.date], float], planned: Callable[[dt.date], float | None] | None,
    sessions: Callable[[WeekSlot], WeekSession | None] | None = None,
) -> WeekBarsPlot:
    """The load, hours, distance and long-session axis, ``ctx.week_frame(weeks_back)``: ``done`` where
    a week has happened or is happening, ``planned`` where a stored week covers it and it has not all
    happened, so the past is solid only. Each reads a week by its Monday. ``planned`` None: the
    measure has no planned value (a distance). ``sessions`` names the session each week's bar stands
    for, where the bars are sessions (Long sessions); without it a bar opens its week."""
    frame = ctx.week_frame(weeks_back)
    return WeekBarsPlot(
        unit=unit, today=ctx.today, start=frame[0].monday,
        current=next(i for i, slot in enumerate(frame) if slot.state == "current"),
        done=[done(slot.monday) if slot.state != "drafted" else None for slot in frame],
        planned=[
            planned(slot.monday) if planned is not None and slot.state != "past" and ctx.drafted(slot.iso_week)
            else None
            for slot in frame
        ],
        sessions=[sessions(slot) for slot in frame] if sessions is not None else None,
    )


def lead_week(weeks: list[WeekBar]) -> WeekBar | None:
    """The week a card's number speaks for: this week once it has done anything; before that (a
    Monday), the last whole week."""
    now = next((w for w in weeks if w.state == "current"), None)
    if now is not None and now.done:
        return now
    past = [w for w in weeks if w.state == "past"]
    return past[-1] if past else now


def week_name(week: WeekBar, *, with_year: bool = False) -> str:
    """"W43", as a takeaway names a week; "W43 2025" where a range holds a week of that name twice."""
    iso = iso_week_of(week.start)
    return f"W{iso[-2:]} {iso[:4]}" if with_year else f"W{iso[-2:]}"


def past_week_words(week: WeekBar, weeks: list[WeekBar]) -> str:
    """"last week" or "in W43", as a caption names a week that has ended."""
    past = [w for w in weeks if w.state == "past"]
    return "last week" if past and week.start == past[-1].start else f"in {week_name(week)}"


def volume_option(
    key: str, chips: dict[str, str], plot: WeekBarsPlot, *,
    parts: Callable[[float], tuple[str, str]],
    plain: Callable[[float], str],
    said: Callable[[float], str],
) -> CardOption | None:
    """One option of a load, hours or distance card; None when it has no data at all, and it is
    left out.

    ``parts`` turns an amount in the plot's unit into the card's number and unit, ``plain`` writes
    it inside the caption ("of 480 planned"), ``said`` writes it inside the sentence ("480 TSS").
    """
    expected = sum(p or 0.0 for p in plot.planned)
    if not any(plot.done):
        if not expected:
            return None
        return CardOption(key=key, chips=chips, plot=plot, takeaway=f"Nothing done yet, {said(expected)} planned.")
    # The weeks the number and the sentence read: the last whole weeks, this one and those drafted.
    weeks = plot.bars(since=plot.current - RECENT_WEEKS)
    lead = lead_week(weeks)
    value, unit = parts(lead.done or 0.0)
    if lead.state == "current":
        caption = "This week so far" + (f", of {plain(lead.planned)} planned" if lead.planned else "")
    else:
        caption = f"Done {past_week_words(lead, weeks)}"
    # The axis always holds these whole weeks: it reaches 13 back at the least.
    total = sum(w.done or 0.0 for w in [w for w in weeks if w.state == "past"][-RECENT_WEEKS:])
    takeaway = (
        f"The last {RECENT_WEEKS} whole weeks averaged {said(total / RECENT_WEEKS)}."
        if total else f"Nothing done in the last {RECENT_WEEKS} whole weeks."
    )
    return CardOption(key=key, chips=chips, value=value, unit=unit, caption=caption, takeaway=takeaway, plot=plot)
