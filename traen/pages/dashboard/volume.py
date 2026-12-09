"""The volume cards: weekly volume and long sessions, done and planned on one axis.

**Weekly volume** (``load.weekly``, the id Weekly load had, so its deep links and saved orders still
land on it) puts a sport and a measure on two rows: TSS, hours or kilometres, for all sports or one.
It opens on TSS for All, which is what Weekly load showed: the same sums (``StatsContext.week_load``
and ``expected_load``). A distance is offered only for a sport that records one (run, ride, swim) and
has no planned bars: a plan states a distance for only some sessions. **Long sessions** gives each
week's longest run or ride, as a time or a distance.

A session's week is that of its day on the ATHLETE'S calendar: the UTC date put a session after
local midnight in the week before (BH-61). Both cards have the range row (``_range``), opening on
their 26 weeks. One pass over the activities serves both (``build_volume_views``).

A Weekly volume bar opens its week on the Calendar. A Long sessions bar opens the session it stands
for (``_long_session``): a past week's longest done, a drafted week's longest planned, and on this
week's the taller of the two its bar draws.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Callable

from sqlalchemy.orm import Session

from traen.analytics.week import activity_keys
from traen.db.models import ActivityResult
from traen.pages.dashboard._card import (
    chip_view,
    past_week_words,
    volume_option,
    week_bars,
    week_name,
)
from traen.pages.dashboard._range import (
    RANGE_WORDS,
    WEEKS,
    longest,
    offered,
    range_row,
    week_starts,
    with_ranges,
)
from traen.pages.dashboard._text import duration_parts, duration_text, km_text
from traen.pages.dashboard.stats_context import WEEKS_BACK, StatsContext, WeekSlot
from traen.plan.dates import monday_of
from traen.schemas.dashboard import CardOption, OptionText, ViewPayload, WeekBar, WeekSession

_SPORTS = (("all", "All"), ("run", "Run"), ("bike", "Bike"), ("swim", "Swim"), ("strength", "Strength"))
_VOLUME_MEASURES = (("tss", "TSS"), ("hours", "Hours"), ("km", "Km"))
#: The sports that record a distance: the only ones a distance chip is offered for.
DISTANCE_SPORTS = ("run", "bike", "swim")
_LONG_SPORTS = (("run", "Run"), ("bike", "Bike"))
_LONG_MEASURES = (("time", "Time"), ("km", "Km"))
_DEFAULT_RANGE = "6m"

_Weekly = dict[str, dict[dt.date, float]]
_WeeklyActivity = dict[str, dict[dt.date, ActivityResult]]


def _sunday(day: dt.date) -> dt.date:
    return day + dt.timedelta(days=6)


class WeekVolumes:
    """One pass over the activities: each sport's minutes, distance, longest session and longest
    distance per week, and All's, on the athlete's calendar. ``longest`` and ``farthest`` keep the
    activity itself (the first of equals), so a Long sessions bar can open it. The Calendar grid
    reads a week's done minutes from it (``grid``)."""

    def __init__(self, acts: list[ActivityResult], ctx: StatsContext) -> None:
        self.minutes: _Weekly = defaultdict(lambda: defaultdict(float))
        self.km: _Weekly = defaultdict(lambda: defaultdict(float))
        self.longest: _WeeklyActivity = defaultdict(dict)
        self.farthest: _WeeklyActivity = defaultdict(dict)
        self.first: dict[str, dt.date] = {}
        for a in acts:
            sport = a.sport_type.value
            day = ctx.day_of(a)
            week = monday_of(day)
            mins = float(a.duration_minutes or 0)
            for key in ("all", sport):
                self.minutes[key][week] += mins
                self.first.setdefault(key, day)
            held = self.longest[sport].get(week)
            if mins > 0 and (held is None or mins > float(held.duration_minutes or 0)):
                self.longest[sport][week] = a
            if a.distance_km:
                self.km[sport][week] += a.distance_km
                held = self.farthest[sport].get(week)
                if held is None or a.distance_km > (held.distance_km or 0.0):
                    self.farthest[sport][week] = a


# ─── weekly volume ────────────────────────────────────────────────────────────


def _measure_option(
    ctx: StatsContext, weeks: WeekVolumes, sport: str, measure: str, weeks_back: int,
) -> CardOption | None:
    one = None if sport == "all" else sport
    chips = {"sport": sport, "measure": measure}
    key = f"{measure}.{sport}"
    if measure == "tss":
        plot = week_bars(
            ctx, unit="TSS", weeks_back=weeks_back,
            done=lambda day: round(ctx.week_load(day, one), 1),
            planned=lambda day: round(ctx.expected_load(day, _sunday(day), one), 1),
        )
        return volume_option(
            key, chips, plot,
            parts=lambda amount: (f"{amount:,.0f}", "TSS"),
            plain=lambda amount: f"{amount:,.0f}",
            said=lambda amount: f"{amount:,.0f} TSS",
        )
    if measure == "hours":
        plot = week_bars(
            ctx, unit="h", weeks_back=weeks_back,
            # Three decimals, so the card's h:mm reads the session minutes back to the minute.
            done=lambda day: round(weeks.minutes[sport].get(day, 0.0) / 60, 3),
            planned=lambda day: round(ctx.expected_minutes(day, _sunday(day), one) / 60, 3),
        )
        return volume_option(
            key, chips, plot,
            parts=lambda hours: duration_parts(hours * 60),
            plain=lambda hours: duration_text(hours * 60),
            said=lambda hours: duration_text(hours * 60),
        )
    if sport not in DISTANCE_SPORTS:
        return None
    plot = week_bars(ctx, unit="km", weeks_back=weeks_back,
                     done=lambda day: round(weeks.km[sport].get(day, 0.0), 2), planned=None)
    return volume_option(
        key, chips, plot,
        parts=lambda km: (km_text(km), "km"),
        plain=km_text,
        said=lambda km: f"{km_text(km)} km",
    )


def build_volume_views(session: Session, acts: list[ActivityResult], ctx: StatsContext) -> dict[str, ViewPayload]:
    """Weekly volume and Long sessions, over one pass of the activities."""
    weeks = WeekVolumes(acts, ctx)
    return {"load.weekly": _weekly_volume(weeks, ctx), "vol.longest": _long_sessions(session, weeks, ctx)}


def _weekly_volume(weeks: WeekVolumes, ctx: StatsContext) -> ViewPayload:
    starts = week_starts(monday_of(ctx.today))
    keys = offered(starts, _DEFAULT_RANGE, weeks.first.get("all"))
    span = WEEKS[longest(keys, _DEFAULT_RANGE)]
    options = [
        option
        for measure, _m in _VOLUME_MEASURES for sport, _s in _SPORTS
        if (option := _measure_option(ctx, weeks, sport, measure, span)) is not None
    ]
    return chip_view(
        options, [("sport", "Sport", list(_SPORTS)), ("measure", "Measure", list(_VOLUME_MEASURES))],
        empty=f"No training recorded in the last {WEEKS_BACK} weeks.",
        ranges=range_row(starts, keys), default_range=_DEFAULT_RANGE if keys else None,
    )


# ─── long sessions ────────────────────────────────────────────────────────────


def _long_text(
    key: str, weeks: list[WeekBar], said: Callable[[float], str], start: dt.date, words: str, *, two_years: bool,
) -> OptionText:
    """A sport's long sessions at one range: the number is this week's longest once it has one, else
    the last week that had one; the sentence names the longest inside the range."""
    done = [w for w in weeks if w.done]
    lead = done[-1]
    if lead.state == "current":
        caption = "This week so far" + (f", of {said(lead.planned)} planned" if lead.planned else "")
    else:
        caption = f"Longest {past_week_words(lead, weeks)}"
    value, unit = (duration_parts(lead.done or 0.0) if key == "time" else (km_text(lead.done or 0.0), "km"))
    inside = [w for w in done if w.start >= start]
    if not inside:
        return OptionText(value=value, unit=unit, caption=caption, takeaway=f"None in the last {words}.")
    best = max(inside, key=lambda w: w.done or 0.0)
    return OptionText(
        value=value, unit=unit, caption=caption,
        takeaway=f"The longest in the last {words} was {said(best.done or 0.0)}, in "
                 f"{week_name(best, with_year=two_years)}.",
    )


def _longest_planned(ctx: StatsContext, sport: str) -> Callable[[dt.date], float | None]:
    """A week's longest drafted session of a sport, in minutes, by its Monday; None with none drafted."""
    def minutes(day: dt.date) -> float | None:
        drafted = ctx.longest_drafted(day, _sunday(day), sport)
        return None if drafted is None else drafted.minutes or 0.0
    return minutes


def _long_session(
    ctx: StatsContext, slot: WeekSlot, sport: str, done: dict[dt.date, ActivityResult], keys: dict[str, str], *,
    planned: bool,
) -> WeekSession | None:
    """The session a week's bar stands for, the top of what the bar draws: the week's longest done
    activity, or its longest drafted session where that outline stands above it (a week ahead, and
    this week until a session done is as long); None for a week with neither."""
    act = done.get(slot.monday) if slot.state != "drafted" else None
    if planned and slot.state != "past" and ctx.drafted(slot.iso_week):
        drafted = ctx.longest_drafted(slot.monday, _sunday(slot.monday), sport)
        if drafted is not None and drafted.id and (
            act is None or float(act.duration_minutes or 0) < (drafted.minutes or 0.0)
        ):
            return WeekSession(session_id=drafted.id)
    key = keys.get(str(act.id)) if act is not None else None
    return WeekSession(activity_key=key) if key else None


def _long_option(
    ctx: StatsContext, weeks: WeekVolumes, sport: str, measure: str, starts: dict[str, dt.date], keys: list[str],
    activity_keys_of: dict[str, str],
) -> CardOption | None:
    span = WEEKS[longest(keys, _DEFAULT_RANGE)]
    if measure == "time":
        longest_of = weeks.longest[sport]
        plot = week_bars(
            ctx, unit="min", weeks_back=span,
            done=lambda day: float(round(longest_of[day].duration_minutes or 0)) if day in longest_of else 0.0,
            planned=_longest_planned(ctx, sport),
            sessions=lambda slot: _long_session(ctx, slot, sport, longest_of, activity_keys_of, planned=True),
        )
        said = duration_text
    else:
        farthest_of = weeks.farthest[sport]
        plot = week_bars(
            ctx, unit="km", weeks_back=span,
            done=lambda day: round(farthest_of[day].distance_km or 0.0, 2) if day in farthest_of else 0.0,
            planned=None,
            sessions=lambda slot: _long_session(ctx, slot, sport, farthest_of, activity_keys_of, planned=False),
        )

        def said(km: float) -> str:
            return f"{km_text(km)} km"
    bars = plot.bars()
    chips = {"sport": sport, "measure": measure}
    if not any(w.done for w in bars):
        drafted = [w.planned for w in bars if w.planned]
        if not drafted:
            return None
        return CardOption(key=f"{measure}.{sport}", chips=chips, plot=plot,
                          takeaway=f"Nothing done yet, the longest planned is {said(max(drafted))}.")
    option = CardOption(key=f"{measure}.{sport}", chips=chips, plot=plot, takeaway="")
    return with_ranges(option, keys, _DEFAULT_RANGE, lambda r: _long_text(
        measure, bars, said, starts[r], RANGE_WORDS[r], two_years=r == "2y"))


def _long_sessions(session: Session, weeks: WeekVolumes, ctx: StatsContext) -> ViewPayload:
    starts = week_starts(monday_of(ctx.today))
    earliest = min((weeks.first[s] for s, _l in _LONG_SPORTS if s in weeks.first), default=None)
    keys = offered(starts, _DEFAULT_RANGE, earliest)
    # The activity pages open by the provider key: read for the bars the card draws only, in one query.
    first = ctx.week_frame(WEEKS[longest(keys, _DEFAULT_RANGE)])[0].monday
    shown = {
        str(a.id)
        for by_sport in (weeks.longest, weeks.farthest) for sport, _l in _LONG_SPORTS
        for week, a in by_sport[sport].items() if week >= first
    }
    keys_of = activity_keys(session, shown)
    options = [
        option
        for measure, _m in _LONG_MEASURES for sport, _s in _LONG_SPORTS
        if (option := _long_option(ctx, weeks, sport, measure, starts, keys, keys_of)) is not None
    ]
    return chip_view(
        options, [("sport", "Sport", list(_LONG_SPORTS)), ("measure", "Measure", list(_LONG_MEASURES))],
        empty=f"No run or ride recorded in the last {WEEKS_BACK} weeks.",
        ranges=range_row(starts, keys), default_range=_DEFAULT_RANGE if keys else None,
    )
