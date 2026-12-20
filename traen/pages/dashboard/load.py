"""The load cards: CTL/ATL/TSB and plan completion (weekly volume is ``volume.py``'s).

The trajectory is the load curve and the forecast's own day loop, so its week ends are
``training_forecast``'s; its range row reaches back through the history, and the projection is the
same at every range. A session counts as done or settled as the session page says: a session still
open today is not yet a miss.
"""
from __future__ import annotations

import datetime as dt

from traen.analytics.estimate_labels import LOAD_MODEL_KEYS, TSB_BANDS, TSB_BANDS_NOTE, TSB_EDGES, labels_for, tsb_band
from traen.pages.dashboard._card import RECENT_WEEKS, nothing_yet
from traen.pages.dashboard._range import longest, offered, range_row
from traen.pages.dashboard._text import day_label, no_plan, signed
from traen.pages.dashboard.plan_view import fmt_count
from traen.pages.dashboard.stats_context import TRAJECTORY_WEEKS, TRAJECTORY_WEEKS_LONGEST, StatsContext
from traen.pages.dashboard.stats_plan import COMPLETION_WEEKS, StatsSession
from traen.plan.dates import monday_of
from traen.schemas.dashboard import (
    CardOption,
    LoadDay,
    LoadSeries,
    LoadTrajectoryPlot,
    TsbBandView,
    ViewPayload,
    WeekBarsPlot,
)
from traen.schemas.execution import EXECUTED_STATUSES

#: Sticks to CTL wherever it is printed (``DESIGN.md``'s chart rule 4).
TRAJECTORY_NOTE = f"CTL, ATL and TSB describe training, not fitness. {TSB_BANDS_NOTE}"
#: The same, where CTL is printed alone (``comparison``'s CTL year over year).
CTL_NOTE = "CTL describes training, not fitness."
#: How far back the trajectory's sentence compares CTL.
_LOOK_BACK_DAYS = 28
#: The trajectory's history at each range, in weeks through today; it opens on its twelve.
_TRAJECTORY_RANGE_WEEKS = {"3m": TRAJECTORY_WEEKS, "6m": 26, "1y": 52, "2y": TRAJECTORY_WEEKS_LONGEST}
_TRAJECTORY_DEFAULT = "3m"


# ─── CTL, ATL, TSB ────────────────────────────────────────────────────────────


def projected_days(ctx: StatsContext) -> list[LoadDay]:
    """The forecast's own days, opening on today: the seed, where the history ends, unless a
    session is still due today, when today's own state in the forecast carries its load too. The
    trajectory's planned part, and the drafted weeks' load on the Calendar grid (``grid``)."""
    forecast = ctx.forecast
    if forecast is None or not forecast.seed.anchored or not forecast.days:
        return []
    days = [LoadDay(date=p.date, ctl=p.ctl, atl=p.atl, tsb=p.tsb) for p in forecast.days]
    if days[0].date == ctx.today:
        return days
    seed = forecast.seed
    return [LoadDay(date=ctx.today, ctl=seed.ctl, atl=seed.atl, tsb=seed.tsb), *days]


def _ctl_moved(per_week: float) -> str:
    """"CTL fell 2.3 a week", or "CTL held" where the change rounds to nothing."""
    if not round(per_week, 1):
        return "CTL held"
    return f"CTL {'rose' if per_week > 0 else 'fell'} {abs(per_week):.1f} a week"


def _trajectory(ctx: StatsContext) -> ViewPayload:
    """CTL today, its sentence the last four weeks' change and where the plan takes it: the same at
    every range, which only reaches the history further back."""
    today = ctx.today
    now = ctx.curve_at(today)
    if now is None or now.ctl is None:
        return nothing_yet("No load history yet.")
    starts = {key: today - dt.timedelta(weeks=n) + dt.timedelta(days=1) for key, n in _TRAJECTORY_RANGE_WEEKS.items()}
    earliest = next((p.date for p in ctx.curve if p.ctl is not None), None)
    keys = offered(starts, _TRAJECTORY_DEFAULT, earliest)
    start = starts[longest(keys, _TRAJECTORY_DEFAULT)]
    projection = projected_days(ctx)

    clauses: list[str] = []
    before = ctx.curve_at(today - dt.timedelta(days=_LOOK_BACK_DAYS))
    if before is not None and before.ctl is not None:
        clauses.append(f"{_ctl_moved((now.ctl - before.ctl) / RECENT_WEEKS)} over the last {RECENT_WEEKS} weeks")
    if projection and projection[-1].date > today:
        clauses.append(f"the plan takes it to {projection[-1].ctl:.0f} by {day_label(projection[-1].date)}")
    if not clauses:
        clauses.append(f"ATL {now.atl:.0f} and TSB {signed(now.tsb)} today")
    sentence = "; ".join(clauses)
    return ViewPayload(
        ranges=range_row(starts, keys), default_range=_TRAJECTORY_DEFAULT if keys else None,
        options=[CardOption(
            key="all", value=f"{now.ctl:.0f}", unit="CTL", caption="Chronic training load today",
            takeaway=f"{sentence[0].upper()}{sentence[1:]}.",
            plot=LoadTrajectoryPlot(
                start=start,
                end=projection[-1].date if projection else today,
                today=today,
                past=LoadSeries.of([p for p in ctx.curve if start <= p.date <= today], band_of=tsb_band),
                ahead=LoadSeries.of(projection),
                labels=ctx.forecast.labels if ctx.forecast is not None else labels_for(LOAD_MODEL_KEYS),
                bands=[TsbBandView(key=key, range=span, words=words) for key, span, words in TSB_BANDS],
                edges=list(TSB_EDGES),
            ),
        )],
        note=TRAJECTORY_NOTE,
    )


# ─── plan completion ──────────────────────────────────────────────────────────


def _settled(session: StatsSession, today: dt.date) -> bool:
    """Whether a session counts yet: done, or its day has passed. One still open today is not yet
    a miss, so it counts only once it is done."""
    return session.date < today or session.status in EXECUTED_STATUSES


def _plan_completion_card(ctx: StatsContext) -> ViewPayload:
    today = ctx.today
    this_monday = monday_of(today)
    first = this_monday - dt.timedelta(weeks=COMPLETION_WEEKS - 1)
    sessions = [s for s in ctx.sessions() if first <= s.date <= this_monday + dt.timedelta(days=6)]
    if not sessions:
        return nothing_yet(no_plan("plan completion"))

    held = [[s for s in sessions if monday_of(s.date) == first + dt.timedelta(weeks=i)]
            for i in range(COMPLETION_WEEKS)]
    plot = WeekBarsPlot(
        unit="sessions", today=today, start=first, current=COMPLETION_WEEKS - 1,
        done=[float(sum(s.status in EXECUTED_STATUSES for s in week)) for week in held],
        planned=[float(len(week)) for week in held],
    )

    settled = [s for s in sessions if _settled(s, today)]
    if not settled:
        return ViewPayload(options=[CardOption(
            key="all", plot=plot,
            takeaway=f"{fmt_count(len(sessions), 'session')} planned this week, none due yet.",
        )])
    done = sum(s.status in EXECUTED_STATUSES for s in settled)
    keys = [s for s in settled if s.key]
    takeaway = f"{done} of {len(settled)} done"
    if keys:
        takeaway += f", key sessions {sum(s.status in EXECUTED_STATUSES for s in keys)} of {len(keys)}"
    return ViewPayload(options=[CardOption(
        key="all", value=f"{100 * done / len(settled):.0f}", unit="%",
        caption=f"of the sessions due, last {COMPLETION_WEEKS} weeks",
        takeaway=takeaway + ".", plot=plot,
    )])


def build_load_views(ctx: StatsContext) -> dict[str, ViewPayload]:
    return {
        "load.trajectory": _trajectory(ctx),
        "plan.completion": _plan_completion_card(ctx),
    }
