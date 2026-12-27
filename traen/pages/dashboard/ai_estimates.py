"""The AI agents' weekly estimates over time (WORKLOG D318): "how is my curve moving between tests?" and "do the
estimated zones agree with my tested threshold?".

The agents work outside traen and save through ``record_estimate``; both cards read the weeks ``thresholds`` serves
(``analytics.ai_estimates``). A week stands at the middle of its agents. The curve's band runs from the lowest estimate
to the highest, which is how far the agents disagree, never how well the number is known (E-S306).

Beside the estimates stands what was measured: on the curve every effort the athlete called all out, at its own size
and value (E-S307); on the zones the tested threshold, replayed through the pipeline (``progress.threshold_replays``)
and only where it rested on a test or a race. An estimate sets nothing, and the zones card says so.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from traen.analytics.ability_outings import all_out_efforts
from traen.analytics.ai_estimates import (
    POINTS,
    ZONE_LIMITS,
    EstimatedWeek,
    Spread,
    estimated_weeks,
    nearest_point,
)
from traen.analytics.threshold_state.models import AnchorId
from traen.analytics.threshold_state.selector import TRUSTWORTHY_SOURCES
from traen.enums import SportType
from traen.pages.dashboard._card import chip_view
from traen.pages.dashboard._range import range_row, week_starts
from traen.pages.dashboard._text import anchor_words, day_span, measure_parts
from traen.pages.dashboard.progress import LEAD_ANCHOR, Replays, effort_words, threshold_steps
from traen.pages.dashboard.stats_context import StatsContext
from traen.plan.dates import monday_of
from traen.schemas.dashboard import (
    AiCurvePlot,
    AiZonesPlot,
    AllOutDot,
    CardOption,
    EstimatedLine,
    RangeKey,
    ViewPayload,
)

_CHIPS = [("bike", "Bike"), ("run", "Run")]
#: The lines drawn when the curve opens; the legend turns the others on (the owner, 12-27).
_SHOWN = {"bike": ("5min", "20min", "60min"), "run": ("1km", "5km", "10km", "21.1km")}
_TESTED = {"bike": (AnchorId.FTP, "FTP"), "run": (AnchorId.THRESHOLD_PACE, "threshold pace")}
#: Every range is offered from the first estimate: the all-out efforts and the tested threshold reach back before it.
_LONGEST: RangeKey = "2y"
_DEFAULT: RangeKey = "6m"
NO_ESTIMATES = "No AI estimates yet."
ZONES_NOTE = "Your training zones come from your tests, not from these."


def first_monday(today: dt.date) -> dt.date:
    """Where the longest range starts."""
    return week_starts(monday_of(today))[_LONGEST]


def _unit(sport: str) -> str:
    return "W" if sport == "bike" else "m/s"


def _drawn(sport: str, value: float) -> float:
    """An estimate in the plot's unit: watts, or its pace as a speed, so faster stands higher."""
    return value if sport == "bike" else round(1000 / value, 4)


def _between(sport: str, first: float, last: float) -> str:
    """Two estimates said as one span: "262 to 273 W", "4:02 to 4:10 /km"."""
    (one, unit), (other, _) = (measure_parts(_drawn(sport, v), _unit(sport), sport) for v in (first, last))
    return f"{one} {unit}" if one == other else f"{one} to {other} {unit}"


def _agents(week: EstimatedWeek) -> str:
    return "1 agent" if week.agents == 1 else f"{week.agents} agents"


def _curve(session: Session, ctx: StatsContext, sport: str, weeks: list[EstimatedWeek]) -> CardOption:
    start, unit, lead = first_monday(ctx.today), _unit(sport), LEAD_ANCHOR[sport]

    def column(point: str, side: str) -> list[float]:
        return [_drawn(sport, getattr(week.curve[point], side)) for week in weeks]

    # The fastest pace is the lowest number of seconds and the highest line.
    low, high = ("low", "high") if sport == "bike" else ("high", "low")
    efforts = [
        AllOutDot(date=e.day, size=effort_words(sport, e.size), value=round(e.value, 4),
                  anchor=nearest_point(sport, e.size))
        for e in all_out_efforts(session, SportType(sport)) if start <= e.day <= ctx.today
    ]
    latest = weeks[-1]
    spread: Spread = latest.curve[lead]
    value, shown = measure_parts(_drawn(sport, spread.median), unit, sport)
    last = "no all-out effort in the last 2 years"
    if efforts:
        held, held_unit = measure_parts(efforts[-1].value, unit, sport)
        last = (f"last all-out effort {efforts[-1].size} at {held} {held_unit}, "
                f"{day_span(efforts[-1].date, efforts[-1].date, today=ctx.today)}")
    return CardOption(
        key=sport, chips={"sport": sport}, value=value, unit=shown,
        caption=f"{anchor_words(lead)}, AI-estimated {day_span(latest.day, latest.day, today=ctx.today)}",
        takeaway=f"{_agents(latest)}, {_between(sport, spread.low, spread.high)}; {last}.",
        plot=AiCurvePlot(
            sport=sport, unit=unit, start=start, end=ctx.today, days=[week.day for week in weeks],
            agents=[week.agents for week in weeks], efforts=efforts,
            lines=[EstimatedLine(anchor=point, shown=point in _SHOWN[sport], medians=column(point, "median"),
                                 lows=column(point, low), highs=column(point, high)) for point in POINTS[sport]],
        ),
    )


def _zones(ctx: StatsContext, sport: str, weeks: list[EstimatedWeek], replays: Replays) -> CardOption:
    start, unit = first_monday(ctx.today), _unit(sport)
    anchor, name = _TESTED[sport]
    tested = threshold_steps(replays, anchor, start, TRUSTWORTHY_SOURCES)
    latest = weeks[-1]
    # The lower number first, so of two paces the faster, as Profile writes a zone.
    z4 = ("Z3/Z4", "Z4/Z5") if sport == "bike" else ("Z4/Z5", "Z3/Z4")
    first, last = (measure_parts(_drawn(sport, latest.zones[limit].median), unit, sport) for limit in z4)
    said = f"no tested {name} is in use" if replays is not None else f"the tested {name} couldn't be read"
    if tested and tested[-1].value is not None and tested[-1].source_date is not None:
        value, shown = measure_parts(tested[-1].value, unit, sport)
        day = tested[-1].source_date
        said = f"the tested {name} is {value} {shown}, from {day_span(day, day, today=ctx.today)}"
    return CardOption(
        key=sport, chips={"sport": sport}, value=f"{first[0]}–{last[0]}", unit=first[1],
        caption=f"Z4, AI-estimated {day_span(latest.day, latest.day, today=ctx.today)}",
        takeaway=f"{_agents(latest)}; {said}.",
        plot=AiZonesPlot(
            sport=sport, unit=unit, start=start, end=monday_of(ctx.today) + dt.timedelta(days=6),
            weeks=[week.monday for week in weeks], tested=tested,
            limits=[[_drawn(sport, week.zones[limit].median) for week in weeks] for limit in ZONE_LIMITS],
        ),
    )


def build_ai_views(session: Session, ctx: StatsContext, replays: Replays) -> dict[str, ViewPayload]:
    starts = week_starts(monday_of(ctx.today))
    weeks = {sport: known for sport, _ in _CHIPS
             if (known := [w for w in estimated_weeks(session, sport) if w.monday >= starts[_LONGEST]])}
    rows = [("sport", "Sport", _CHIPS)]
    ranges = {"ranges": range_row(starts, list(starts)), "default_range": _DEFAULT} if weeks else {}
    return {
        "perf.ai_curve": chip_view(
            [_curve(session, ctx, sport, known) for sport, known in weeks.items()], rows, empty=NO_ESTIMATES, **ranges),
        "perf.ai_zones": chip_view(
            [_zones(ctx, sport, known, replays) for sport, known in weeks.items()], rows, empty=NO_ESTIMATES,
            **ranges, note=ZONES_NOTE if weeks else None),
    }
