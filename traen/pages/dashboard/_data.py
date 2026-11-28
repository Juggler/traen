"""Shared data access for dashboard builders — fetched once per snapshot."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.analytics.activity_columns import defer_heavy_activity_columns
from traen.db.models import ActivityResult, WellnessMetric, WellnessObservation, WellnessStatus
from traen.timezone import utc_bounds_for_local_days


def load_activities(session: Session, as_of: dt.date) -> list[ActivityResult]:
    """All activities started on or before the athlete's day `as_of`, chronological.

    The bound is the instant that ends `as_of` on the ATHLETE'S calendar. The end of
    `as_of` stamped UTC (what this was) is 20:00 that evening in New York, so an evening
    session was missing from the dashboard of its own day (BH-61).

    Heavy per-activity JSON blobs are deferred — see
    ``traen.analytics.activity_columns``. Under a request memo this is a slice
    of the one whole-history read (``traen.analytics.activity_history``).
    """
    from traen.analytics.activity_history import activities_between
    from traen.memo import memo_active

    _, to_dt = utc_bounds_for_local_days(as_of, as_of)
    if memo_active():
        from_dt = dt.datetime.min.replace(tzinfo=dt.timezone.utc)
        return activities_between(session, from_dt, to_dt)
    return list(
        session.execute(
            select(ActivityResult).where(ActivityResult.started_at <= to_dt)
            .options(*defer_heavy_activity_columns())
            .order_by(ActivityResult.started_at)
        ).scalars().all()
    )


#: The wellness metrics a Stats card offers ranges on: the body cards' and the endurance score.
RANGED_METRICS = (
    WellnessMetric.OVERNIGHT_HRV, WellnessMetric.RESTING_HR, WellnessMetric.SLEEP_DURATION,
    WellnessMetric.WEIGHT, WellnessMetric.ENDURANCE_SCORE,
)


def earliest_readings(session: Session, as_of: dt.date) -> dict[WellnessMetric, dt.date]:
    """Each ranged metric's first reading on or before ``as_of`` (an observed value, none below zero,
    as ``wellness_reading`` reads a row): the day its history truly reaches back to.

    A body card reads its nights from its deepest range's start only, so the first night it holds says
    nothing about what lies before it. A range is offered when this day reaches its start
    (``_range.offered``), so a gap in the nights around that start, or older readings out of the read,
    never decide it. One read for the snapshot's cards (memoised per request).
    """
    from traen.memo import memoized, tenant_key

    def read() -> dict[WellnessMetric, dt.date]:
        rows = session.execute(
            select(WellnessObservation.metric, func.min(WellnessObservation.date))
            .where(
                WellnessObservation.metric.in_(RANGED_METRICS),
                WellnessObservation.status == WellnessStatus.OBSERVED,
                WellnessObservation.value >= 0,
                WellnessObservation.date <= as_of,
            )
            .group_by(WellnessObservation.metric)
        ).all()
        return {metric: day for metric, day in rows}

    return memoized(("wellness_earliest", tenant_key(), as_of), read)
