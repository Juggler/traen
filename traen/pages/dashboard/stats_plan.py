"""The plan facts Stats reads: each shown session's canonical status, and nothing more.

Plan completion is the only reader, so only the weeks it draws are judged (the stored plan is loaded
whole, once a request: the Stats context reads the same load through the request memo). Matching
and status stay canonical through the week report's summary mode: its status ladder
(``traen.analytics.execution``'s module docstring, live adherence and the strength set log included)
on the anchors the Calendar judges that week on, so a session never reads one way on Stats and
another there. Stats shows no execution score, so none is computed and no revision is read. This
internal projection must never stand in for a SessionView.
"""
from __future__ import annotations

import datetime as dt

import structlog
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from traen.analytics.activity_history import all_activities, hydrate_activity_columns
from traen.analytics.execution import build_week_execution_report
from traen.analytics.week import get_week_execution_summary, status_on
from traen.db.errors import log_swallowed
from traen.db.models import ActivityResult
from traen.memo import bulk_memo_reads
from traen.pages.dashboard.plan_view import (
    executed_week_sessions,
    in_plan_window,
    pick_current_week,
    prime_target_context,
    target_context,
)
from traen.plan.dates import monday_of, week_monday
from traen.plan.loader import load_all_weeks
from traen.plan.match_source import day_of_week
from traen.plan.schema import WeekFile
from traen.schemas.plan_vocabulary import is_key_session

logger = structlog.get_logger(__name__)

#: The weeks plan completion draws, through the current one.
COMPLETION_WEEKS = 12


class StatsSession(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    date: dt.date
    key: bool
    status: str


class StatsWeek(BaseModel):
    model_config = ConfigDict(extra="forbid")
    iso_week: str
    sessions: list[StatsSession] = Field(default_factory=list)


class StatsPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    weeks: list[StatsWeek] = Field(default_factory=list)


def _prime_matched_status_data(session: Session, weeks: list[WeekFile]) -> None:
    """Batch the interval evidence canonical status needs, only for actual matches.

    Execution reuses these request-memoized matching summaries and ORM rows. This
    avoids a deferred-column query per archived week without loading the blobs of
    unrelated history or unplanned activities.
    """
    if not bulk_memo_reads():
        return
    matched: set[str] = set()
    for week in weeks:
        try:
            summary = get_week_execution_summary(session, week.iso_week)
        except SQLAlchemyError:
            raise
        except Exception:  # noqa: BLE001 — the report loop retains the bad-week fallback
            continue
        if summary.planned:
            matched.update(row.matched_activity_id for row in summary.planned.sessions if row.matched_activity_id)
    if matched:
        hydrate_activity_columns(session, [a for a in all_activities(session) if str(a.id) in matched],
                                 ActivityResult.interval_analysis)


def build_stats_plan(session: Session, *, as_of: dt.date) -> StatsPlan | None:
    """The canonical status of every session in the weeks Stats draws; None with no stored week."""
    weeks = sorted(load_all_weeks(session), key=lambda w: w.iso_week)
    if not weeks:
        return None
    # The plan's current week among all it holds: an ended plan's last week keeps its own-day
    # anchors, as the Calendar judges it, even when no shown week would name it.
    current = pick_current_week([w.iso_week for w in weeks], as_of)
    last = monday_of(as_of)
    first = last - dt.timedelta(weeks=COMPLETION_WEEKS - 1)
    shown = [w for w in weeks if first <= week_monday(w.iso_week) <= last]
    if not shown:
        return StatsPlan()

    _prime_matched_status_data(session, shown)
    own_day = {
        w.iso_week: in_plan_window(week_monday(w.iso_week), w.iso_week, today=as_of, current_week=current)
        for w in shown
    }
    # Today's targets and every own-day week's matched days, read in one batch.
    prime_target_context(session, as_of=as_of, own_day_weeks=[iso for iso, own in own_day.items() if own])
    metrics, zone_sets = target_context(session)
    projected: list[StatsWeek] = []
    for week in shown:
        start = week_monday(week.iso_week)
        executed: set[str] = set()
        try:
            report = build_week_execution_report(
                session, week.iso_week, as_of=as_of, metrics=metrics, zone_sets=zone_sets,
                analyst_reads=False, own_day_anchors=own_day[week.iso_week], summary_only=True,
            )
        except SQLAlchemyError:
            raise
        except Exception as exc:  # noqa: BLE001 — a bad week stays fail-soft, as in the full plan builder
            log_swallowed(logger, "stats week report failed; its sessions show their status alone", exc,
                          iso_week=week.iso_week)
            report = None
            executed = executed_week_sessions(session, week.iso_week)
        by_id = {r.session_id: r for r in report.sessions} if report else {}
        sessions: list[StatsSession] = []
        for ps in week.sessions:
            result = by_id.get(ps.id)
            day = start + dt.timedelta(days=day_of_week(ps.day))
            info = ps.prescription.model_dump(include={"general_info"}).get("general_info") or {}
            sessions.append(StatsSession(
                id=ps.id, date=day, key=is_key_session(ps.sport, info),
                status=result.status.value if result is not None else status_on(day, ps.id in executed, as_of),
            ))
        projected.append(StatsWeek(iso_week=week.iso_week, sessions=sessions))
    return StatsPlan(weeks=projected)
