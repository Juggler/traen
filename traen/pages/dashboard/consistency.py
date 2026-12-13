"""The consistency card (``cons.heatmap``): a GitHub-contributions-style calendar of the last 52 weeks.

There is no streak: the voice guide bans streaks, and a streak counts rest days as breaks when they
are part of training (the redesign's §7).

Each day is one kind (WORKLOG D282), the first that holds:

1. **ill**: a recorded illness covers it (``items_read.ill_days``, the one rule), trained on or not;
2. **training**: an activity started on it; its shade is the day's summed load;
3. **missed**: before today, a session planned on it that no activity completed;
4. **planned**: today, with a session still to do;
5. **rest**: the plan reaches it, and none of the day's sessions is left undone: nothing was planned on
   it, or what was got done on another day of its week. The plan reaches a week that holds planned
   sessions from its Monday, or, where the week before holds none (the plan starts or resumes in it),
   from its first session's day;
6. **not planned** (no kind): no plan reaches it, or its week's summary failed, and nothing was done.

Which activity completes a session is the week summary's (``analytics.week.get_planned_summary``,
the completion rule in ``plan.completion``), which the screens, ``week_review`` and
``query_training_data``'s ``planned_sessions`` read too, so a day missed here is missed there. The
summary sees its own ISO week only, so a Sunday session done on the Monday after reads missed, as it
does there. A week whose summary fails claims no rest and no miss. A commitment (a commute, a club swim) is no plan
session, so it makes no day missed. The illnesses are the snapshot's one read (``build_dashboard_snapshot``):
a role that cannot read the plan store hands None, and the calendar has no ill day.

Every day is the ATHLETE'S: ``started_at`` reads back naive UTC, and its own date put a session after
local midnight on the day before (BH-61).
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import NamedTuple

import structlog
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from traen.analytics.week import get_planned_summary
from traen.db.errors import log_swallowed
from traen.db.models import ActivityResult
from traen.pages.dashboard._card import nothing_yet
from traen.pages.dashboard._text import no_data
from traen.pages.dashboard.stats_context import StatsContext
from traen.plan.dates import monday_of, week_monday
from traen.plan.items_read import IllnessSpan, ill_days
from traen.schemas.dashboard import CardOption, DayKind, HeatmapCell, HeatmapPlot, ViewPayload

logger = structlog.get_logger(__name__)

#: A fixed 52 weeks, so the calendar reads like a year.
_DAYS = 52 * 7


class _PlanDays(NamedTuple):
    #: Each planned week's Monday in the window, to the first day the plan reaches in it (the module
    #: docstring, rule 5).
    reach: dict[dt.date, dt.date]
    #: Each day's planned sessions no activity completed.
    undone: dict[dt.date, int]


def _plan_days(session: Session, ctx: StatsContext, start: dt.date) -> _PlanDays:
    """The planned weeks from ``start``'s through today's, each with the first day the plan reaches in
    it, and each day's sessions left undone, by the week summary's matching (the module docstring)."""
    reach: dict[dt.date, dt.date] = {}
    undone: dict[dt.date, int] = defaultdict(int)
    first = monday_of(start)
    held = {week_monday(iso) for iso, week in ctx.week_files.items() if week.sessions}
    for iso, week in sorted(ctx.week_files.items()):
        monday = week_monday(iso)
        if not week.sessions or not first <= monday <= ctx.today:
            continue
        try:
            sessions = get_planned_summary(session, iso).sessions
        except SQLAlchemyError:
            raise
        except Exception as exc:  # noqa: BLE001 — a bad week stays fail-soft, as in the stats plan
            log_swallowed(logger, "consistency: week summary failed; its days claim no rest or miss", exc,
                          iso_week=iso)
            continue
        if not sessions:
            continue
        resumes = monday - dt.timedelta(days=7) not in held
        reach[monday] = min(entry.date for entry in sessions) if resumes else monday
        for entry in sessions:
            if not entry.executed:
                undone[entry.date] += 1
    return _PlanDays(reach=reach, undone=dict(undone))


def _kind(day: dt.date, today: dt.date, *, ill: bool, trained: bool, undone: int, planned: bool) -> DayKind | None:
    """The day's kind: the first of the module docstring's rules that holds."""
    if ill:
        return "ill"
    if trained:
        return "training"
    if undone:
        return "missed" if day < today else "planned"
    return "rest" if planned else None


def build_consistency_view(
    session: Session, acts: list[ActivityResult], ctx: StatsContext, *, illnesses: list[IllnessSpan] | None,
) -> ViewPayload:
    as_of = ctx.today
    window_start = as_of - dt.timedelta(days=_DAYS - 1)

    # A "training day" is any day with >=1 activity in the window — even if the
    # session was unscored (load_score None) — so it never reads as a rest day.
    daily_load: dict[dt.date, float] = defaultdict(float)
    activity_days: set[dt.date] = set()
    for a in acts:
        day = ctx.day_of(a)
        if window_start <= day <= as_of:
            activity_days.add(day)
            daily_load[day] += a.load_score or 0.0
    if not activity_days:
        return nothing_yet(no_data("training load"))

    ill = ill_days(illnesses, window_start, as_of, today=as_of) if illnesses else {}
    plan = _plan_days(session, ctx, window_start)

    # value = summed load on training days (0.0 when sessions were unscored → rendered as the
    # faintest shade); None on a day with no activity at all.
    cells: list[HeatmapCell] = []
    loads: list[float] = []
    for offset in range(_DAYS):
        day = window_start + dt.timedelta(days=offset)
        trained = day in activity_days
        value = round(daily_load.get(day, 0.0), 1) if trained else None
        if value is not None:
            loads.append(value)
        undone = plan.undone.get(day, 0)
        reach = plan.reach.get(monday_of(day))
        kind = _kind(day, as_of, ill=day in ill, trained=trained, undone=undone,
                     planned=reach is not None and day >= reach)
        cells.append(HeatmapCell(date=day.isoformat(), value=value, kind=kind, undone=undone))

    # vmax: the 95th percentile of daily load, so an outlier does not blow the scale.
    ordered = sorted(loads)
    vmax = ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]
    days = len(activity_days)
    return ViewPayload(options=[CardOption(
        key="all",
        value=str(days), unit="day" if days == 1 else "days", caption="with training, last 52 weeks",
        takeaway=(
            f"That is {100 * days / _DAYS:.0f}% of days, "
            f"at a mean of {sum(loads) / len(loads):.0f} TSS on those days."
        ),
        plot=HeatmapPlot(cells=cells, unit="load", vmax=vmax),
    )])
