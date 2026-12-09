"""The seven pages, built: what each dashboard read assembles from the athlete's data.

The web routes (``traen/app/rest.py``) and any rebuild outside a request (WP22) call the same
``build_page``, so a stored page and a fresh one are one function's output. Each runs inside the
athlete's scope and one session; ``traen.pages.cache`` decides whether it runs at all.
"""

from __future__ import annotations

import datetime as dt

import structlog
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from traen.db.errors import log_swallowed
from traen.pages.cache import PageName, PageRequest

logger = structlog.get_logger(__name__)


def build_page(
    session: Session, request: PageRequest, *, as_of: dt.date, generated_at: dt.datetime,
) -> BaseModel | None:
    """The page ``request`` names on the athlete's ``as_of``; None when it names nothing (a 404)."""
    from traen.pages.dashboard import (
        build_calendar_payload,
        build_dashboard_snapshot,
        build_session_payload,
        build_today_payload,
    )
    from traen.shoes import views as shoes

    match request.page:
        case PageName.TODAY:
            # Identity, current-week summaries and readiness: the app opens on it.
            today = build_today_payload(session, as_of=as_of, generated_at=generated_at)
            if today.plan is not None:
                # A run still to come shows its shoe (WP45).
                runs = [s for week in today.plan.weeks for s in week.sessions]
                runs += [today.plan.next_session] if today.plan.next_session is not None else []
                picked = shoes.planned_shoes(session, runs)
                for run in runs:
                    run.shoe = picked.get(run.id)
            return today
        case PageName.STATS:
            # Stats and Profile (the views, the profile). The whole snapshot hangs
            # off the one as_of resolved in the athlete's scope — which week is current, which
            # sessions are missed, where "today" sits on every curve (#206's shape 2, #282).
            snapshot = build_dashboard_snapshot(session, as_of=as_of, generated_at=generated_at)
            snapshot.shoes = shoes.shoes_card(session)  # Profile's Shoes card (WP45)
            return snapshot
        case PageName.WEEK:
            # Full Calendar weeks on demand; none asked selects the athlete's current week.
            weeks = None if request.weeks is None else list(request.weeks)
            return build_calendar_payload(session, as_of=as_of, iso_weeks=weeks)
        case PageName.SESSION:
            # One complete session, including its prescription and execution detail.
            detail = build_session_payload(session, as_of=as_of, session_id=request.session_id or "")
            if detail is not None:
                detail.shoe = shoes.planned_shoes(session, [detail]).get(detail.id)  # WP45
                detail.today = as_of  # the day its status was judged on, for the screen
            return detail
        case PageName.ACTIVITY:
            return build_activity_page(session, as_of=as_of, key=request.activity_key or "")
        case PageName.PLAN:
            # The plan above the sessions, from the item store (P3-SPEC, PR B).
            from traen.pages.dashboard.plan_page import build_plan_page

            return build_plan_page(session, as_of=as_of, generated_at=generated_at)
        case PageName.GRID:
            # The Calendar's wide-screen grid: four weeks around the focus week, none asked the
            # athlete's current week, with Stats' figures for each.
            from traen.pages.dashboard.grid import build_calendar_grid

            focus = request.weeks[0] if request.weeks else None
            return build_calendar_grid(session, as_of=as_of, focus_week=focus)
    raise ValueError(f"unknown page {request.page!r}")  # pragma: no cover - PageName is closed


def build_activity_page(session: Session, *, as_of: dt.date, key: str) -> BaseModel | None:
    """One activity's full detail (headline, zones, laps, streams, planned-vs-executed) by the
    provider activity id."""
    from sqlalchemy import select
    from sqlalchemy.orm import undefer

    from traen.analytics.efficiency import internal_load as _internal_load
    from traen.db.models import ActivityResult, ActivityStream, PeakEffort, RawActivity
    from traen.enums import SportType
    from traen.interactions.session_report import report_view, reports_by_raw_id
    from traen.memo import bounded_reads
    from traen.pages.dashboard.activity_detail import build_activity_detail_payload
    from traen.shoes.views import recorded_shoe

    with bounded_reads():
        activity = session.execute(
            select(ActivityResult)
            .join(RawActivity, ActivityResult.raw_activity_id == RawActivity.id)
            .where(RawActivity.provider_activity_id == key)
        ).scalars().first()
        if activity is None:
            return None
        stream_row = session.execute(
            select(ActivityStream).where(ActivityStream.activity_result_id == activity.id)
            .options(undefer(ActivityStream.payload))
        ).scalars().first()
        peaks = list(
            session.execute(
                select(PeakEffort).where(PeakEffort.activity_result_id == activity.id)
            ).scalars()
        )
        # The post-session record, joined on raw_activity_id — the handle that
        # survives a retransform — plus the internal load derived from it.
        stored = reports_by_raw_id(session, [activity.raw_activity_id]).get(activity.raw_activity_id)
        raw_row = session.get(RawActivity, activity.raw_activity_id)
        payload = build_activity_detail_payload(
            activity, key=key, stream_row=stream_row, peaks=peaks,
            report=_execution_report_for(session, activity, as_of=as_of),
            session_report=report_view(key, stored, activity.duration_minutes) if stored else None,
            internal_load=_internal_load(activity, stored),
            # Gap 13: the activity TYPE lives on the raw row, and it is what
            # decides whether an outdoor environment existed at all.
            raw_row=raw_row,
        )
    if activity.sport_type == SportType.RUN:
        # The run's shoe and where it came from (WP45); a run of the full history is read, outside the
        # bounded reads above.
        payload.shoe = recorded_shoe(session, key)
    return payload


def _execution_report_for(session: Session, activity, *, as_of: dt.date):
    """The selected activity's canonical matched report, or honest absence without a plan."""
    from traen.analytics.execution import build_activity_execution_report

    try:
        # The shared assembler matches the full athlete-local containing week first,
        # then enriches this activity alone. Its own-day anchors apply at any age.
        return build_activity_execution_report(session, activity, as_of=as_of)
    except SQLAlchemyError:
        # As on every page: a database failure surfaces. Swallowed, it would leave the page's
        # transaction aborted, and the reads after it (a run's shoe) would fail in its place.
        raise
    except Exception as exc:  # noqa: BLE001 — no plan / bad week: absence is honest on the detail page
        log_swallowed(logger, "activity page execution report failed; shown without it", exc)
        return None
