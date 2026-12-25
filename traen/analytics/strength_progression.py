"""Stable-identity strength history for the session UI."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.strength_execution import counted_sets, exercise_identity, logged_sets, top_set, volume_load
from traen.db.models import ActivityResult
from traen.enums import SportType
from traen.plan.loader import sessions_by_id
from traen.schemas.dashboard import StrengthProgressionView, StrengthProgressPoint
from traen.schemas.strength import StrengthSetActual
from traen.timezone import athlete_day, athlete_zone, utc_bounds_for_local_days


def build_strength_progressions(
    db: Session,
    *,
    as_of: dt.date,
    lookback_days: int = 365,
) -> dict[str, StrengthProgressionView]:
    """Return trends only where at least two comparable exact top sets exist, each point dated
    on the athlete's calendar."""
    zone = athlete_zone()
    start, _ = utc_bounds_for_local_days(as_of - dt.timedelta(days=lookback_days), as_of, zone)
    rows = db.execute(
        select(ActivityResult)
        .where(
            ActivityResult.sport_type == SportType.STRENGTH,
            ActivityResult.started_at >= start,
            ActivityResult.strength_sets.is_not(None),
        )
        .order_by(ActivityResult.started_at)
    ).scalars().all()
    planned = sessions_by_id(db, (activity.planned_session_id for activity in rows))
    history: dict[str, list[StrengthProgressPoint]] = defaultdict(list)
    units: dict[str, set[str]] = defaultdict(set)
    for activity in rows:
        grouped: dict[str, list[StrengthSetActual]] = defaultdict(list)
        _, session = planned.get(activity.planned_session_id or "", (None, None))
        for done, *_ in logged_sets(session, activity.strength_sets):
            identity = exercise_identity(done.program_exercise_id, done.prescription_id)
            if identity:
                grouped[identity].append(done)
        for identity, sets in grouped.items():
            counted = counted_sets(sets)
            if counted is None:
                continue
            candidates, unit = counted
            top = top_set(candidates)
            history[identity].append(StrengthProgressPoint(
                date=athlete_day(activity.started_at, zone),
                top_load=top.actual_load or 0,
                top_reps=top.actual_reps or 0,
                volume_load=volume_load(candidates),
            ))
            units[identity].add(unit)

    out: dict[str, StrengthProgressionView] = {}
    for identity, points in history.items():
        if len(points) < 2 or len(units[identity]) != 1:
            continue
        unit = next(iter(units[identity]))
        delta = points[-1].top_load - points[0].top_load
        change = f"{delta:+g} {unit}" if delta else "unchanged"
        out[identity] = StrengthProgressionView(
            load_unit=unit,
            takeaway=(
                f"Top set {points[-1].top_load:g} {unit} × {points[-1].top_reps}; "
                f"load {change} across {len(points)} logged sessions."
            ),
            points=points,
        )
    return out
