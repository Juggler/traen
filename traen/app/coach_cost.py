"""The Stats card of what the in-app coach costs (``coach.cost``, the owner's ask 12-20): a month's spend
building up day by day from nothing on its first day, the month chosen by its chip, the newest first.

It sums the chat's rows of the model-spend ledger (consumer ``coach:``, ``cap.CONSUMER_PREFIX``) on the cap's
calendar: months and days in UTC (the ledger's stamps), so the month's figure is the one the cap holds against,
and the month still running names the thread's cap where it has one. A row with no price is left out of every
sum, and its month's note counts it.

No page reads the ledger (``traen.pages.cache.UNREAD_TABLES``), so a coach turn never makes a stored page stale:
``GET /api/snapshot`` adds this card to the Stats page as it serves it (``traen.app.rest``), as fresh as the read.
The chips are the months from the first with a row, at most :data:`MONTHS` of them; an athlete with no row has
the card with its sentence alone.
"""

from __future__ import annotations

import calendar
import datetime as dt
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.chat.cap import CONSUMER_PREFIX
from traen.db.coach_chat_models import CoachThread
from traen.db.cost_models import LLMCostEvent
from traen.pages.dashboard._card import chip_view, nothing_yet
from traen.pages.dashboard._text import day_label
from traen.pages.dashboard.plan_view import fmt_count
from traen.schemas.dashboard import CardOption, MonthRunningPlot, ViewPayload

#: The card's id, in the client's registry (``web/src/lib/views.js``).
VIEW_ID = "coach.cost"
#: The month chips at most: five fit a phone (``SegmentedControl.svelte``).
MONTHS = 5


def _money(usd: float | Decimal) -> str:
    return f"${usd:,.2f}"


def _month_back(first: dt.date, back: int) -> dt.date:
    """The first day of the month ``back`` months before the one ``first`` begins."""
    index = first.year * 12 + first.month - 1 - back
    return dt.date(index // 12, index % 12 + 1, 1)


def _spend_by_day(s: Session) -> dict[dt.date, tuple[float, int]]:
    """Each UTC day with a chat row: its priced spend, and how many of its rows have no price."""
    day = func.substr(LLMCostEvent.occurred_at, 1, 10)
    rows = s.execute(
        select(day, func.coalesce(func.sum(LLMCostEvent.cost_usd), 0.0),
               func.count().filter(LLMCostEvent.cost_usd.is_(None)))
        .where(LLMCostEvent.consumer.like(CONSUMER_PREFIX + "%"))
        .group_by(day)
    ).all()
    return {dt.date.fromisoformat(d): (float(usd), int(unpriced)) for d, usd, unpriced in rows}


def build_cost_view(s: Session, *, now: dt.datetime) -> ViewPayload:
    """The card for the athlete in scope at ``now``: an option a month, the month still running first."""
    today = now.astimezone(dt.timezone.utc).date()
    spend = {day: amounts for day, amounts in _spend_by_day(s).items() if day <= today}
    if not spend:
        return nothing_yet("Nothing spent on the coach yet.")
    this_month = today.replace(day=1)
    first = max(min(spend).replace(day=1), _month_back(this_month, MONTHS - 1))
    cap = s.execute(select(CoachThread.monthly_cap_usd)).scalar_one_or_none()

    options: list[CardOption] = []
    chips: list[tuple[str, str]] = []
    month = this_month
    while month >= first:
        current = month == this_month
        last = today.day if current else calendar.monthrange(month.year, month.month)[1]
        name = f"{month:%B}" + ("" if month.year == today.year else f" {month.year}")
        days = [month.replace(day=d) for d in range(1, calendar.monthrange(month.year, month.month)[1] + 1)]
        running, values = 0.0, []
        for day in days:
            running += spend.get(day, (0.0, 0))[0]
            values.append(round(running, 2) if day.day <= last else None)
        spent = [(usd, day) for day in days if (usd := spend.get(day, (0.0, 0))[0]) > 0]
        unpriced = sum(spend.get(day, (0.0, 0))[1] for day in days)
        if spent:
            most, on = max(spent)
            takeaway = f"Spent on {fmt_count(len(spent), 'day')}, the most {_money(most)} on {day_label(on)}."
        else:
            takeaway = f"Nothing spent in {name}" + (" yet." if current else ".")
        caption = f"In {name}"
        if current:
            caption = f"So far in {name}" + (f", of a {_money(cap)} cap" if cap is not None else "")
        key = f"{month:%Y-%m}"
        options.append(CardOption(
            key=key, chips={"month": key}, value=_money(running), caption=caption, takeaway=takeaway,
            plot=MonthRunningPlot(month=month, today=today if current else None, values=values) if spent else None,
            note=f"Not counted: {fmt_count(unpriced, 'model call')} with no price." if unpriced else None,
        ))
        chips.append((key, f"{month:%b}"))
        month = _month_back(month, 1)
    return chip_view(options, [("month", "Month", chips)], empty="Nothing spent on the coach yet.")
