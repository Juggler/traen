"""Assemble the dashboard reads. `build_today_payload` is what the app opens on (the plan
window and readiness); `build_dashboard_snapshot` is the Stats and Profile read. The
snapshot fetches activities once and passes them to each builder, and reads each shown
session's canonical status through a lightweight plan projection; Stats never builds the
full session-detail presentation."""
from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from traen.analytics.wellness_view import fetch_wellness_observations
from traen.memo import bounded_reads, bulk_memo_reads
from traen.pages.dashboard._data import load_activities
from traen.pages.dashboard.ai_estimates import build_ai_views, first_monday
from traen.pages.dashboard.bests import build_bests
from traen.pages.dashboard.comparison import build_ctl_year_over_year, build_year_over_year
from traen.pages.dashboard.consistency import build_consistency_view
from traen.pages.dashboard.intensity import build_intensity_view
from traen.pages.dashboard.load import build_load_views
from traen.pages.dashboard.performance import AEROBIC_DAYS, build_performance_views
from traen.pages.dashboard.plan_view import build_plan_payload, build_session_detail
from traen.pages.dashboard.profile import build_profile_payload
from traen.pages.dashboard.progress import build_progress_views, threshold_replays
from traen.pages.dashboard.readiness import build_readiness
from traen.pages.dashboard.stats_context import build_stats_context
from traen.pages.dashboard.stats_plan import build_stats_plan
from traen.pages.dashboard.strength import build_strength_view
from traen.pages.dashboard.volume import build_volume_views
from traen.pages.dashboard.wellness import build_wellness_views
from traen.pages.dashboard.years import build_years_views
from traen.plan.items_read import has_plan_items, illness_spans, items_readable, set_weeks
from traen.plan.loader import next_session_week, stored_week_labels
from traen.schemas.dashboard import CalendarPayload, DashboardSnapshot, SessionView, TodayPayload


def build_dashboard_snapshot(
    session: Session,
    *,
    as_of: dt.date,
    generated_at: dt.datetime,
) -> DashboardSnapshot:
    if bulk_memo_reads():
        # The deepest wellness window first: under a request memo the wellness fetch loads one
        # window and every later one is a slice of it, where a deeper read later would load again.
        fetch_wellness_observations(session, as_of - dt.timedelta(days=AEROBIC_DAYS), as_of)
    acts = load_activities(session, as_of)
    ctx = build_stats_context(session, acts, as_of=as_of, plan=build_stats_plan(session, as_of=as_of))
    load = build_load_views(ctx)
    volume = build_volume_views(session, acts, ctx)
    replays = threshold_replays(session, as_of, first_monday(as_of))
    progress = build_progress_views(session, ctx, replays)
    estimated = build_ai_views(session, ctx, replays)
    performance = build_performance_views(session, acts, ctx)
    # The recorded illnesses, read once for the body cards and Consistency; None where this role
    # cannot read the plan store (`items_readable`), so neither shows illness and nothing fails.
    illnesses = illness_spans(session, today=as_of) if items_readable(session) else None
    body = build_wellness_views(session, as_of=as_of, illnesses=illnesses)
    years = build_years_views(acts, ctx)
    return DashboardSnapshot(
        generated_at=generated_at,
        views={
            # Training
            "load.weekly": volume["load.weekly"],
            "load.trajectory": load["load.trajectory"],
            "plan.completion": load["plan.completion"],
            "int.weekly": build_intensity_view(acts, ctx),
            "vol.longest": volume["vol.longest"],
            "cons.heatmap": build_consistency_view(session, acts, ctx, illnesses=illnesses),
            # Progress
            "perf.threshold_history": progress["perf.threshold_history"],
            "perf.best_efforts": progress["perf.best_efforts"],
            "perf.ai_curve": estimated["perf.ai_curve"],
            "perf.ai_zones": estimated["perf.ai_zones"],
            "perf.efficiency": performance["perf.efficiency"],
            "perf.aerobic": performance["perf.aerobic"],
            "tbl.bests": build_bests(session, acts, as_of=as_of),
            "tbl.strength": build_strength_view(session, as_of=as_of),
            # Body
            "well.hrv": body.views["well.hrv"],
            "well.rhr": body.views["well.rhr"],
            "well.sleep": body.views["well.sleep"],
            "well.weight": body.views["well.weight"],
            **({"well.illness": body.views["well.illness"]} if "well.illness" in body.views else {}),
            # Years
            "vol.year_over_year": build_year_over_year(acts, ctx),
            "load.ctl_year_over_year": build_ctl_year_over_year(ctx),
            "vol.year_by_year": years["vol.year_by_year"],
            "vol.months_by_year": years["vol.months_by_year"],
        },
        profile=build_profile_payload(session, as_of=as_of, figures=body.figures),
    )


def build_today_payload(session: Session, *, as_of: dt.date, generated_at: dt.datetime) -> TodayPayload:
    """Only the displayed week and the sessions coming up, plus complete readiness inputs.

    The displayed week is the athlete's present ISO week, with or without a stored row: Today
    never moves on to a later week (``build_plan_payload`` under ``summary_only``). The weeks read
    besides it are the next ISO week and the next session's, so what comes up after today holds the
    next week's sessions on the present week's last days, and the next session however far it is."""
    from traen.plan.dates import iso_week_of

    with bounded_reads():
        current = iso_week_of(as_of)
        upcoming = next_session_week(session, as_of)
        following = iso_week_of(as_of + dt.timedelta(days=7))
        weeks = sorted({iso for iso in (current, following, upcoming) if iso})
        plan = build_plan_payload(session, as_of=as_of, requested_weeks=weeks, summary_only=True)
        return TodayPayload(generated_at=generated_at, plan=plan, readiness=build_readiness(session, as_of=as_of),
                            has_plan=has_plan_items(session))


def build_calendar_payload(
    session: Session, *, as_of: dt.date, iso_weeks: list[str] | None = None,
) -> CalendarPayload:
    """Full calendar weeks requested by the viewer, plus the light navigation index: the stored
    rows' weeks and the weeks a ``set`` week item names, so a week that holds only an item is
    reachable and carried with its role."""
    from traen.plan.dates import iso_week_of

    with bounded_reads():
        labels = stored_week_labels(session)
        current = iso_week_of(as_of)
        wanted = iso_weeks if iso_weeks is not None else [current]
        week_items = set_weeks(session)
        plan = build_plan_payload(session, as_of=as_of, requested_weeks=wanted, week_items=week_items)
        return CalendarPayload(today=as_of, current_week=current, available_weeks=labels,
                               role_weeks=sorted(week_items), weeks=plan.weeks if plan else [])


def build_session_payload(session: Session, *, as_of: dt.date, session_id: str) -> SessionView | None:
    """One session's page by its ``s_`` id, without loading the whole plan."""
    from traen.plan.match_source import plan_sessions_for_links

    with bounded_reads():
        row = plan_sessions_for_links(session, [session_id]).get(session_id)
        if row is None:
            return None
        return build_session_detail(session, as_of=as_of, iso_week=row.iso_week, session_id=row.id)
