"""The rows the plan-item measures read, for the measure tests: a dated activity, wellness
readings and a planned week of easy runs. Made-up numbers only."""

from __future__ import annotations

import datetime as dt
import itertools
import textwrap
from typing import Any

from tests.traen.activity_fixtures import add_activity
from traen.db.models import METRIC_ATTRIBUTES, ActivityResult, WellnessMetric, WellnessObservation, WellnessStatus
from traen.enums import SportType

_SEQ = itertools.count()


def utc_at(day: dt.date, hour: int = 7) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hour, 0, tzinfo=dt.UTC)


def seed_activity(
    s, *, day: dt.date, sport: SportType = SportType.RUN, minutes: int = 60, hour: int = 7,
    distance_km: float | None = None, load: float | None = None, provider: str = "garmin",
    raw_data: dict | None = None, key: str | None = None, **columns: Any,
) -> ActivityResult:
    columns.setdefault("data_tier", "manual" if provider == "manual" else "full")
    return add_activity(s, utc_at(day, hour), sport=sport, minutes=minutes, key=key or f"act-{next(_SEQ)}",
                        provider=provider, raw_data=raw_data or {}, distance_km=distance_km, load_score=load,
                        **columns)


def seed_wellness(s, metric: WellnessMetric, day: dt.date, value: float) -> None:
    unit, kind, tier = METRIC_ATTRIBUTES[metric]
    s.add(WellnessObservation(
        date=day, metric=metric, status=WellnessStatus.OBSERVED, value=value, unit=unit, source_kind=kind,
        evidence_tier=tier, quality={}, source_endpoint="test",
    ))
    s.flush()


def seed_weights(s, readings: dict[dt.date, float]) -> None:
    for day, kg in readings.items():
        seed_wellness(s, WellnessMetric.WEIGHT, day, kg)


#: A planned week for ``run_session`` entries: Monday 2026-06-08.
PLANNED_WEEK = "2026-W24"


def run_session(sid: str, day: str, minutes: float) -> str:
    """One easy run, as a list item of a week's YAML (indent it under ``sessions:``)."""
    return textwrap.dedent(f"""\
      - id: {sid}
        day: {day}
        sport: run
        title: Easy run {sid}
        purpose: aerobic base
        prescription:
          description: Easy aerobic run.
          general_info:
            title: Easy run
            purpose: aerobic base
            workout_type: easy
            estimated_duration_minutes: {minutes}
            difficulty: 3
          session_structure:
            - type: segment
              name: Easy
              intent: work
              activity: run
              prescription:
                mode: time
                time_minutes: {minutes}
    """)
