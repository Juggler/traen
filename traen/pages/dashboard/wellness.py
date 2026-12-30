"""The body cards (well.*): HRV, resting heart rate, sleep and weight, and the newest figure of each
(``BodyFigure``), which the card leads with and the Profile shows.

Each night is a point. The bold line is a 7-day figure, the wellness read's rolling mean, the
``roll7`` the ``wellness`` tool serves, on the same floor as that read's 7-day z
(``ROLLING_7D_MIN_SAMPLES``, most of a week), so a day with too few nights behind it is a gap. HRV's
is that mean too, taken in ln (the trend the coach reads, ``compute_hrv_trend_signal``): the watch's
own 7-day average (``hrv_7day_avg``) is never read, since its method is not disclosed (WORKLOG D130,
E-S86). The baseline is the reference that 7-day figure is read against: the same read's median of
the 28 nights before the seven (``rolling_7d_ref_median``), the one Today's Overnight panel,
``week_review``'s flags and the dose score a 7-day mean on (WORKLOG D234, E-S217). Drawn against the
night's own reference, the 28 nights to the one before, which holds six of the seven, a week's rise
read as smaller on the card than Today said it was.

All three are night and morning metrics, final once the night is in, so today's reading is drawn as
any other. Weight is its readings alone, with no line bridging them (``DESIGN.md``'s chart rule 8).

Each card has the range row (``_range``): HRV, resting heart rate and sleep open on their 90 nights,
weight on its 180 days. Up to six months a card draws each night (or reading); a year or two draws
each week's mean (``TrendPlot.weeks``), since nightly points that close together say nothing more.
A longer range is offered where the metric's first reading at all reaches its start
(``_data.earliest_readings``), not where the first night of the read does: the read starts at the
deepest range, so a gap around that start, or readings before it, never decide it.
The number is the newest figure at every range; the sentences that count over a window count over
the range.

The recorded illnesses come from the snapshot's one read (``build_dashboard_snapshot``: the role's
grant on the plan store, then the episodes, ``traen.plan.items_read``): the baselines leave their
days out (WORKLOG D221), HRV, resting heart rate and sleep draw each as a band behind the readings,
and the Illness card (``well.illness``, ``illness``) counts and lists them. A role that cannot read
the store hands None: no bands and no Illness card, and nothing fails.
"""
from __future__ import annotations

import datetime as dt
import math
import statistics
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, NamedTuple

from sqlalchemy.orm import Session

from traen.analytics.wellness_view import (
    ROLLING_7D_MIN_SAMPLES,
    context_days,
    fetch_wellness_observations,
    get_wellness_view,
)
from traen.db.models import WellnessMetric, WellnessStatus
from traen.pages.dashboard._card import nothing_yet
from traen.pages.dashboard._data import earliest_readings
from traen.pages.dashboard._range import RANGE_KEYS, RANGE_WORDS, day_starts, longest, offered, range_row
from traen.pages.dashboard._text import day_label, duration_parts, duration_text, latest_caption, no_data, signed
from traen.pages.dashboard.illness import illness_bands, illness_card
from traen.pages.dashboard.plan_view import fmt_count
from traen.plan.dates import monday_of
from traen.plan.items_read import IllnessSpan, ill_days
from traen.schemas.dashboard import CardOption, OptionText, TrendPlot, ViewPayload, WeekSeries

_NIGHT_DEFAULT = "3m"
_WEIGHT_DEFAULT = "6m"
#: The longest range a card draws night by night; beyond it each week's mean is a point.
NIGHTLY_UNTIL = "6m"
#: The deepest a body card reads, through today: the wellness fetch's first window reaches it.
BODY_DAYS = 730

_ByDay = dict[dt.date, float]


class _Nights(NamedTuple):
    """A night measure by day: its nights, the 7-day figure to each day, and the baseline of each."""

    nights: _ByDay
    average: _ByDay
    baseline: _ByDay


@dataclass(frozen=True, slots=True)
class BodyFigure:
    """A body measure's newest figure, the one number its card leads with and the Profile shows."""

    value: float
    #: The day it holds for: a 7-day figure's last night, a night's or a weigh-in's own day.
    on: dt.date
    #: The newest day measured at all: later than ``on`` where the newest night's seven hold too few for a mean.
    #: What a stated value's day is held against.
    measured_on: dt.date
    #: Whether it is the 7-day figure to ``on``, rather than the one night or reading.
    seven_day: bool = False
    #: The athlete's usual on that day, the baseline a 7-day figure is read against; None while too few
    #: nights stand for one.
    usual: float | None = None


class BodyRead(NamedTuple):
    views: dict[str, ViewPayload]
    #: Each measure's newest figure, sleep's in hours; a measure with no reading has none.
    figures: dict[WellnessMetric, BodyFigure]


def _newest_night(series: _Nights) -> BodyFigure | None:
    """A night measure's newest figure: the 7-day figure to its newest night, as the coach's latest
    reading is dated (``traen.analytics.latest_readings``). While that night's seven hold too few, the
    newest 7-day figure of the week to it, which says more than one night (E-S84); with none in that
    week, the night alone, so an average from before a break never stands for the nights after it."""
    nights, average, baseline = series
    if not nights:
        return None
    last = max(nights)
    day = max((d for d in average if d in nights and (last - d).days < 7), default=None)
    if day is None:
        return BodyFigure(value=nights[last], on=last, measured_on=last, usual=baseline.get(last))
    return BodyFigure(value=average[day], on=day, measured_on=last, seven_day=True, usual=baseline.get(day))


def _newest_reading(readings: _ByDay) -> BodyFigure | None:
    """A sparse measure's newest figure (weight): its newest reading."""
    if not readings:
        return None
    last = max(readings)
    return BodyFigure(value=readings[last], on=last, measured_on=last)


def _nightly_key(key: str) -> str:
    return key if RANGE_KEYS.index(key) <= RANGE_KEYS.index(NIGHTLY_UNTIL) else NIGHTLY_UNTIL


def _weekly(by_day: _ByDay, start: dt.date, today: dt.date) -> WeekSeries:
    """Each week's mean from ``start``'s week through this one; None for a week with no reading."""
    first, last = monday_of(start), monday_of(today)
    sums: dict[dt.date, list[float]] = defaultdict(list)
    for day, value in by_day.items():
        if day >= first:
            sums[monday_of(day)].append(value)
    count = (last - first).days // 7 + 1
    weeks = [first + dt.timedelta(weeks=i) for i in range(count)]
    return WeekSeries(start=first, values=[
        # fsum over the count: statistics.mean is exact but slow, and a week has a few readings.
        round(math.fsum(sums[w]) / len(sums[w]), 2) if sums.get(w) else None for w in weeks
    ])


def _dense(days: list[dt.date], by_day: _ByDay) -> list[float | None] | None:
    """One value per day of the axis, None on a gap; None for a series with no value at all."""
    if not any(day in by_day for day in days):
        return None
    return [by_day.get(day) for day in days]


def _night_card(
    *, today: dt.date, starts: dict[str, dt.date], keys: list[str], series: _Nights,
    figure: BodyFigure | None, unit: str, missing: str,
    parts: Callable[[float], tuple[str, str]], said: Callable[[float], str],
    illnesses: list[IllnessSpan] | None = None,
) -> ViewPayload:
    """A night metric's card: its number is ``figure``, the newest one (:func:`_newest_night`); its
    sentence reads the newest night against that figure's baseline, or against the mean of the
    range's nights where there is no baseline. ``illnesses`` are drawn as bands over the plot's whole
    axis, its weekly means' included."""
    if figure is None:
        return nothing_yet(no_data(missing))
    nights, average, baseline = series
    widest = longest(keys, _NIGHT_DEFAULT)
    start = starts[_nightly_key(widest)]
    days = [start + dt.timedelta(days=i) for i in range((today - start).days + 1)]
    last = max(nights)
    value, shown = parts(figure.value)
    if figure.seven_day:
        caption = "7-day mean" if figure.on == today else f"7-day mean, {day_label(figure.on)}"
    else:
        caption = "Last night" if last == today else day_label(last)
    lead = f"Last night {said(nights[last])}" if last == today else f"{said(nights[last])} on {day_label(last)}"

    def text(key: str) -> OptionText:
        inside = [v for day, v in nights.items() if day >= starts[key]]
        if figure.usual is not None:
            takeaway = f"{lead}, baseline {said(figure.usual)}."
        elif len(inside) > 1:
            takeaway = f"{lead}, the mean of {len(inside)} nights is {said(statistics.mean(inside))}."
        elif inside:
            takeaway = f"{said(nights[last])}, the only night in the last {RANGE_WORDS[key]}."
        else:
            takeaway = f"{lead}, none in the last {RANGE_WORDS[key]}."
        return OptionText(value=value, unit=shown, caption=caption, takeaway=takeaway)

    own = text(_NIGHT_DEFAULT)
    weeks = _weekly(nights, starts[widest], today) if widest != _nightly_key(widest) else None
    plot = TrendPlot(
        unit=unit, start=days[0], end=today, values=[nights.get(day) for day in days],
        averages=_dense(days, average), baselines=_dense(days, baseline), weeks=weeks,
        illnesses=illness_bands(illnesses or [], min(days[0], weeks.start if weeks else days[0]), today,
                                today=today),
    )
    return ViewPayload(
        ranges=range_row(starts, keys), default_range=_NIGHT_DEFAULT if keys else None,
        options=[CardOption(
            key="all", value=own.value, unit=own.unit, caption=own.caption, takeaway=own.takeaway, plot=plot,
            by_range={key: words for key in keys if key != _NIGHT_DEFAULT and (words := text(key)) != own},
        )],
    )


def _weight_card(
    readings: _ByDay, *, figure: BodyFigure | None, today: dt.date, starts: dict[str, dt.date], first: dt.date | None,
) -> ViewPayload:
    if figure is None:
        return nothing_yet(no_data("weight"))
    keys = offered(starts, _WEIGHT_DEFAULT, first)
    widest = longest(keys, _WEIGHT_DEFAULT)
    start = starts[_nightly_key(widest)]
    ordered = sorted(day for day in readings if day >= start)

    def text(key: str) -> OptionText:
        inside = sorted(day for day in readings if day >= starts[key])
        window = f"in the last {RANGE_WORDS[key]}"
        takeaway = (
            f"{signed(figure.value - readings[inside[0]], 1)} kg over {len(inside)} readings {window}."
            if len(inside) > 1 else f"{fmt_count(len(inside), 'reading')} {window}."
        )
        return OptionText(value=f"{figure.value:.1f}", unit="kg", caption=latest_caption(figure.on, today),
                          takeaway=takeaway)

    own = text(_WEIGHT_DEFAULT)
    plot = TrendPlot(
        unit="kg", start=start, end=today, sparse=True,
        days=[(day - start).days for day in ordered], values=[readings[day] for day in ordered],
        weeks=_weekly(readings, starts[widest], today) if widest != _nightly_key(widest) else None,
    )
    return ViewPayload(
        ranges=range_row(starts, keys), default_range=_WEIGHT_DEFAULT if keys else None,
        options=[CardOption(
            key="all", value=own.value, unit=own.unit, caption=own.caption, takeaway=own.takeaway, plot=plot,
            by_range={key: words for key in keys if key != _WEIGHT_DEFAULT and (words := text(key)) != own},
        )],
    )


def build_wellness_views(
    session: Session, *, as_of: dt.date, illnesses: list[IllnessSpan] | None,
) -> BodyRead:
    """The body cards, and the newest figures the Profile shows (:class:`BodyFigure`), off one read."""
    starts = day_starts(as_of)
    observed: dict[WellnessMetric, _ByDay] = {}
    for row in fetch_wellness_observations(
        session, as_of - dt.timedelta(days=BODY_DAYS - 1), as_of,
        metrics=[WellnessMetric.OVERNIGHT_HRV, WellnessMetric.RESTING_HR, WellnessMetric.SLEEP_DURATION,
                 WellnessMetric.WEIGHT],
    ):
        if row.status == WellnessStatus.OBSERVED and row.value is not None:
            observed.setdefault(row.metric, {})[row.date] = row.value

    earliest = earliest_readings(session, as_of)

    def first(metric: WellnessMetric) -> dt.date | None:
        """How far back a card's history reaches: its first reading at all, for a card with readings."""
        held = observed.get(metric)
        return min(earliest.get(metric, min(held)), min(held)) if held else None

    night_metrics = (WellnessMetric.OVERNIGHT_HRV, WellnessMetric.RESTING_HR, WellnessMetric.SLEEP_DURATION)
    keys = {metric: offered(starts, _NIGHT_DEFAULT, first(metric)) for metric in night_metrics}
    # The nights the baseline read covers: the deepest any of the three draws night by night.
    nightly = max((_nightly_key(longest(k, _NIGHT_DEFAULT)) for k in keys.values()), key=RANGE_KEYS.index)
    since = starts[nightly]

    def nights(metric: WellnessMetric) -> _ByDay:
        return dict(observed.get(metric, {}))

    # The one baseline read: only the charts' own three metrics, so no coaching baseline is
    # computed for nothing. Its references leave a recorded illness's days out, as every
    # baseline read does (`wellness_view`, WORKLOG D221). The illnesses are every one recorded: the
    # bands and the Illness card take them all (the module docstring).
    names = [metric.value for metric in night_metrics]
    result = get_wellness_view(
        session, days=(as_of - since).days + 1, end_date=as_of, metrics=names,
        ill_days=ill_days(illnesses, since - dt.timedelta(days=context_days(names, ill=True)), as_of, today=as_of)
        if illnesses is not None else None,
    )

    def medians(metric: WellnessMetric) -> _ByDay:
        """The baseline: each night's 7-day reference median (the module docstring)."""
        if result is None:
            return {}
        cells = ((day.date, day.baselines[metric.value].rolling_7d_ref_median) for day in result.days)
        return {day: value for day, value in cells if value is not None}

    def rolling(metric: WellnessMetric) -> _ByDay:
        if result is None:
            return {}
        cells = ((day.date, day.baselines[metric.value]) for day in result.days)
        return {
            day: b.rolling_7d_mean for day, b in cells
            if b.rolling_7d_mean is not None and b.rolling_7d_n >= ROLLING_7D_MIN_SAMPLES
        }

    def whole(unit: str) -> Callable[[float], tuple[str, str]]:
        return lambda value: (f"{value:.0f}", unit)

    def in_hours(by_day: _ByDay) -> _ByDay:
        return {day: round(minutes / 60, 2) for day, minutes in by_day.items()}

    series = {metric: _Nights(nights(metric), rolling(metric), medians(metric)) for metric in night_metrics}
    series[WellnessMetric.SLEEP_DURATION] = _Nights(*map(in_hours, series[WellnessMetric.SLEEP_DURATION]))
    weights = nights(WellnessMetric.WEIGHT)
    newest = {**{metric: _newest_night(by_day) for metric, by_day in series.items()},
              WellnessMetric.WEIGHT: _newest_reading(weights)}

    def night_card(metric: WellnessMetric, **words: Any) -> ViewPayload:
        return _night_card(today=as_of, starts=starts, keys=keys[metric], series=series[metric],
                           figure=newest[metric], illnesses=illnesses, **words)

    views = {
        "well.hrv": night_card(WellnessMetric.OVERNIGHT_HRV, unit="ms", missing="HRV", parts=whole("ms"),
                               said=lambda value: f"{value:.0f} ms"),
        "well.rhr": night_card(WellnessMetric.RESTING_HR, unit="bpm", missing="resting HR", parts=whole("bpm"),
                               said=lambda value: f"{value:.0f} bpm"),
        "well.sleep": night_card(WellnessMetric.SLEEP_DURATION, unit="h", missing="sleep",
                                 parts=lambda hours: duration_parts(hours * 60),
                                 said=lambda hours: duration_text(hours * 60)),
        "well.weight": _weight_card(weights, figure=newest[WellnessMetric.WEIGHT], today=as_of, starts=starts,
                                    first=first(WellnessMetric.WEIGHT)),
        # Left out where the role cannot read the plan store: no card rather than a wrong "none".
        **({"well.illness": illness_card(illnesses, today=as_of)} if illnesses is not None else {}),
    }
    return BodyRead(views=views, figures={metric: figure for metric, figure in newest.items() if figure is not None})
