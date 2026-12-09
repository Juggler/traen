"""The Calendar's wide-screen grid (``PageName.GRID``): four consecutive weeks, the one before the
focus week first, each Today's summary of the week (``plan_view.build_week_summaries``: its
sessions as tiles, what was recorded unplanned, the commitments due) beside its figures.

**One source per question** (``wiki/ui-ux.md``, charts rule 9). Every figure is read from the
context Stats' cards read (``StatsContext``), built once for the page from the whole history, so the
grid, Stats and the athlete's Claude give one answer for a week:

- **Trained**, for a week that has begun: its minutes and TSS through today as Weekly volume reads
  them (``volume.WeekVolumes``, ``StatsContext.week_load``), everything done, unplanned and
  commutes included.
- **Planned**, only for a week the plan stored and only where it holds a session or a commitment
  (a week of role alone shows its hours aimed for, not a plan). This week, and a drafted week up to
  the last drafted Sunday, read Stats' expected minutes and load (``expected_minutes``,
  ``expected_load``: the sessions and the standing commitments). Stats estimates nothing else, so a
  past week, and a drafted week past an undrafted hole, take the same sum over their own plan, the
  sessions' minutes and the commitments' expected minutes, and no TSS.
- **Load** at the week's end: a past week's Sunday and this week's today from the history (this
  week never reads the forecast's first day, which adds what is still due today), banded
  (``tsb_band``); a drafted week's Sunday from the forecast's own day loop (``load.projected_days``),
  never banded and never past the last drafted Sunday. None where the history holds none yet, and
  before the curve Stats reads begins (``stats_context.CURVE_DAYS``, its longest range).
- **A session's TSS**: done, the load of the activity the week's matching gave it
  (``get_week_execution_summary``, which every tile's status reads); planned, the forecast
  estimator's (``StatsContext.planned``), which covers this week and the drafted weeks only, so a
  missed session of a past week has none.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from traen.analytics.commitment_view import occurrences_for
from traen.analytics.estimate_labels import TSB_BANDS, tsb_band
from traen.analytics.week import get_week_execution_summary
from traen.db.models import ActivityResult
from traen.memo import bounded_reads
from traen.pages.dashboard._data import load_activities
from traen.pages.dashboard.load import TRAJECTORY_NOTE, projected_days
from traen.pages.dashboard.plan_view import build_week_summaries
from traen.pages.dashboard.stats_context import StatsContext, build_stats_context
from traen.pages.dashboard.volume import WeekVolumes
from traen.plan.commitments import CommitmentOccurrence
from traen.plan.dates import iso_week_of, week_monday
from traen.plan.items_read import set_weeks
from traen.plan.loader import stored_week_labels
from traen.schemas.dashboard import (
    CalendarGridPayload,
    CalendarGridWeek,
    GridLoad,
    GridSessionLoad,
    GridWeekFigures,
    GridWeekState,
    TsbBandView,
    WeekSummaryView,
)

#: The grid's rows: how many weeks come before the focus week, and how many there are.
WEEKS_BEFORE = 1
WEEKS_SHOWN = 4


def grid_weeks(focus_week: str) -> list[str]:
    """The grid's ISO weeks for ``focus_week``, oldest first: a ``ValueError`` for a label that names
    no week, an ``OverflowError`` for one whose rows run past the calendar's ends."""
    monday = week_monday(focus_week)
    return [iso_week_of(monday + dt.timedelta(weeks=row - WEEKS_BEFORE)) for row in range(WEEKS_SHOWN)]


def build_calendar_grid(session: Session, *, as_of: dt.date, focus_week: str | None) -> CalendarGridPayload:
    """The grid around ``focus_week`` (None: the athlete's current week) on the athlete's ``as_of``."""
    current = iso_week_of(as_of)
    focus = focus_week or current
    isos = grid_weeks(focus)
    with bounded_reads():
        labels = stored_week_labels(session)
        week_items = set_weeks(session)
        weeks = build_week_summaries(session, as_of=as_of, iso_weeks=isos, week_items=week_items)
        matched = {iso: _matched(session, iso) for iso in isos}
    # The figures read the whole history, as Stats does: outside the bounded reads.
    acts = load_activities(session, as_of)
    figures = _Figures(session, acts, build_stats_context(session, acts, as_of=as_of, plan=None), isos)
    return CalendarGridPayload(
        today=as_of, current_week=current, focus_week=focus, available_weeks=labels,
        role_weeks=sorted(week_items), note=TRAJECTORY_NOTE,
        bands=[TsbBandView(key=key, range=span, words=words) for key, span, words in TSB_BANDS],
        weeks=[
            CalendarGridWeek(**dict(week), figures=figures.of(week),
                             session_loads=figures.session_loads(week, matched[week.iso_week]))
            for week in weeks
        ],
    )


def _matched(session: Session, iso_week: str) -> dict[str, str]:
    """Each session's matched activity id in the week, from the matching its tiles' statuses read
    (memoised by the request); none when that matching fails (its tiles then say so alone, as
    ``plan_view.executed_week_sessions`` reads it)."""
    try:
        planned = get_week_execution_summary(session, iso_week).planned
    except SQLAlchemyError:
        raise
    except Exception:  # noqa: BLE001 — the week report's failure is logged already
        return {}
    if planned is None:
        return {}
    return {entry.id: entry.matched_activity_id for entry in planned.sessions if entry.matched_activity_id}


def _one(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


class _Figures:
    """The grid weeks' figures, from one Stats context (the module docstring's rules)."""

    def __init__(self, session: Session, acts: list[ActivityResult], ctx: StatsContext, isos: list[str]) -> None:
        self.session, self.ctx = session, ctx
        self.first, self.last = week_monday(isos[0]), week_monday(isos[-1]) + dt.timedelta(days=6)
        self.minutes = WeekVolumes(acts, ctx).minutes["all"]
        self.activities = {str(a.id): a for a in acts}
        self.planned_tss = {p.id: p.tss for p in ctx.planned if p.id}
        self.projected = {day.date: day for day in projected_days(ctx)}
        self._occurrences: list[CommitmentOccurrence] | None = None

    def of(self, week: WeekSummaryView) -> GridWeekFigures:
        monday, sunday = week.start_date, week.end_date
        state = self._state(week.iso_week, monday, sunday)
        begun = state in ("past", "current")
        planned_minutes, planned_tss = self._planned(week, state)
        return GridWeekFigures(
            state=state,
            trained_minutes=_one(self.minutes.get(monday, 0.0)) if begun else None,
            trained_tss=_one(self.ctx.week_load(monday)) if begun else None,
            planned_minutes=planned_minutes, planned_tss=planned_tss,
            load=self._load(state, sunday),
        )

    def session_loads(self, week: WeekSummaryView, matched: dict[str, str]) -> dict[str, GridSessionLoad]:
        loads: dict[str, GridSessionLoad] = {}
        for tile in week.sessions:
            activity = self.activities.get(matched.get(tile.id, ""))
            loads[tile.id] = GridSessionLoad(
                done=_one(activity.load_score) if activity is not None else None,
                planned=self.planned_tss.get(tile.id),
            )
        return loads

    def _state(self, iso_week: str, monday: dt.date, sunday: dt.date) -> GridWeekState:
        today = self.ctx.today
        if sunday < today:
            return "past"
        if monday <= today:
            return "current"
        return "drafted" if self.ctx.drafted(iso_week) else "undrafted"

    def _in_stats(self, state: GridWeekState, sunday: dt.date) -> bool:
        """Whether Stats' context estimates the week: this week, or a drafted one up to the last
        drafted Sunday."""
        last = self.ctx.last_drafted_sunday()
        return state == "current" or (state == "drafted" and last is not None and sunday <= last)

    def _planned(self, week: WeekSummaryView, state: GridWeekState) -> tuple[float | None, float | None]:
        ctx, monday, sunday = self.ctx, week.start_date, week.end_date
        if not ctx.drafted(week.iso_week):
            return None, None
        if self._in_stats(state, sunday):
            held = any(monday <= p.date <= sunday for p in ctx.planned) or any(
                monday <= o.day <= sunday for o in ctx.occurrences)
            if not held:
                return None, None
            return _one(ctx.expected_minutes(monday, sunday)), _one(ctx.expected_load(monday, sunday))
        due = [o for o in self._span_occurrences() if monday <= o.day <= sunday]
        if not week.sessions and not due:
            return None, None
        return _one(sum(s.duration_min or 0.0 for s in week.sessions) + sum(o.duration_minutes for o in due)), None

    def _span_occurrences(self) -> list[CommitmentOccurrence]:
        """The commitments' occurrences over the grid's four weeks, read once, when a week outside
        Stats' context needs them."""
        if self._occurrences is None:
            self._occurrences = occurrences_for(self.session, start=self.first, end=self.last)
        return self._occurrences

    def _load(self, state: GridWeekState, sunday: dt.date) -> GridLoad | None:
        ctx = self.ctx
        if state == "past":
            point, projected = ctx.curve_at(sunday), False
        elif state == "current":
            point, projected = ctx.curve_at(ctx.today), False
        elif self._in_stats(state, sunday):
            point, projected = self.projected.get(sunday), True
        else:
            return None
        if point is None or (point.ctl is None and point.atl is None and point.tsb is None):
            return None
        return GridLoad(
            on=point.date, ctl=_one(point.ctl), atl=_one(point.atl), tsb=_one(point.tsb),
            band=None if projected else tsb_band(point.tsb), projected=projected,
        )
