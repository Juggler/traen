"""Two trends: efficiency factor per week, and Garmin's endurance score with its VO2max readings.

Facts with their numbers, never a verdict the data cannot carry. A session's week and day are those
of the ATHLETE'S calendar (``athlete_day``), not of its UTC instant (BH-61). ``vo2max`` is a scalar
column on the snapshot's one activity read (``activity_columns`` defers only the JSON blobs), so
reading it costs no query per activity. Both cards have the range row (``_range``): efficiency opens
on its 26 weeks, the endurance score and VO2max on their year; the number is the newest reading at
every range, and the sentence reads the range.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

from sqlalchemy.orm import Session

from traen.analytics.efficiency import steady_aerobic_session, trend_efficiency_factor
from traen.analytics.threshold_state.candidates import athlete_flagged
from traen.analytics.wellness_view import fetch_wellness_observations
from traen.db.models import ActivityResult, WellnessMetric, WellnessStatus
from traen.pages.dashboard._card import chip_view
from traen.pages.dashboard._data import earliest_readings
from traen.pages.dashboard._range import (
    RANGE_ADJECTIVE,
    RANGE_WORDS,
    WEEKS,
    longest,
    offered,
    range_row,
    week_starts,
    with_ranges,
)
from traen.pages.dashboard._text import latest_caption, lead_order, no_data
from traen.pages.dashboard.plan_view import fmt_count
from traen.pages.dashboard.stats_context import StatsContext
from traen.plan.dates import monday_of
from traen.schemas.dashboard import CardOption, OptionText, TrendPlot, ViewPayload

#: sport: (label, unit, what ``efficiency_factor`` is multiplied by to read in that unit). A run's EF
#: is m/s per bpm, about 0.02. Times 60 it says the same in metres a heartbeat, about 1.2, which a
#: number on a phone can carry at the bike's two decimals.
_EF = {"bike": ("Bike", "W per bpm", 1.0), "run": ("Run", "m per beat", 60.0)}
_EF_STORED_DECIMALS = 3
_EF_SHOWN_DECIMALS = 2
_EF_DEFAULT = "6m"

#: The aerobic card's days back from today at each range; it opens on its year.
AEROBIC_RANGE_DAYS = {"3m": 90, "6m": 180, "1y": 365, "2y": 730}
#: The deepest the aerobic card reads, the wellness fetch's first window (``build_dashboard_snapshot``).
AEROBIC_DAYS = AEROBIC_RANGE_DAYS["2y"]
_AEROBIC_DEFAULT = "1y"
_VO2_UNIT = "ml/kg/min"
_METRICS = (("endurance", "Endurance"), ("vo2_run", "VO2 run"), ("vo2_bike", "VO2 bike"))


def _efficiency(acts: list[ActivityResult], ctx: StatsContext) -> ViewPayload:
    """Each week's mean EF, one sport per chip. A week with no reading stays a gap."""
    as_of = ctx.today
    this_monday = monday_of(as_of)
    readings = [(a, ctx.day_of(a)) for a in acts if a.sport_type.value in _EF]
    starts = week_starts(this_monday)
    keys = offered(starts, _EF_DEFAULT, min((day for _a, day in readings), default=None))
    span = WEEKS[longest(keys, _EF_DEFAULT)]
    weeks = [this_monday - dt.timedelta(weeks=span - 1 - i) for i in range(span)]
    wanted = set(weeks)
    by_week: dict[str, dict[dt.date, list[float]]] = {sport: defaultdict(list) for sport in _EF}
    for a, day in readings:
        week = monday_of(day)
        if week not in wanted or athlete_flagged(a.anomalies):  # no EF from a glitch
            continue
        # Like sessions only (E-S36): one continuous aerobic effort of 30 minutes or more, on the
        # trend's EF (a run's grade-adjusted speed when stored), as the tools' trend reads it.
        if not steady_aerobic_session(a):
            continue
        trend = trend_efficiency_factor(a)
        if trend is not None:
            by_week[a.sport_type.value][week].append(trend[0])

    def held(values: list[float | None], key: str) -> list[float | None]:
        """A range's own weeks, the last one still running. It is partial (chart rule 8), so a range
        that holds a whole week with a reading leaves it out of its number, its mean and its plot, as
        the 26-week card did, and a range that holds none keeps it."""
        own = values[span - WEEKS[key]:]
        return [*own[:-1], None] if any(v is not None for v in own[:-1]) else own

    def lead(own: list[float | None]) -> tuple[str, str]:
        """The number and caption of a range's newest whole week with a reading, else of its running one."""
        index, so_far = next((i, so_far) for i, so_far in lead_order(len(own)) if own[i] is not None)
        week = weeks[span - len(own) + index]
        caption = "This week so far" if so_far else (
            "Last week" if index == len(own) - 2 else f"Week of {week.day} {week:%b}"
        )
        return f"{own[index]:.{_EF_SHOWN_DECIMALS}f}", caption

    options: list[CardOption] = []
    for sport, (_label, unit, scale) in _EF.items():
        values = [
            round(scale * sum(by_week[sport][w]) / len(by_week[sport][w]), _EF_STORED_DECIMALS)
            if by_week[sport][w] else None
            for w in weeks
        ]
        if not any(v is not None for v in values):
            continue  # a chip with no data at all is left out
        # A range with no reading of its own says the newest anywhere, as the longest range has it.
        anywhere = lead(held(values, longest(keys, _EF_DEFAULT)))

        def text(key: str, values: list[float | None] = values, unit: str = unit,
                 anywhere: tuple[str, str] = anywhere) -> OptionText:
            own = held(values, key)
            inside = [v for v in own if v is not None]
            if not inside:
                return OptionText(value=anywhere[0], unit=unit, caption=anywhere[1],
                                  takeaway=f"No week with a reading in the last {RANGE_WORDS[key]}.")
            value, caption = lead(own)
            return OptionText(
                value=value, unit=unit, caption=caption,
                takeaway=(f"The {RANGE_ADJECTIVE[key]} mean is {sum(inside) / len(inside):.{_EF_SHOWN_DECIMALS}f} "
                          f"{unit}, over {fmt_count(len(inside), 'week')} with a steady aerobic session."),
            )

        whole = [w for w, v in zip(weeks[:-1], values[:-1], strict=True) if v is not None]
        plot = TrendPlot(unit=unit, start=weeks[0], end=this_monday, step="week", values=values,
                         newest_whole_week=whole[-1] if whole and values[-1] is not None else None)
        option = CardOption(key=sport, chips={"sport": sport}, takeaway="", plot=plot)
        options.append(with_ranges(option, keys, _EF_DEFAULT, text))
    return chip_view(
        options, [("sport", "Sport", [(sport, label) for sport, (label, _u, _s) in _EF.items()])],
        empty=no_data("efficiency factor"),
        ranges=range_row(starts, keys), default_range=_EF_DEFAULT if keys else None,
    )


def _aerobic_sentence(first: tuple[dt.date, float] | None, newest: float, count: int, words: str) -> str:
    if first is None or count < 2:
        return f"{fmt_count(count, 'reading')} in the last {words}."
    day, value = first
    was, now = round(value), round(newest)
    word = "Up from" if now > was else "Down from" if now < was else "Level with"
    return f"{word} {value:,.0f} on {day.day} {day:%b %Y}."


def _aerobic(session: Session, acts: list[ActivityResult], ctx: StatsContext) -> ViewPayload:
    as_of = ctx.today
    starts = {key: as_of - dt.timedelta(days=n) for key, n in AEROBIC_RANGE_DAYS.items()}
    deepest = starts["2y"]
    scores = {
        row.date: row.value
        for row in fetch_wellness_observations(session, deepest, as_of, metrics=[WellnessMetric.ENDURANCE_SCORE])
        if row.status == WellnessStatus.OBSERVED and row.value is not None
    }
    readings: dict[str, list[tuple[dt.date, float]]] = defaultdict(list)
    # How far back each series truly reaches: its first reading at all, not the first the read holds
    # (``_data.earliest_readings``; every activity is loaded already).
    reach: dict[str, dt.date] = {}
    for a in acts:
        if not a.vo2max or a.vo2max <= 0 or athlete_flagged(a.anomalies):  # no reading from a glitch (WP34)
            continue
        day = ctx.day_of(a)
        if day > as_of:
            continue
        key = f"vo2_{a.sport_type.value}"
        reach[key] = min(reach.get(key, day), day)
        if day >= deepest:
            readings[key].append((day, float(a.vo2max)))
    if scores:
        first_score = earliest_readings(session, as_of).get(WellnessMetric.ENDURANCE_SCORE, min(scores))
        reach["endurance"] = min(first_score, min(scores))
    series: dict[str, list[tuple[dt.date, float]]] = {"endurance": sorted(scores.items()), **readings}
    keys = offered(starts, _AEROBIC_DEFAULT,
                   min((reach[key] for key, points in series.items() if points), default=None))
    start = starts[longest(keys, _AEROBIC_DEFAULT)]

    options: list[CardOption] = []
    for key, _label in _METRICS:
        points = [(day, value) for day, value in series.get(key, []) if day >= start]
        if not points:
            continue  # a chip with no reading is left out
        newest_day, newest = points[-1]
        unit = None if key == "endurance" else _VO2_UNIT
        value = f"{newest:,.0f}" if key == "endurance" else f"{newest:.0f}"

        def text(range_key: str, points: list[tuple[dt.date, float]] = points, newest: float = newest,
                 newest_day: dt.date = newest_day, value: str = value, unit: str | None = unit) -> OptionText:
            inside = [p for p in points if p[0] >= starts[range_key]]
            return OptionText(
                value=value, unit=unit, caption=latest_caption(newest_day, as_of),
                takeaway=_aerobic_sentence(inside[0] if inside else None, newest, len(inside),
                                           RANGE_WORDS[range_key]),
            )

        if key == "endurance":
            days = (as_of - start).days + 1
            plot = TrendPlot(start=start, end=as_of,
                             values=[scores.get(start + dt.timedelta(days=i)) for i in range(days)])
        else:
            plot = TrendPlot(unit=_VO2_UNIT, start=start, end=as_of, sparse=True,
                             days=[(day - start).days for day, _v in points], values=[v for _d, v in points])
        option = CardOption(key=key, chips={"metric": key}, takeaway="", plot=plot)
        options.append(with_ranges(option, keys, _AEROBIC_DEFAULT, text))
    return chip_view(
        options, [("metric", "Metric", list(_METRICS))], empty=no_data("endurance score or VO2max"),
        ranges=range_row(starts, keys), default_range=_AEROBIC_DEFAULT if keys else None,
    )


def build_performance_views(session: Session, acts: list[ActivityResult], ctx: StatsContext) -> dict[str, ViewPayload]:
    return {
        "perf.efficiency": _efficiency(acts, ctx),
        "perf.aerobic": _aerobic(session, acts, ctx),
    }
