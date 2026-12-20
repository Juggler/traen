"""What the Stats cards share, gathered once per snapshot: done load by the athlete's day, the
load curve, the drafted sessions with their estimated load, the commitments expected beside them,
the forecast and the canonical session statuses.

Every number is read from an analytic the athlete's Claude also reads (the forecast, the load
model, the week report), so the athlete and their Claude never see two answers. The horizon rule
lives here, in the data: a week carries numbers only where they exist (done up to today, the
forecast estimator's load for drafted weeks, nothing past the first undrafted one), so no chart
can extrapolate past what is drafted. Nothing here reads the season plan: its blocks, races,
targets and exit criteria are on no chart; the season is the Plan screen's, read from the plan
store, and the old season row is read by nothing (``confined-names``). The sport closures a
standing fact's window declares suppress a commitment's occurrences for every reader alike
(``commitment_view``).
"""
from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

import structlog
from pydantic import BaseModel, ConfigDict, PrivateAttr
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from traen.analytics.commitment_view import occurrences_for
from traen.analytics.forecast.estimator import estimate_session_tss
from traen.analytics.forecast.models import ForecastResult
from traen.analytics.forecast.projection import anchor_day_inputs, assemble_forecast
from traen.analytics.load import DailyLoadPoint, compute_load_curve, seed_state
from traen.analytics.prediction.snapshot import DayInputs
from traen.analytics.zones_view import day_inputs
from traen.db.errors import log_swallowed
from traen.db.models import ActivityResult
from traen.pages.dashboard.stats_plan import StatsPlan, StatsSession
from traen.plan.commitments import CommitmentOccurrence
from traen.plan.dates import iso_week_of, monday_of, session_date, week_monday
from traen.plan.loader import load_all_weeks
from traen.plan.match_source import day_of_week
from traen.plan.schema import WeekFile
from traen.timezone import athlete_day, athlete_zone

logger = structlog.get_logger(__name__)

#: How far back the done-and-planned cards reach at their default range (6m), through the current week.
WEEKS_BACK = 26
#: How far back the CTL, ATL, TSB card reaches at its default range (3m).
TRAJECTORY_WEEKS = 12
#: How far back the CTL, ATL, TSB card reaches at its longest range (2y).
TRAJECTORY_WEEKS_LONGEST = 104
#: Enough curve for the trajectory's longest range plus the 4-week look-back its takeaway reads.
CURVE_DAYS = (TRAJECTORY_WEEKS_LONGEST + 4) * 7
#: The calendar years the year-over-year cards draw: this one and the five before it (the owner, 12-20).
YEARS_OVER_YEAR = 6

WeekState = Literal["past", "current", "drafted"]


class PlannedDay(BaseModel):
    """One drafted session with the forecast estimator's load for it."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str | None = None  # the session's id, which its page opens by
    date: dt.date
    sport: str
    minutes: float | None
    tss: float
    test: bool
    protocol: str | None = None  # a test's test_protocol_id


class WeekSlot(BaseModel):
    """One week of the done-and-planned axis."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    monday: dt.date
    iso_week: str
    state: WeekState


class StatsContext(BaseModel):
    """Everything the cards read, gathered once per snapshot."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    today: dt.date
    week_files: dict[str, WeekFile]
    plan: StatsPlan | None
    curve: list[DailyLoadPoint]
    day_load: dict[dt.date, float]
    #: Each activity's day on the athlete's calendar, by its id: worked out once for every card that
    #: reads the snapshot's activities by their day (``day_of``).
    activity_days: dict[uuid.UUID, dt.date]
    #: Each sport's done load by the athlete's day, as ``day_load`` sums every sport.
    sport_day_load: dict[str, dict[dt.date, float]]
    planned: list[PlannedDay]
    occurrences: list[CommitmentOccurrence]
    forecast: ForecastResult | None
    #: Each week frame drawn so far, by its weeks back: every card on one range shares one.
    _frames: dict[int, list[WeekSlot]] = PrivateAttr(default_factory=dict)
    #: Each sport's done load by week (None: every sport), summed once for every card.
    _week_loads: dict[str | None, dict[dt.date, float]] = PrivateAttr(default_factory=dict)
    #: The curve by its day, filled on the first ``curve_at``.
    _curve_by_day: dict[dt.date, DailyLoadPoint] = PrivateAttr(default_factory=dict)

    def sessions(self) -> list[StatsSession]:
        return [s for week in self.plan.weeks for s in week.sessions] if self.plan else []

    def day_of(self, activity: ActivityResult) -> dt.date:
        """An activity's day on the athlete's calendar (``athlete_day``), one of the snapshot's."""
        return self.activity_days[activity.id]

    def drafted(self, iso_week: str) -> bool:
        return iso_week in self.week_files

    def last_drafted_sunday(self) -> dt.date | None:
        return _last_drafted_sunday(self.week_files, self.today)

    def curve_at(self, day: dt.date) -> DailyLoadPoint | None:
        if not self._curve_by_day:
            self._curve_by_day.update((p.date, p) for p in self.curve)
        return self._curve_by_day.get(day)

    def week_frame(self, weeks_back: int = WEEKS_BACK) -> list[WeekSlot]:
        """The done-and-planned axis: ``weeks_back`` weeks through the current one, on through the
        last drafted week, stopping at the first undrafted hole: nothing past it is drafted either.
        Built once per ``weeks_back`` and shared, so a caller never changes it."""
        frame = self._frames.get(weeks_back)
        if frame is None:
            frame = self._frames[weeks_back] = self._week_frame(weeks_back)
        return frame

    def _week_frame(self, weeks_back: int) -> list[WeekSlot]:
        this_monday = monday_of(self.today)
        last = self.last_drafted_sunday() or this_monday + dt.timedelta(days=6)
        slots: list[WeekSlot] = []
        day = this_monday - dt.timedelta(weeks=weeks_back - 1)
        while day <= last:
            iso = iso_week_of(day)
            if day <= self.today:
                state: WeekState = "past" if day + dt.timedelta(days=6) < self.today else "current"
            elif self.drafted(iso):
                state = "drafted"
            else:
                break
            slots.append(WeekSlot(monday=day, iso_week=iso, state=state))
            day += dt.timedelta(days=7)
        return slots

    def week_load(self, week: dt.date, sport: str | None = None) -> float:
        """Executed load over the week from the Monday ``week``, never past today: of one sport, or all
        of them. Each day's total added in day order, summed once a sport for every week."""
        weeks = self._week_loads.get(sport)
        if weeks is None:
            by_day = self.day_load if sport is None else self.sport_day_load.get(sport, {})
            weeks = self._week_loads[sport] = {}
            for day in sorted(by_day):
                if day <= self.today:
                    weeks[monday_of(day)] = weeks.get(monday_of(day), 0.0) + by_day[day]
        return weeks.get(week, 0.0)

    def expected_load(self, start: dt.date, end: dt.date, sport: str | None = None) -> float:
        """The load the drafted sessions and the declared commitments expect over [start, end]: of
        one sport, or all of them."""
        sessions = sum(p.tss for p in self.planned if start <= p.date <= end and (sport is None or p.sport == sport))
        commitments = sum(
            o.estimated_load or 0.0 for o in self.occurrences
            if start <= o.day <= end and (sport is None or o.sport == sport)
        )
        return sessions + commitments

    def expected_minutes(self, start: dt.date, end: dt.date, sport: str | None = None) -> float:
        """The minutes the drafted sessions and the declared commitments expect over [start, end]:
        of one sport, or all of them."""
        sessions = sum(
            p.minutes or 0.0 for p in self.planned
            if start <= p.date <= end and (sport is None or p.sport == sport)
        )
        commitments = sum(
            o.duration_minutes for o in self.occurrences
            if start <= o.day <= end and (sport is None or o.sport == sport)
        )
        return sessions + commitments

    def longest_drafted(self, start: dt.date, end: dt.date, sport: str) -> PlannedDay | None:
        """The longest drafted session of a sport over [start, end]; None when none is drafted."""
        drafted = [p for p in self.planned if start <= p.date <= end and p.sport == sport]
        return max(drafted, key=lambda p: p.minutes or 0.0) if drafted else None


def curve_days(as_of: dt.date) -> int:
    """The days of curve the cards read, through ``as_of``: the trajectory's longest range and its
    look-back, or from 1 January of the first year the year-over-year cards draw, whichever is longer."""
    first = dt.date(as_of.year - YEARS_OVER_YEAR + 1, 1, 1)
    return max(CURVE_DAYS, (as_of - first).days + 1)


def _last_drafted_sunday(week_files: dict[str, WeekFile], today: dt.date) -> dt.date | None:
    """Every card's horizon: the Sunday of the last week drafted from this one on, up to the first
    undrafted week ahead of today, as ``week_frame`` draws it."""
    this_monday = monday_of(today)
    last = this_monday + dt.timedelta(days=6) if iso_week_of(this_monday) in week_files else None
    day = this_monday + dt.timedelta(days=7)
    while iso_week_of(day) in week_files:
        last = day + dt.timedelta(days=6)
        day += dt.timedelta(days=7)
    return last


def build_stats_context(
    session: Session, acts: list[ActivityResult], *, as_of: dt.date, plan: StatsPlan | None,
) -> StatsContext:
    week_files = {w.iso_week: w for w in load_all_weeks(session)}

    zone = athlete_zone()
    day_load: dict[dt.date, float] = {}
    sport_day_load: dict[str, dict[dt.date, float]] = {}
    activity_days: dict[uuid.UUID, dt.date] = {}
    for a in acts:
        day = activity_days[a.id] = athlete_day(a.started_at, zone)
        day_load[day] = day_load.get(day, 0.0) + (a.load_score or 0.0)
        by_day = sport_day_load.setdefault(a.sport_type.value, {})
        by_day[day] = by_day.get(day, 0.0) + (a.load_score or 0.0)

    last_drafted = _last_drafted_sunday(week_files, as_of)
    # What the estimates cover: the current week, whole, and every drafted week ahead. A past
    # week's outline is not drawn, so its sessions are not estimated.
    window_start = monday_of(as_of)
    horizon = last_drafted or window_start + dt.timedelta(days=6)

    planned: list[PlannedDay] = []
    occurrences: list[CommitmentOccurrence] = []
    forecast: ForecastResult | None = None
    if week_files:
        # The forecast's one anchor snapshot, as every forecast reader takes it (session
        # stimulus W3c): the instrument the transform would score each bout with, and its
        # resting HR, ride in the profile beside the targeting anchors. A session today is
        # costed on today's own set when an activity started today (`zones_view.day_inputs`).
        try:
            inputs = day_inputs(session, as_of=as_of)
        except SQLAlchemyError:
            raise  # a database failure must surface, not render as "no thresholds"
        except Exception as exc:  # noqa: BLE001 — a threshold failure is never a 500 on the snapshot (m003 ARCH-005)
            # The planned load is then estimated from the estimator's fallbacks.
            log_swallowed(logger, "stats context: thresholds unavailable; planned load estimated without them", exc)
            inputs = DayInputs(as_of, ({}, {}), ({}, {}))
        thresholds, zone_sets = inputs.later
        for iso, week in sorted(week_files.items()):
            first = week_monday(iso)
            if first + dt.timedelta(days=6) < window_start or first > horizon:
                continue
            for ps in week.sessions:
                dump = ps.prescription.model_dump()
                info = dump.get("general_info") or {}
                day = first + dt.timedelta(days=day_of_week(ps.day))
                planned.append(PlannedDay(
                    id=ps.id,
                    date=day,
                    sport=ps.sport,
                    minutes=info.get("estimated_duration_minutes") or dump.get("duration_minutes"),
                    tss=round(estimate_session_tss(ps, *inputs.on(day)).tss, 1),
                    test=info.get("workout_type") == "test",
                    protocol=info.get("test_protocol_id"),
                ))
        # Commitments are expected load beside a plan. With no stored week there is no plan for
        # them to sit beside, so the read is skipped.
        occurrences = occurrences_for(session, start=window_start, end=horizon)

        if last_drafted is not None:
            seed_ctl, seed_atl = seed_state(acts, as_of)
            dated = [(session_date(w.iso_week, s.day), s) for w in week_files.values() for s in w.sessions]
            # Today's sessions with no activity yet, and the week's load so far, read as the
            # training_forecast tool reads them: a session due today is projected, a done one
            # counted once (BH-27), and this week's row names the load done so far (BH-26).
            due_today, executed_this_week = anchor_day_inputs(
                session, as_of, [s for day, s in dated if day == as_of], acts,
            )
            # Projected to the last planned week's Sunday, the axis the trajectory draws.
            forecast = assemble_forecast(
                anchor_date=as_of, seed_ctl=seed_ctl, seed_atl=seed_atl,
                profile=thresholds, zone_sets=zone_sets, sessions=dated,
                occurrences=occurrences, horizon=last_drafted,
                due_today=due_today, executed_this_week=executed_this_week, day_inputs=inputs,
            )

    return StatsContext(
        today=as_of, week_files=week_files, plan=plan,
        curve=compute_load_curve(acts, as_of, lookback_days=curve_days(as_of)), day_load=day_load,
        activity_days=activity_days,
        sport_day_load=sport_day_load, planned=planned, occurrences=occurrences, forecast=forecast,
    )
