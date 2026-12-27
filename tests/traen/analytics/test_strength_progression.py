"""Regression coverage for stable-identity strength progression history."""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.activity_fixtures import add_activity
from traen.analytics.strength_history import strength_logs
from traen.analytics.strength_progression import strength_past, strength_progressions
from traen.db.session import session_scope
from traen.enums import SportType


def _set(
    *,
    load: float,
    reps: int = 5,
    unit: str = "kg",
    side: str = "bilateral",
    set_index: int = 1,
) -> dict:
    return {
        "block_index": 0,
        "item_index": 0,
        "set_index": set_index,
        "title": "Back squat",
        "program_exercise_id": "back-squat",
        "prescription_id": "lower-a-squat",
        "mode": "reps",
        "actual_reps": reps,
        "actual_load": load,
        "load_unit": unit,
        "load_semantics": "external",
        "side": side,
        "status": "done",
    }


def _activity(session, *, day: int, sets: list[dict]) -> None:
    add_activity(session, dt.datetime(2026, 7, day, 8, tzinfo=dt.timezone.utc), sport=SportType.STRENGTH,
                 minutes=45, key=f"strength-{day}", provider="manual", generated_by="dashboard",
                 title="Lower strength", strength_sets=sets)


def test_progression_uses_exact_stable_identity_and_per_side_volume(engine):
    with session_scope(engine) as session:
        _activity(
            session,
            day=1,
            sets=[
                _set(load=80, reps=5, side="each_side", set_index=1),
                _set(load=75, reps=6, side="each_side", set_index=2),
            ],
        )
        _activity(
            session,
            day=8,
            sets=[
                _set(load=85, reps=4, side="each_side", set_index=1),
                _set(load=80, reps=5, side="each_side", set_index=2),
            ],
        )

    with session_scope(engine) as session:
        progression = strength_past(session, as_of=dt.date(2026, 7, 13)).progressions["program:back-squat"]

    assert progression.load_unit == "kg"
    assert [point.top_load for point in progression.points] == [80, 85]
    assert [point.top_reps for point in progression.points] == [5, 4]
    assert [point.volume_load for point in progression.points] == [1700, 1480]
    assert "load +5 kg across 2 logged sessions" in progression.takeaway


def test_progression_suppressed_until_two_comparable_sessions(engine):
    with session_scope(engine) as session:
        _activity(session, day=1, sets=[_set(load=80)])

    with session_scope(engine) as session:
        assert strength_past(session, as_of=dt.date(2026, 7, 13)).progressions == {}


def test_a_change_of_unit_keeps_the_trend_and_malformed_rows_are_ignored(engine):
    """Every load is read in the unit last used."""
    with session_scope(engine) as session:
        _activity(
            session,
            day=1,
            sets=[_set(load=80), {**_set(load=70, set_index=2), "actual_reps": None}],
        )
        _activity(session, day=8, sets=[_set(load=185, unit="lb")])

    with session_scope(engine) as session:
        progression = strength_past(session, as_of=dt.date(2026, 7, 13)).progressions["program:back-squat"]
    assert progression.load_unit == "lb"
    assert [point.top_load for point in progression.points] == [176.4, 185]


def _activity_at(session, *, key: str, started_at: dt.datetime, load: float) -> None:
    add_activity(session, started_at, sport=SportType.STRENGTH, minutes=45, key=key, provider="manual",
                 generated_by="dashboard", title="Lower strength", strength_sets=[_set(load=load)])


def _utc(*parts: int) -> dt.datetime:
    return dt.datetime(*parts, tzinfo=dt.timezone.utc)


@pytest.mark.parametrize(("zone", "started", "expected"), [
    # Copenhagen (UTC+2): 22:30Z is 00:30 the next local day, and the window's first local day
    # (1 July) starts at 22:00Z on 30 June.
    ("Europe/Copenhagen", [_utc(2026, 6, 30, 22, 30), _utc(2026, 7, 1, 22, 30), _utc(2026, 7, 8, 12)],
     [dt.date(2026, 7, 1), dt.date(2026, 7, 2), dt.date(2026, 7, 8)]),
    # New York (UTC-4): 00:30Z is 20:30 the local day before, and 02:00Z on 1 July is still
    # 30 June there, before the window.
    ("America/New_York", [_utc(2026, 7, 1, 2), _utc(2026, 7, 2, 0, 30), _utc(2026, 7, 8, 12)],
     [dt.date(2026, 7, 1), dt.date(2026, 7, 8)]),
])
def test_progression_points_fall_on_the_athletes_local_day(engine, zone, started, expected):
    from traen.timezone import use_athlete_zone

    with session_scope(engine) as session:
        for n, when in enumerate(started):
            _activity_at(session, key=f"strength-{n}", started_at=when, load=80 + n)

    with use_athlete_zone(zone), session_scope(engine) as session:
        progression = strength_progressions(
            strength_logs(session, as_of=dt.date(2026, 7, 13), lookback_days=12),
        )["program:back-squat"]

    assert [point.date for point in progression.points] == expected
