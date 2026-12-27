"""The strength already done that a session page reads back: its trends, and the logs last time is found in."""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from typing import NamedTuple

from sqlalchemy.orm import Session

from traen.analytics.strength_execution import counted_sets, top_set, volume_load
from traen.analytics.strength_history import StrengthLog, exercise_histories, strength_logs
from traen.schemas.dashboard import StrengthProgressionView, StrengthProgressPoint

_LOOKBACK_DAYS = 365


class StrengthPast(NamedTuple):
    logs: list[StrengthLog]
    progressions: dict[str, StrengthProgressionView]


def strength_past(db: Session, *, as_of: dt.date) -> StrengthPast:
    """The last year's set logs, read once, and the trends in them."""
    logs = strength_logs(db, as_of=as_of, lookback_days=_LOOKBACK_DAYS)
    return StrengthPast(logs, strength_progressions(logs))


def strength_progressions(logs: Sequence[StrengthLog]) -> dict[str, StrengthProgressionView]:
    """Return trends only where at least two comparable exact top sets exist, each point dated
    on the athlete's calendar."""
    out: dict[str, StrengthProgressionView] = {}
    for history in exercise_histories(logs):
        counted = [(day.log.day, found) for day in history.days if (found := counted_sets(day.sets)) is not None]
        if history.exercise_id is None or len(counted) < 2:
            continue
        points = [
            StrengthProgressPoint(date=day, top_load=top_set(sets).actual_load or 0,
                                  top_reps=top_set(sets).actual_reps or 0, volume_load=volume_load(sets))
            for day, (sets, _) in counted
        ]
        delta = points[-1].top_load - points[0].top_load
        change = f"{delta:+g} {history.unit}" if delta else "unchanged"
        out[history.exercise_id] = StrengthProgressionView(
            exercise=history.key,
            load_unit=history.unit,
            takeaway=(
                f"Top set {points[-1].top_load:g} {history.unit} × {points[-1].top_reps}; "
                f"load {change} across {len(points)} logged sessions."
            ),
            points=points,
        )
    return out
