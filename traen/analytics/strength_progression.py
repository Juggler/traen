"""Stable-identity strength history for the session UI."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable, Sequence

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.models import ActivityResult
from traen.enums import SportType
from traen.schemas.dashboard import StrengthProgressionView, StrengthProgressPoint
from traen.schemas.strength import StrengthSetActual
from traen.timezone import athlete_day, athlete_zone, utc_bounds_for_local_days


def exercise_identity(
    program_exercise_id: str | None,
    prescription_id: str | None,
) -> str | None:
    """Namespaced stable identity; free-text titles are intentionally excluded."""
    if program_exercise_id:
        return f"program:{program_exercise_id}"
    if prescription_id:
        return f"prescription:{prescription_id}"
    return None


def counted_sets(sets: Iterable[StrengthSetActual]) -> tuple[list[StrengthSetActual], str] | None:
    """The sets one exercise's volume load and top set are read from, with their unit: done,
    counted in reps, with reps and an external load in kg or lb, all in one unit. None when no
    set qualifies or the qualifying sets mix kg and lb.

    THE one rule for the session view (``strength_execution``) and the progression chart
    (:func:`build_strength_progressions`), so one session's volume reads the same in both."""
    eligible = [
        value for value in sets
        if value.status == "done" and value.mode == "reps"
        and value.actual_reps is not None and value.actual_load is not None
        and value.load_unit in {"kg", "lb"} and value.load_semantics == "external"
    ]
    units = {value.load_unit for value in eligible}
    if len(units) != 1:
        return None
    return eligible, units.pop()


def volume_load(sets: Iterable[StrengthSetActual]) -> float:
    """Reps x load summed over :func:`counted_sets`' sets, an each-side set's reps counted for
    both sides, to 0.1."""
    volume = sum(
        (value.actual_reps or 0) * (2 if value.side == "each_side" else 1) * (value.actual_load or 0)
        for value in sets
    )
    return round(volume, 1)


def top_set(sets: Sequence[StrengthSetActual]) -> StrengthSetActual:
    """The heaviest of :func:`counted_sets`' sets, more reps breaking a tie (the first such set on
    a full tie)."""
    return max(sets, key=lambda value: (value.actual_load or 0, value.actual_reps or 0))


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
    ).scalars()
    history: dict[str, list[StrengthProgressPoint]] = defaultdict(list)
    units: dict[str, set[str]] = defaultdict(set)
    for activity in rows:
        grouped: dict[str, list[StrengthSetActual]] = defaultdict(list)
        for raw in activity.strength_sets or []:
            try:
                actual = StrengthSetActual.model_validate(raw)
            except ValidationError:
                continue
            identity = exercise_identity(actual.program_exercise_id, actual.prescription_id)
            if identity and actual.status == "done" and actual.mode == "reps":
                grouped[identity].append(actual)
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
