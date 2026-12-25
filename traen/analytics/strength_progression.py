"""Stable-identity strength history for the session UI."""

from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from traen.analytics.strength_execution import counted_sets, top_set, volume_load
from traen.analytics.strength_history import exercise_histories, strength_logs
from traen.schemas.dashboard import StrengthProgressionView, StrengthProgressPoint


def build_strength_progressions(
    db: Session,
    *,
    as_of: dt.date,
    lookback_days: int = 365,
) -> dict[str, StrengthProgressionView]:
    """Return trends only where at least two comparable exact top sets exist, each point dated
    on the athlete's calendar."""
    out: dict[str, StrengthProgressionView] = {}
    for history in exercise_histories(strength_logs(db, as_of=as_of, lookback_days=lookback_days)):
        counted = [(day.log.day, found) for day in history.days if (found := counted_sets(day.sets)) is not None]
        if history.exercise_id is None or len(counted) < 2 or len({unit for _, (_, unit) in counted}) != 1:
            continue
        points = [
            StrengthProgressPoint(date=day, top_load=top_set(sets).actual_load or 0,
                                  top_reps=top_set(sets).actual_reps or 0, volume_load=volume_load(sets))
            for day, (sets, _) in counted
        ]
        delta = points[-1].top_load - points[0].top_load
        change = f"{delta:+g} {history.unit}" if delta else "unchanged"
        out[history.exercise_id] = StrengthProgressionView(
            load_unit=history.unit,
            takeaway=(
                f"Top set {points[-1].top_load:g} {history.unit} × {points[-1].top_reps}; "
                f"load {change} across {len(points)} logged sessions."
            ),
            points=points,
        )
    return out
