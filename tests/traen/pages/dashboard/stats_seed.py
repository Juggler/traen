"""Seeds for the Stats card tests: one synthetic athlete on a pinned Copenhagen calendar.

The cards speak for "this week", "the last 4 whole weeks" and "today", so every test here
reads on Tuesday 2026-09-29 (2026-W40) at midday in Copenhagen unless it travels elsewhere.
A ``ZoneInfo`` destination moves the process zone too (the fix plan's clock rule), so the
athlete's calendar is Copenhagen's on every host. Not a test module: it defines no ``test_*``.
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from tests.traen import activity_fixtures
from traen.db.models import (
    METRIC_ATTRIBUTES,
    ActivityResult,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.session import open_session
from traen.enums import SportType
from traen.memo import analytics_memo
from traen.pages.dashboard import build_dashboard_snapshot
from traen.schemas.dashboard import CardOption, DashboardSnapshot

CPH = ZoneInfo("Europe/Copenhagen")
#: Tuesday of 2026-W40, midday in Copenhagen.
CLOCK = dt.datetime(2026, 9, 29, 12, 0, tzinfo=CPH)
TODAY = dt.date(2026, 9, 29)
MONDAY = dt.date(2026, 9, 28)

#: What the bout detector stores on one continuous aerobic effort (``efficiency.steady_aerobic_session``):
#: a continuous structure, the basis it observed, and a whole-session ratio inside that basis's aerobic
#: window (HR: 0.75 to 0.90 of LTHR). Only such a session enters the Efficiency card (E-S36).
STEADY = {"session_intent": {"structure": "continuous", "work_intensity_basis": "avg_hr/lthr"},
          "intensity_ratio": 0.82}
#: How the Efficiency card's mean sentence ends: what it counted.
STEADY_ONLY = " with a steady aerobic session."
#: An interval session: its efficiency is not compared with a steady one's.
INTERVALS = {"session_intent": {"structure": "intervals", "work_intensity_basis": "avg_hr/lthr"},
             "intensity_ratio": 0.82}


def add_activity(
    s, day: dt.date, *, sport: SportType = SportType.RUN, minutes: float = 50, load: float | None = 60.0,
    km: float | None = 9.0, hour: int = 9, key: str | None = None, **fields,
) -> ActivityResult:
    """One activity started at ``hour`` on the athlete's ``day``, stored as naive UTC."""
    started = dt.datetime.combine(day, dt.time(hour, 0), tzinfo=CPH).astimezone(dt.UTC).replace(tzinfo=None)
    return activity_fixtures.add_activity(s, started, sport=sport, minutes=minutes, key=key, provider="t",
                                          generated_by="t", processed=False, distance_km=km, load_score=load, **fields)


def add_wellness(s, day: dt.date, metric: WellnessMetric, value: float) -> None:
    unit, source_kind, tier = METRIC_ATTRIBUTES[metric]
    s.add(WellnessObservation(
        date=day, metric=metric, value=value, unit=unit, status=WellnessStatus.OBSERVED,
        source_kind=source_kind, evidence_tier=tier, quality={}, source_endpoint="test",
    ))


def run_session(sid: str, day: str, title: str, minutes: float, workout_type: str = "easy") -> str:
    """One drafted run, as a list item of a week's YAML."""
    return f"""
  - id: {sid}
    day: {day}
    sport: run
    title: {title}
    purpose: aerobic
    prescription:
      description: {title}.
      general_info:
        title: {title}
        purpose: aerobic
        workout_type: {workout_type}
        estimated_duration_minutes: {minutes}
        difficulty: 4
      session_structure:
        - type: segment
          name: Steady
          intent: work
          activity: run
          prescription:
            mode: time
            time_minutes: {minutes}
"""


def ride_session(sid: str, day: str, title: str, minutes: float, workout_type: str = "endurance",
                 protocol: str | None = None) -> str:
    """One drafted ride, as a list item of a week's YAML."""
    protocol_line = f"        test_protocol_id: {protocol}\n" if protocol else ""
    return f"""
  - id: {sid}
    day: {day}
    sport: bike
    title: {title}
    purpose: ride
    prescription:
      description: {title}.
      general_info:
        title: {title}
        purpose: ride
        workout_type: {workout_type}
{protocol_line}        estimated_duration_minutes: {minutes}
        difficulty: 4
      session_structure:
        - type: segment
          name: Steady
          intent: work
          activity: ride
          prescription:
            mode: time
            time_minutes: {minutes}
"""


def week(iso: str, *sessions: str) -> str:
    return f'iso_week: "{iso}"\nsessions:' + "".join(sessions)


COMMUTE = {
    "label": "Bike commute", "sport": "bike", "active_from": dt.date(2024, 1, 1),
    "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 2},
    "expected": {"duration_minutes": 31.0, "distance_km": 13.3, "estimated_load": 19.0},
    "load_basis": "device", "consumes_availability": False,
    "match_rule": {"duration_minutes_min": 20, "duration_minutes_max": 45,
                   "distance_km_min": 10.0, "distance_km_max": 17.0},
}


def snapshot(*, as_of: dt.date = TODAY) -> DashboardSnapshot:
    """The snapshot as the route builds it: inside one request memo."""
    with open_session() as s, analytics_memo():
        return build_dashboard_snapshot(
            s, as_of=as_of, generated_at=dt.datetime.combine(as_of, dt.time(12, 0), tzinfo=dt.UTC),
        )


def option(snap: DashboardSnapshot, view: str, key: str | None = None) -> CardOption:
    """A view's option by key; with no key, its only one."""
    options = snap.views[view].options
    if key is None:
        (only,) = options
        return only
    return next(o for o in options if o.key == key)


def keys(snap: DashboardSnapshot, view: str) -> list[str]:
    return [o.key for o in snap.views[view].options]
