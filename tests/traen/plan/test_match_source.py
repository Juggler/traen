"""Tests for traen.plan.match_source: the match dicts and the activity link's resolver.

A stored week + an activity date → match/comparator session dicts keyed by the
session's own id, resolved day_of_week, week_start, and the snake_case prescription
dump under generated_data (so the comparator's session_structure is present).
"""

from __future__ import annotations

import datetime as dt

import pytest

from traen.db.session import open_session
from traen.plan.dates import iso_week_of, week_monday
from traen.plan.match_source import plan_sessions_for_links, prescribed_sessions_for_date

# A run (Tuesday) + a bike (Saturday) in 2026-W24 (Mon 2026-06-08 .. Sun 06-14).
_WEEK_YAML = """\
iso_week: "2026-W24"
sessions:
  - id: s_aaaaaaaa01
    day: tue
    sport: run
    title: 5x800m Threshold
    purpose: threshold development
    prescription:
      description: 5x800m at threshold pace with jog recoveries.
      general_info:
        title: 5x800m
        purpose: threshold
        workout_type: threshold
        estimated_duration_minutes: 55.0
        estimated_distance_km: 9.0
        difficulty: 7
      session_structure:
        - type: segment
          name: Warm-up
          intent: warmup
          activity: jog
          prescription:
            mode: time
            time_minutes: 15.0
        - type: repeat
          name: 5x800m
          intent: work
          repeat:
            count: 5
          children:
            - type: segment
              name: 800m hard
              intent: work
              activity: run
              prescription:
                mode: distance
                distance_meters: 800.0
              targets:
                intensity:
                  zone: Z4
                  of: threshold_pace
            - type: segment
              name: 2min jog
              intent: recovery
              activity: jog
              prescription:
                mode: time
                time_minutes: 2.0
              recovery:
                style: jog
        - type: segment
          name: Cool-down
          intent: cooldown
          activity: jog
          prescription:
            mode: time
            time_minutes: 10.0

  - id: s_aaaaaaaa02
    day: sat
    sport: bike
    title: Z2 Endurance Ride
    purpose: aerobic base
    prescription:
      description: Long aerobic ride in Z2.
      general_info:
        title: Z2 Ride
        purpose: aerobic base
        workout_type: endurance
        estimated_duration_minutes: 90.0
        difficulty: 4
      session_structure:
        - type: segment
          name: Steady Z2
          intent: work
          activity: ride
          prescription:
            mode: time
            time_minutes: 80.0
          targets:
            intensity:
              percent: 65.0
              of: ftp
"""


def _prescribed(day: dt.date) -> list[dict]:
    with open_session() as s:
        return prescribed_sessions_for_date(s, day)


def test_no_stored_week_returns_empty(seed_coach_db):
    """No stored week row → [] (nothing prescribed)."""
    seed_coach_db()
    out = _prescribed(dt.date(2026, 6, 9))
    assert out == []


def test_returns_session_dicts_with_resolved_fields(seed_coach_db):
    seed_coach_db(weeks={"2026-W24": _WEEK_YAML})

    # Tuesday of W24 = 2026-06-09.
    out = _prescribed(dt.date(2026, 6, 9))
    assert len(out) == 2

    run = next(s for s in out if s["session_type"] == "run")
    bike = next(s for s in out if s["session_type"] == "bike")

    # day_of_week: tue=1, sat=5; week_start = Monday of W24.
    assert run["day_of_week"] == 1
    assert bike["day_of_week"] == 5
    assert run["week_start"] == dt.date(2026, 6, 8)

    # Passthrough + duration from general_info.
    assert run["title"] == "5x800m Threshold"
    assert run["purpose"] == "threshold development"
    assert run["duration_minutes"] == 55.0
    assert bike["duration_minutes"] == 90.0

    # Comparator structure present under generated_data (snake_case dump).
    gd = run["generated_data"]
    assert gd["general_info"]["workout_type"] == "threshold"
    structure = gd["session_structure"]
    assert isinstance(structure, list) and len(structure) == 3
    # The repeat block carries snake_case prescription keys.
    repeat = next(s for s in structure if s["type"] == "repeat")
    work = repeat["children"][0]
    assert work["prescription"]["distance_meters"] == 800.0


def test_a_sessions_link_is_its_own_id(seed_coach_db):
    """The dict's id is the session's ``s_`` id: what a link stores, whatever its place."""
    seed_coach_db(weeks={"2026-W24": _WEEK_YAML})

    out = _prescribed(dt.date(2026, 6, 9))

    assert [s["id"] for s in out] == ["s_aaaaaaaa01", "s_aaaaaaaa02"]


def test_date_anywhere_in_week_resolves_same_week(seed_coach_db):
    """Any date Mon..Sun of W24 loads the same stored week and sessions."""
    seed_coach_db(weeks={"2026-W24": _WEEK_YAML})

    # Sunday of W24 = 2026-06-14; still resolves to the W24 row.
    assert iso_week_of(dt.date(2026, 6, 14)) == "2026-W24"
    out = _prescribed(dt.date(2026, 6, 14))
    assert {s["session_type"] for s in out} == {"run", "bike"}


def test_iso_date_day_resolves_weekday_index(seed_coach_db):
    """A session whose `day` is an ISO date (not a weekday name) resolves
    day_of_week via date.weekday()."""
    iso_date_yaml = """\
iso_week: "2026-W24"
sessions:
  - id: s_aaaaaaaa03
    day: "2026-06-10"
    sport: run
    title: Wednesday Run
    purpose: easy
    prescription:
      description: Easy run.
      general_info:
        title: Easy
        purpose: easy
        workout_type: easy
        estimated_duration_minutes: 40.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Run
          intent: work
          activity: run
          prescription:
            mode: time
            time_minutes: 40.0
"""
    seed_coach_db(weeks={"2026-W24": iso_date_yaml})
    out = _prescribed(dt.date(2026, 6, 10))
    assert len(out) == 1
    # 2026-06-10 is a Wednesday → index 2.
    assert out[0]["day_of_week"] == 2
    assert week_monday("2026-W24") == dt.date(2026, 6, 8)


def test_malformed_week_file_raises(seed_coach_db):
    """A present-but-corrupt stored week surfaces PlanLoadError (callers wrap it)."""
    from traen.db.scoped import get_plan_session
    from traen.db.session import get_engine, session_scope
    from traen.plan.loader import PlanLoadError

    seed_coach_db(weeks={"2026-W24": _WEEK_YAML})
    engine = get_engine()
    try:
        with session_scope(engine) as s:
            get_plan_session(s, "s_aaaaaaaa01").prescription = {"description": "broken"}
    finally:
        engine.dispose()
    with pytest.raises(PlanLoadError):
        _prescribed(dt.date(2026, 6, 9))


def test_the_resolver_finds_a_stored_session_by_its_id_and_nothing_else(seed_coach_db):
    """A link is a session id: one that names a stored session resolves to its row; a removed
    session's id, a positional link the 2026-11 rewrite could not resolve, and no link resolve
    to nothing."""
    from traen.db.session import get_engine, session_scope

    seed_coach_db(weeks={"2026-W24": _WEEK_YAML})
    engine = get_engine()
    try:
        with session_scope(engine) as s:
            rows = plan_sessions_for_links(
                s, ["s_aaaaaaaa02", "s_0000000000", "2026-W24:0:tue:run:5x800m-threshold", None, ""],
            )
    finally:
        engine.dispose()

    assert {link: row.id for link, row in rows.items()} == {"s_aaaaaaaa02": "s_aaaaaaaa02"}
