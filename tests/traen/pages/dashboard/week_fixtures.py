"""The weeks and activities the dashboard's page tests share: a Tuesday run's week (``run_week`` re-dates
it), a week whose sessions target zones, a mixed swim and strength week, and Today's clock with an activity
on it. Invented text only; seed a week with ``seed_coach_db``."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, date, datetime, timedelta

import yaml

from tests.traen.activity_fixtures import add_activity

#: The Tuesday of 2026-W27, Today's date in these tests, and midday on it.
TODAY = date(2026, 6, 30)
NOW = datetime(2026, 6, 30, 12, tzinfo=UTC)


def day_activity(db, *, day=TODAY, minutes=32, sid=None, manual=False, key="activity"):
    """A synced (or, ``manual``, self-reported) activity at midday on ``day``, linked to ``sid``."""
    return add_activity(db, datetime.combine(day, datetime.min.time(), UTC) + timedelta(hours=12),
                        minutes=minutes, key=key, provider="manual" if manual else "garmin", generated_by="test",
                        processed=False, load_score=20, planned_session_id=sid,
                        data_tier="manual" if manual else None)


TUE_RUN_YAML = """\
iso_week: "2026-W27"
sessions:
  - id: s_pv00000002
    day: tue
    sport: run
    title: Shakeout
    purpose: easy
    prescription:
      description: easy 5k
      general_info: {title: x, purpose: y, workout_type: easy,
        estimated_duration_minutes: 32.0, estimated_distance_km: 5.0, difficulty: 2}
      session_structure:
        - {type: segment, name: Easy run, intent: work, activity: run,
           prescription: {mode: time, time_minutes: 32.0},
           targets: {rpe: {min: 2, max: 3}}}
"""


ZONE_TARGET_WEEK_YAML = """\
iso_week: "2026-W27"
sessions:
  - id: s_pv00000003
    day: tue
    sport: bike
    title: Endurance ride
    purpose: aerobic base
    prescription:
      description: steady endurance ride
      general_info: {title: Endurance ride, purpose: aerobic base, workout_type: endurance,
        estimated_duration_minutes: 60.0, difficulty: 3}
      session_structure:
        - {type: segment, name: Steady, intent: work, activity: ride,
           prescription: {mode: time, time_minutes: 60.0},
           targets: {intensity: {zone: Z2, of: ftp}}}
  - id: s_pv00000004
    day: wed
    sport: swim
    title: Aerobic swim
    purpose: aerobic base
    prescription:
      description: steady aerobic swim
      general_info: {title: Aerobic swim, purpose: aerobic base, workout_type: aerobic_endurance,
        estimated_duration_minutes: 40.0, estimated_distance_meters: 1500.0,
        pool_length: "50m", difficulty: 3}
      session_structure:
        - {type: segment, name: Steady, intent: work, activity: swim,
           prescription: {mode: distance, distance_meters: 1500.0},
           targets: {intensity: {zone: Endurance, of: css}}}
"""


MIXED_WEEK_YAML = """\
iso_week: "2026-W27"
sessions:
  - id: s_00000000aa
    day: wed
    sport: swim
    title: "D02 AM — Work sets"
    purpose: aerobic sets
    export_to_garmin: false
    prescription:
      description: aerobic swim
      general_info: {title: Work sets, purpose: aerobic, workout_type: aerobic_endurance,
        estimated_duration_minutes: 60.0, estimated_distance_meters: 1600.0,
        pool_length: "50m", difficulty: 4}
      session_structure:
        - {type: segment, name: Warm-up, intent: warmup, activity: easy_swim,
           prescription: {mode: distance, distance_meters: 400.0},
           targets: {rpe: {min: 2, max: 3}}}
        - type: repeat
          name: Main
          intent: work
          repeat: {count: 8, label: "8 × 100"}
          children:
            - {type: segment, name: 100 swim, activity: swim, intent: work,
               prescription: {mode: distance, distance_meters: 100.0},
               targets: {rpe: {min: 3, max: 4}}}
            - {type: segment, name: Rest, activity: rest, intent: recovery,
               recovery: {style: wall_rest, guidance: 20 s},
               prescription: {mode: time, time_seconds: 20.0}}
  - id: s_00000000ab
    day: fri
    sport: strength
    title: Main lifts
    purpose: max strength
    export_to_garmin: false
    prescription:
      description: main lifts
      general_info: {title: Main lifts, purpose: max strength, workout_type: strength,
        estimated_duration_minutes: 45.0, equipment_needed: [barbell], difficulty: 5}
      blocks:
        - block_type: main
          title: Main lifts
          format: {kind: straight_sets}
          items:
            - type: exercise
              title: Back squat
              program_exercise_id: back-squat
              prescription_id: lower-a-back-squat
              priority: must_do
              dose: {mode: reps, sets: 3, reps: {min: 6, max: 8}, side: bilateral}
              load_prescription: {mode: kg, min: 67.5, max: 72.5}
              effort_target: {mode: rir, min: 3, max: 3}
"""


def run_week(iso: str, session_id: str) -> str:
    """``TUE_RUN_YAML`` as week ``iso``, its run named ``session_id``."""
    return TUE_RUN_YAML.replace("2026-W27", iso).replace("s_pv00000002", session_id)


SELECTED = "s_detail0001"


def mixed_week():
    """``MIXED_WEEK_YAML`` with ``SELECTED``'s run, a second run and an easy bike in front of it."""
    week = yaml.safe_load(MIXED_WEEK_YAML)
    selected = yaml.safe_load(run_week("2026-W27", SELECTED))["sessions"][0]
    duplicate = deepcopy(selected)
    duplicate.update(id="s_detail0002", title="Second run")
    bike = deepcopy(selected)
    bike.update(id="s_detail0003", day="thu", sport="bike", title="Easy bike")
    bike["prescription"]["session_structure"][0]["activity"] = "ride"
    bike["prescription"]["general_info"]["workout_type"] = "endurance"
    bike["prescription"]["general_info"].pop("estimated_distance_km")
    week["sessions"] = [selected, duplicate, bike, *week["sessions"]]
    return yaml.safe_dump(week)

