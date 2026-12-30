"""``week_review`` reads intensity per session and per intent (WORKLOG D245).

- **Totals first.** The return opens with the week, its totals, the 28-day flags, efficiency, the wellness
  flags and the illnesses; then each planned session; then each day (E-A44, E-A106), with detail or without.
- **Each session's own facts**, only when present: a run, ride or swim's time in zone on its one basis, the
  athlete's RPE and feel, ``hr_sensor: wrist`` for wrist optical heart rate and the HR detector's stored
  findings with their minutes; each planned session's effective intensity.
- **The planned-easy column.** ``totals.by_sport``'s ``planned_easy_time_in_zone`` counts only activities that
  completed a session whose effective intensity is easy AND whose workout type intends easy work, with how
  many of those prescribe reps, carry an HR finding or were on a wrist sensor (the science pre-review's test:
  an easy run with 6 strides (100 m, about 20 s), a run tempo and a swim race_pace; only the easy run enters, as 1 with
  strides). Facts only (E-S187, E-S240).
- **With detail** (D249): a strength session's sets and a swim's reps are read in their key-part facts alone.

The week is invented, seeded with the clock before it and read the Monday after.
"""

from __future__ import annotations

import datetime as dt
import json
import sys

import pytest
import time_machine

from tests.traen.activity_fixtures import add_activity
from tests.traen.plan_seed import seed_week
from traen.app import tools
from traen.coach.athlete import set_athlete_timezone
from traen.coach.dose import INTENSITY_DONE_RULE
from traen.db.context import use_athlete
from traen.db.hr_quality_models import Finding
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import HrSource, LoadBasis, SportType
from traen.interactions.session_report_write import put_session_report
from traen.schemas.session_report import SessionReportPatch

SUBJECT = "week-review-intensity@example.invalid"
WEEK = "2026-W42"  # Monday 12 October .. Sunday 18 October 2026
SEEDED = dt.datetime(2026, 10, 5, 12, 0, tzinfo=dt.UTC)
MONDAY_AFTER = dt.datetime(2026, 10, 19, 12, 0, tzinfo=dt.UTC)
EASY, TEMPO, SWIM, RIDE, STRENGTH = "s_izeasyrun1", "s_iztemporun", "s_izswimrace", "s_izride0001", "s_izstrength"
EASY_KEY, TEMPO_KEY, SWIM_KEY, RIDE_KEY, STRENGTH_KEY = "g-iz-easy", "g-iz-tempo", "g-iz-swim", "g-iz-ride", "g-iz-str"


def _general(title: str, workout_type: str, minutes: float, extra: str = "") -> str:
    return (f"      general_info: {{title: {title}, purpose: made-up purpose, workout_type: {workout_type}, "
            f"estimated_duration_minutes: {minutes}, difficulty: 4{extra}}}\n")


def _head(sid: str, day: str, sport: str, title: str) -> str:
    return (f"  - id: {sid}\n    day: {day}\n    sport: {sport}\n    title: {title}\n    purpose: made-up purpose\n"
            "    prescription:\n      description: made-up description\n")


_EASY_RUN = _head(EASY, "mon", "run", "Easy run with strides") + _general("Easy run with strides", "easy", 48.0) + """\
      session_structure:
        - {type: segment, name: Easy, intent: work, activity: run,
           prescription: {mode: time, time_minutes: 40.0}, targets: {rpe: {min: 2, max: 3}}}
        - type: repeat
          name: Strides
          intent: work
          repeat: {count: 6}
          children:
            - {type: segment, name: Stride, intent: work, activity: run,
               prescription: {mode: distance, distance_meters: 100.0}, targets: {rpe: {min: 8, max: 9}}}
            - {type: segment, name: Jog, intent: recovery, activity: jog,
               prescription: {mode: time, time_minutes: 1.0}}
"""

_TEMPO_RUN = _head(TEMPO, "tue", "run", "Tempo run") + _general("Tempo run", "tempo", 45.0) + """\
      session_structure:
        - {type: segment, name: Warm-up, intent: warmup, activity: run,
           prescription: {mode: time, time_minutes: 15.0}, targets: {rpe: {min: 2, max: 3}}}
        - {type: segment, name: Tempo, intent: work, activity: run,
           prescription: {mode: time, time_minutes: 20.0}, targets: {rpe: {min: 5, max: 6}}}
        - {type: segment, name: Cool-down, intent: cooldown, activity: run,
           prescription: {mode: time, time_minutes: 10.0}, targets: {rpe: {min: 2, max: 3}}}
"""

_RACE_SWIM = _head(SWIM, "wed", "swim", "Race pace swim") + _general(
    "Race pace swim", "race_pace", 50.0, ", estimated_distance_meters: 2400.0, pool_length: \"25m\"") + """\
      session_structure:
        - {type: segment, name: Warm-up, intent: warmup, activity: easy_swim,
           prescription: {mode: distance, distance_meters: 600.0}, targets: {rpe: {min: 2, max: 3}}}
        - type: repeat
          name: Main
          intent: work
          repeat: {count: 16}
          children:
            - {type: segment, name: 100 swim, activity: swim, intent: work,
               prescription: {mode: distance, distance_meters: 100.0}, targets: {rpe: {min: 7, max: 8}}}
            - {type: segment, name: Rest, activity: rest, intent: recovery,
               recovery: {style: wall_rest, guidance: 15 s}, prescription: {mode: time, time_seconds: 15.0}}
        - {type: segment, name: Cool-down, intent: cooldown, activity: easy_swim,
           prescription: {mode: distance, distance_meters: 200.0}, targets: {rpe: {min: 2, max: 3}}}
"""

_RIDE = _head(RIDE, "thu", "bike", "Endurance ride") + _general("Endurance ride", "endurance", 90.0) + """\
      session_structure:
        - {type: segment, name: Steady, intent: work, activity: ride,
           prescription: {mode: time, time_minutes: 90.0}, targets: {intensity: {zone: Z2, of: ftp}}}
"""


def _exercise(title: str, exercise: str, sets: int, load: str) -> str:
    return f"""\
            - type: exercise
              title: {title}
              program_exercise_id: {exercise}
              prescription_id: iz-{exercise}
              priority: must_do
              dose: {{mode: reps, sets: {sets}, reps: {{min: 5, max: 6}}, side: bilateral}}
              load_prescription: {{mode: kg, {load}}}
              effort_target: {{mode: rir, min: 2, max: 2}}
"""


_STRENGTH = f"""\
  - id: {STRENGTH}
    day: fri
    sport: strength
    title: Lower strength
    purpose: maintain force capacity
    prescription:
      description: made-up lower-body dose
      general_info:
        title: Lower strength
        purpose: maintain force capacity
        workout_type: lower
        estimated_duration_minutes: 40.0
        equipment_needed: [barbell]
        difficulty: 5
      blocks:
        - block_type: main
          title: Main lifts
          format: {{kind: straight_sets}}
          items:
""" + "".join(_exercise(title, exercise, sets, load) for title, exercise, sets, load in (
    ("Back squat", "back-squat", 4, "min: 80, max: 85"),
    ("Romanian deadlift", "rdl", 3, "min: 70, max: 75"),
    ("Split squat", "split-squat", 3, "min: 20, max: 24"),
    ("Hip thrust", "hip-thrust", 3, "min: 60, max: 70"),
))

WEEK_YAML = f'iso_week: "{WEEK}"\nsessions:\n' + _EASY_RUN + _TEMPO_RUN + _RACE_SWIM + _RIDE + _STRENGTH


def _sets() -> list[dict]:
    """The strength log: every planned set done, the squat's last at a lighter load."""
    out = []
    for item, (title, exercise, sets, load) in enumerate((("Back squat", "back-squat", 4, 82.5),
                                                          ("Romanian deadlift", "rdl", 3, 72.5),
                                                          ("Split squat", "split-squat", 3, 22.0),
                                                          ("Hip thrust", "hip-thrust", 3, 65.0))):
        for index in range(1, sets + 1):
            out.append({
                "block_index": 0, "item_index": item, "set_index": index, "title": title,
                "program_exercise_id": exercise, "prescription_id": f"iz-{exercise}", "mode": "reps",
                "actual_reps": 6 if index < sets else 5, "actual_load": load - (2.5 if index == sets else 0.0),
                "load_unit": "kg", "load_semantics": "external", "side": "bilateral", "status": "done",
            })
    return out


def _swim_reps() -> dict:
    """Sixteen 100 m reps detected, each a second slower than the last."""
    bouts, clock = [], 600
    for i in range(16):
        seconds = 88 + i
        bouts.append({"order": i + 1, "start_sec": clock, "end_sec": clock + seconds, "duration_sec": seconds,
                      "distance_m": 100.0, "avg_speed": 100.0 / seconds})
        clock += seconds + 15
    return {"sets": [{"set_order": 1, "bouts": bouts, "recoveries": [{"order": i + 1, "duration_sec": 15}
                                                                       for i in range(15)]}]}


def _at(day: int, hour: int = 6) -> dt.datetime:
    return dt.datetime(2026, 10, day, hour, 0, tzinfo=dt.UTC)


@pytest.fixture
def week():
    athlete = provision_user(SUBJECT)
    with use_athlete(athlete), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
    with time_machine.travel(SEEDED, tick=False), use_subject(SUBJECT):
        seed_week(WEEK_YAML, base_revision="new", reason="the week under review")
    with use_athlete(athlete), open_session() as s:
        add_activity(s, _at(12), sport=SportType.RUN, minutes=48, key=EASY_KEY, distance_km=8.6, load_score=42.0,
                     planned_session_id=EASY, hr_source=HrSource.WRIST_OPTICAL, load_basis=LoadBasis.HR,
                     zone_distribution={"Z1": 10.0, "Z2": 30.0, "Z3": 6.0, "Z4": 2.0})
        add_activity(s, _at(13), sport=SportType.RUN, minutes=45, key=TEMPO_KEY, distance_km=9.4, load_score=58.0,
                     planned_session_id=TEMPO, hr_source=HrSource.PAIRED_SENSOR, load_basis=LoadBasis.HR,
                     workout_rpe=60, zone_distribution={"Z1": 15.0, "Z2": 10.0, "Z3": 18.0, "Z4": 2.0})
        add_activity(s, _at(14), sport=SportType.SWIM, minutes=52, key=SWIM_KEY, distance_km=2.4, load_score=45.0,
                     planned_session_id=SWIM, interval_analysis=_swim_reps())
        add_activity(s, _at(15), sport=SportType.BIKE, minutes=90, key=RIDE_KEY, distance_km=48.0, load_score=70.0,
                     planned_session_id=RIDE, hr_source=HrSource.PAIRED_SENSOR, load_basis=LoadBasis.POWER,
                     power_zone_distribution={"Z1": 20.0, "Z2": 60.0, "Z3": 10.0},
                     zone_distribution={"Z1": 40.0, "Z2": 45.0, "Z3": 5.0})
        add_activity(s, _at(16, 16), sport=SportType.STRENGTH, minutes=40, key=STRENGTH_KEY, load_score=30.0,
                     planned_session_id=STRENGTH, strength_sets=_sets())
        s.add(Finding(finding_type="hr_stretch", provider="garmin", provider_activity_id=EASY_KEY,
                      shape="start_plateau", start_s=0, end_s=540, detector_version=2, numbers={"excess_bpm": 14.0},
                      status="open"))
        # An older detector version's finding on the same recording: not read beside the newer one.
        s.add(Finding(finding_type="hr_stretch", provider="garmin", provider_activity_id=EASY_KEY,
                      shape="start_plateau", start_s=0, end_s=480, detector_version=1, numbers={"excess_bpm": 12.0},
                      status="open"))
        s.commit()
        put_session_report(s, EASY_KEY, SessionReportPatch(session_rpe=3, feel=4), source="mcp")
        put_session_report(s, SWIM_KEY, SessionReportPatch(session_rpe=7), source="mcp")
        s.commit()
    return athlete


def _review(**kw) -> dict:
    with time_machine.travel(MONDAY_AFTER, tick=False), use_subject(SUBJECT):
        return tools.week_review(WEEK, **kw)


def _activity(view: dict, key: str) -> dict:
    return next(a for day in view["days"] for a in day["activities"] if a["activity_key"] == key)


def _by_sport(view: dict) -> dict[str, dict[str, str]]:
    head, *rows = view["totals"]["by_sport"].splitlines()
    columns = head.split("\t")
    return {cells[0]: dict(zip(columns, cells)) for cells in (row.split("\t") for row in rows)}


@pytest.mark.parametrize("detail", [False, True], ids=["default", "detail"])
def test_the_totals_and_flags_come_first_then_planned_then_days(week, detail):
    keys = list(_review(detail=detail))
    assert keys[:3] == ["week", "start_date", "end_date"]
    assert keys.index("totals") < keys.index("execution_flags") < keys.index("efficiency")
    assert keys.index("efficiency") < keys.index("wellness_flags") < keys.index("illnesses")
    assert keys[-2:] == ["planned", "days"]


def test_each_run_ride_and_swim_carries_its_own_facts_only_when_present(week):
    view = _review()
    easy = _activity(view, EASY_KEY)
    assert easy["time_in_zone"] == "hr low 40 · mid 8 min"
    assert (easy["rpe"], easy["feel"]) == (3.0, 4)
    assert easy["hr_sensor"] == "wrist"
    # The newest detector version's finding alone, its stretch in whole minutes.
    assert easy["hr_finding"] == "start plateau 0-9 min"
    tempo = _activity(view, TEMPO_KEY)
    assert tempo["time_in_zone"] == "hr low 25 · mid 20 min" and tempo["rpe"] == 6.0
    assert "hr_sensor" not in tempo and "hr_finding" not in tempo and "feel" not in tempo
    # A ride on its one basis, power; never its heart rate beside it.
    assert _activity(view, RIDE_KEY)["time_in_zone"] == "power low 80 · mid 10 min"
    # A swim with no zone minutes: no time in zone, its rating still there.
    swim = _activity(view, SWIM_KEY)
    assert "time_in_zone" not in swim and swim["rpe"] == 7.0
    strength = _activity(view, STRENGTH_KEY)
    assert not {"time_in_zone", "rpe", "hr_sensor", "hr_finding"} & set(strength)


def test_each_planned_session_names_its_effective_intensity(week):
    sessions = {s["session_id"]: s for s in _review()["planned"]["sessions"]}
    assert sessions[EASY]["intensity"] == "easy"
    assert sessions[TEMPO]["intensity"] == "quality"  # the label's word: a run tempo is quality (D255 a)
    assert sessions[RIDE]["intensity"] == "easy"
    assert {s["intensity"] for s in sessions.values()} <= {"easy", "quality", "hard"}


def test_only_the_easy_intent_sessions_enter_the_planned_easy_column_with_their_counts(week):
    """The science pre-review's test: the tempo run (quality by its label) and the race-pace swim (easy by its
    label) intend no easy work, and stay out; the easy run with 6 strides enters as one session, with its strides,
    its finding and its wrist sensor."""
    rows = _by_sport(_review())
    assert rows["run"]["time_in_zone"].startswith("hr low 65 · mid 28 min")
    assert rows["run"]["planned_easy_time_in_zone"] == (
        "hr low 40 · mid 8 min, 1 session (reps 1, hr_finding 1, wrist 1)")
    assert rows["bike"]["planned_easy_time_in_zone"] == (
        "power low 80 · mid 10 min, 1 session (reps 0, hr_finding 0, wrist 0)")
    assert rows["swim"]["planned_easy_time_in_zone"] == "-"
    assert rows["strength"]["planned_easy_time_in_zone"] == "-"


def test_the_legend_says_the_basis_both_ways_and_the_planned_easy_column(week):
    legend = _review()["totals"]["by_sport_legend"]
    assert INTENSITY_DONE_RULE in legend and "power reads low" in legend
    assert "planned_easy_time_in_zone" in legend


def test_the_findings_are_read_in_one_query_for_the_week(week, monkeypatch):
    from traen.analytics import hr_findings

    calls = []
    original = hr_findings.findings_by_raw
    monkeypatch.setattr(hr_findings, "findings_by_raw", lambda *a, **k: calls.append(1) or original(*a, **k))
    _review()
    assert len(calls) == 1


def test_a_findings_read_that_raises_costs_the_findings_alone(week, monkeypatch):
    from traen.analytics import hr_findings

    def raises(*args, **kwargs):
        raise ValueError("made-up failure")

    monkeypatch.setattr(hr_findings, "findings_by_raw", raises)
    view = _review()
    easy = _activity(view, EASY_KEY)
    assert "hr_finding" not in easy and easy["time_in_zone"] == "hr low 40 · mid 8 min"
    # Not read, never 0: the cell's own rule (week_sports' docstring).
    assert _by_sport(view)["run"]["planned_easy_time_in_zone"].endswith("(reps 1, hr_finding not read, wrist 1)")


def _planned(view: dict, session_id: str) -> dict:
    return next(s for s in view["planned"]["sessions"] if s["session_id"] == session_id)


def test_with_detail_a_strength_session_s_sets_are_one_line_in_its_key_part(week):
    """D249: the sets done of those planned, their outcomes and each exercise's top load beside its plan, said
    once; the record's rating, feel and notes kept beside it. The split squat's last set, 19.5 kg against
    20-24, is the one under."""
    with use_athlete(week), open_session() as s:
        put_session_report(s, STRENGTH_KEY, SessionReportPatch(session_rpe=6, feel=3, notes="made-up note"),
                           source="mcp")
        s.commit()
    entry = _planned(_review(detail=True), STRENGTH)
    assert entry["strength"] == {"duration_minutes": 40, "session_rpe": 6, "feel": 3, "notes": "made-up note"}
    assert entry["key_part"]["strength"][0] == (
        "13/13 sets done: 12 on target, 1 under; top load Back squat 82.5 kg (plan 80-85), Romanian "
        "deadlift 72.5 kg (plan 70-75), Split squat 22 kg (plan 20-24), Hip thrust 65 kg (plan 60-70).")
    assert not {"strength", "key_part"} & set(_planned(_review(), STRENGTH))


def test_with_detail_a_swim_s_reps_are_its_key_part_in_place_of_its_sets_and_bouts(week):
    """D249: the reps found of those planned and how they held, half against half (E-S310). The plan gave them an
    effort and no pace, so none is counted on target; the length each had says nothing of that."""
    view = _review(detail=True)
    swim = _planned(view, SWIM)
    assert not {"sets", "bouts"} & set(swim)
    facts = swim["key_part"]
    assert facts["work"][0] == "16 of 16 planned reps found." and "on target" not in json.dumps(facts)
    assert facts["held"][0].startswith("Pace of 16 like reps of 100 m, in order: 1:28,")
    assert "to the second speed fell" in facts["held"][1]
    assert swim["notes"] == ["Completed 16/16 planned reps"] and swim["report"] == {"session_rpe": 7}


def test_the_sizes_of_the_week(week):
    """The week's size with detail and without, printed for the record (D245, D249: detail 23,968 characters
    before the strength sets and swim reps became one line each, 10,464 after)."""
    default, detail = (len(json.dumps(_review(detail=d), separators=(",", ":"), ensure_ascii=False))
                       for d in (False, True))
    print(f"week_review on the intensity fixture: default {default:,}, detail {detail:,} characters", file=sys.stderr)
    assert default < detail
