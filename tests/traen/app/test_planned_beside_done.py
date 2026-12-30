"""The reads the athlete's Claude calls on one session carry what was planned beside what was done
(WORKLOG D275, D276).

The call record showed the athlete's Claude reading single sessions mainly through
``activity_detail`` and ``session_stats``, rarely ``session_context``, and two reviews of the code
found the plan dropped on the way: ``session_context`` copied only ``general_info`` and
``session_structure`` out of the prescription (a strength session's blocks, an ``other`` session
whole and every sport's fuelling dose were lost), and ``activity_detail`` built the matched
session's report and kept only its comparison. Every test drives the handler ``/mcp`` runs, on
invented values (D189):

- ``session_context`` on a strength session, an ``other`` session and a ride with a fuelling plan
  and a session report: the whole prescription (the fuelling dose there alone, never copied into
  the athlete's words), the distance, and the watch's effort and feel where the record holds none.
- ``activity_detail`` on a matched and an unmatched activity: the planned session's id, purpose,
  status and the deltas and flags its report computed, the comparator's score and verdict left to
  ``interval_adherence``, and nothing for the unmatched one.
- ``recent_activities`` on a double day (two runs, one planned): the local start time and the
  session each completes, by the completion rule week_review applies one ISO week at a time
  (D263), a stale link across a week's edge included.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import time_machine

from tests.traen import session_analysis_fixtures as fx
from tests.traen.activity_fixtures import add_activity
from tests.traen.mcp_calls import mcp_call
from tests.traen.plan_seed import seed_week
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType
from traen.schemas.fuelling import fuelling_band

SUBJECT = "planned-beside-done@example.invalid"
CPH = ZoneInfo("Europe/Copenhagen")
#: Wednesday 14 October 2026, midday in Copenhagen (2026-W42).
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=CPH)

STRENGTH = "s_pbdstr0001"
OTHER = "s_pbdoth0001"
RIDE = "s_pbdride001"
RUN = "s_pbdrun0001"

STRENGTH_KEY = "21900000701"
OTHER_KEY = "21900000702"
RIDE_KEY = "21900000703"
MORNING_RUN_KEY = "21900000704"
EVENING_RUN_KEY = "21900000705"
STALE_LINK_KEY = "21900000706"

_W41 = """\
iso_week: "2026-W41"
sessions:
  - id: s_pbdrun0001
    day: sun
    sport: run
    title: Easy run
    purpose: aerobic volume at conversational effort
    prescription:
      description: Easy aerobic run on soft ground.
      general_info:
        title: Easy run
        purpose: aerobic volume
        workout_type: easy
        estimated_duration_minutes: 45.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Easy
          intent: work
          activity: run
          prescription: {mode: time, time_minutes: 45.0}
          targets: {rpe: {min: 2, max: 3}}
"""

_W42 = """\
iso_week: "2026-W42"
sessions:
  - id: s_pbdstr0001
    day: mon
    sport: strength
    title: Lower strength
    purpose: maintain force capacity
    prescription:
      description: restrained lower-body dose
      general_info:
        title: Lower strength
        purpose: maintain force capacity
        workout_type: lower
        estimated_duration_minutes: 10.0
        equipment_needed: [barbell]
        difficulty: 5
      program_context:
        program_id: base-lower
        slot_key: A
        week_number: 3
        prescription_ids: [lower-a-squat]
      blocks:
        - block_type: main
          title: Main lift
          format: {kind: straight_sets}
          items:
            - type: exercise
              title: Back squat
              program_exercise_id: back-squat
              prescription_id: lower-a-squat
              priority: must_do
              dose: {mode: reps, sets: 3, reps: {min: 5, max: 6}, side: bilateral}
              load_prescription: {mode: kg, min: 80, max: 85}
              effort_target: {mode: rir, min: 2, max: 2}
  - id: s_pbdoth0001
    day: mon
    sport: other
    title: Easy yoga
    purpose: mobility
    prescription:
      description: easy flow
      duration_minutes: 30
      effort: easy
      activity_type: yoga
  - id: s_pbdride001
    day: tue
    sport: bike
    title: Long ride
    purpose: aerobic durability with race fuelling
    prescription:
      description: Long steady ride, rehearse race fuelling.
      general_info:
        title: Long ride
        purpose: aerobic durability
        workout_type: endurance
        estimated_duration_minutes: 150.0
        difficulty: 4
      fuelling:
        carbs_g_per_h: {min: 60, max: 80}
        fluid_ml_per_h: {min: 500, max: 750}
      session_structure:
        - type: segment
          name: Steady
          intent: work
          activity: ride
          prescription: {mode: time, time_minutes: 150.0}
          targets: {rpe: {min: 3, max: 4}}
"""


def _local(day: int, hour: int, minute: int = 0) -> dt.datetime:
    """A start in October 2026 on the athlete's clock, as the store keeps it (UTC)."""
    return dt.datetime(2026, 10, day, hour, minute, tzinfo=CPH).astimezone(dt.UTC)


@pytest.fixture
def athlete():
    athlete_id = provision_user(SUBJECT)
    with use_athlete(athlete_id), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
    with use_subject(SUBJECT):
        seed_week(_W41, base_revision="new", reason="seed")
        seed_week(_W42, base_revision="new", reason="seed")
    with use_athlete(athlete_id), open_session() as s:
        # The double day: the planned easy run's day holds two runs, neither linked by the sync.
        add_activity(s, _local(11, 7, 30), key=MORNING_RUN_KEY, sport=SportType.RUN, minutes=44,
                     distance_km=8.8, load_score=48.0, title="Morning run")
        add_activity(s, _local(11, 18), key=EVENING_RUN_KEY, sport=SportType.RUN, minutes=20,
                     distance_km=3.9, load_score=18.0, title="Evening shakeout")
        add_activity(s, _local(12, 7), key=OTHER_KEY, sport=SportType.OTHER, minutes=30, title="Yoga")
        add_activity(s, _local(12, 17), key=STRENGTH_KEY, sport=SportType.STRENGTH, minutes=12,
                     title="Strength")
        # The ride the sync linked to its session; the watch asked for its effort and feel.
        add_activity(s, _local(13, 8), key=RIDE_KEY, sport=SportType.BIKE, minutes=150, distance_km=61.234,
                     load_score=120.0, planned_session_id=RIDE, workout_rpe=70, feel=75, title="Long ride")
    _mcp("record_session_report", activity_key=RIDE_KEY,
         report={"session_rpe": 6, "carbs_g": 120, "fluid_ml": 1500})
    return athlete_id


def _mcp(name: str, **args) -> dict:
    return mcp_call(SUBJECT, name, args, clock=CLOCK)


def _rows(payload: dict) -> list[dict]:
    """The TSV block back as dicts, as a model reads it: column by header name."""
    lines = payload["activities"].splitlines()
    header = lines[0].split("\t")
    return [dict(zip(header, line.split("\t"), strict=True)) for line in lines[1:]]


# ── session_context: the whole prescription (D275) ─────────────────────────


def test_a_strength_session_carries_its_blocks_and_program(athlete):
    planned = _mcp("session_context", activity_key=STRENGTH_KEY)["planned"]

    assert (planned["session_id"], planned["sport"], planned["workout_type"]) == (STRENGTH, "strength", "lower")
    prescription = planned["prescription"]
    assert prescription["description"] == "restrained lower-body dose"
    assert prescription["program_context"]["slot_key"] == "A"
    [block] = prescription["blocks"]
    [squat] = block["items"]
    assert (squat["title"], squat["dose"]["sets"], squat["load_prescription"]) == (
        "Back squat", 3, {"mode": "kg", "min": 80.0, "max": 85.0})
    assert squat["effort_target"] == {"mode": "rir", "min": 2.0, "max": 2.0}
    assert "general_info" not in planned and "session_structure" not in planned


def test_an_other_session_carries_its_activity_type_effort_and_minutes(athlete):
    planned = _mcp("session_context", activity_key=OTHER_KEY)["planned"]

    assert planned["session_id"] == OTHER and planned["match_inferred"] is True
    assert planned["prescription"] == {
        "description": "easy flow", "duration_minutes": 30.0, "effort": "easy", "activity_type": "yoga",
    }
    assert planned["estimated_minutes"] == 30.0


def test_a_rides_fuelling_dose_is_the_prescriptions_and_the_record_holds_the_intake(athlete):
    context = _mcp("session_context", activity_key=RIDE_KEY)

    planned = context["planned"]
    assert planned["prescription"]["description"] == "Long steady ride, rehearse race fuelling."
    assert planned["prescription"]["session_structure"][0]["name"] == "Steady"
    dose = {"carbs_g_per_h": {"min": 60.0, "max": 80.0}, "fluid_ml_per_h": {"min": 500.0, "max": 750.0}}
    assert planned["prescription"]["fuelling"] == dose

    # The athlete's words hold what was said: the record's intake and its duration band, never the plan's
    # dose, which is said once, in the prescription.
    fuelling = context["athlete_words"]["session_report"]["fuelling"]
    assert "prescribed" not in fuelling
    assert (fuelling["carbs_g"], fuelling["carbs_g_per_h"], fuelling["fluid_ml_per_h"]) == (120.0, 48.0, 600.0)
    band, reference = fuelling_band(150 * 60)
    assert (fuelling["band"], fuelling["band_reference"]) == (band.value, reference)
    review = _mcp("week_review", iso_week="2026-W42", detail=True)
    [ride] = [s for s in review["planned"]["sessions"] if s["session_id"] == RIDE]
    assert (ride["fuelling"]["prescribed"], ride["fuelling"]["recorded"]) == (dose, fuelling)


def test_the_activity_carries_its_distance_and_the_watchs_effort_where_the_record_holds_none(athlete):
    context = _mcp("session_context", activity_key=RIDE_KEY)

    assert context["activity"]["distance_km"] == 61.23
    words = context["athlete_words"]
    assert words["session_report"]["session_rpe"] == 6 and "feel" not in words["session_report"]
    # The record's rating wins and is not repeated; the watch's differs, so it is named; the feel the
    # record lacks resolves from the watch, with its source (as week_review(detail)'s `report`).
    assert "rpe" not in words and words["watch_rpe"] == 7.0
    assert (words["feel"], words["feel_source"]) == (4, "watch")
    review = _mcp("week_review", iso_week="2026-W42", detail=True)
    [ride] = [s for s in review["planned"]["sessions"] if s["session_id"] == RIDE]
    assert ride["report"] == {"session_rpe": 6, "watch_rpe": 7.0, "feel": 4, "feel_source": "watch"}


def test_without_a_record_the_rating_resolves_from_the_next_source(athlete):
    with use_athlete(athlete), open_session() as s:
        from sqlalchemy import update

        from traen.db.models import ActivityResult, RawActivity

        raw_id = s.query(RawActivity.id).filter(RawActivity.provider_activity_id == STRENGTH_KEY).scalar()
        s.execute(update(ActivityResult).where(ActivityResult.raw_activity_id == raw_id).values(workout_rpe=60))
    words = _mcp("session_context", activity_key=STRENGTH_KEY)["athlete_words"]

    assert "session_report" not in words
    assert (words["rpe"], words["rpe_source"]) == (6.0, "watch") and "watch_rpe" not in words


def test_not_carried_names_week_review_for_the_execution_report(athlete):
    not_carried = _mcp("session_context", activity_key=RIDE_KEY)["not_carried"]

    assert any("each rep planned beside done; read with detail=true (week_review)" in line for line in not_carried)


# ── activity_detail: the planned session it completed (D276) ────────────────


def test_a_matched_activity_names_its_planned_session_status_and_adherence(athlete):
    detail = _mcp("activity_detail", activity_key=MORNING_RUN_KEY)

    review = _mcp("week_review", iso_week="2026-W41", detail=True)
    [run] = [s for s in review["planned"]["sessions"] if s["session_id"] == RUN]
    assert detail["planned_session"].pop("key_part") == run["key_part"]
    assert detail["planned_session"] == {
        "session_id": RUN,
        "date": "2026-10-11",
        "title": "Easy run",
        "purpose": "aerobic volume at conversational effort",
        "status": run["status"],
        "deltas": [{"metric": "duration_min", "planned": 45.0, "actual": 44.0, "delta": -1.0, "delta_pct": -2.2}],
        "flags": ["match_inferred_same_day"],
    }
    # The status ladder's own word, and the deltas and flags, as week_review(detail) prints them.
    assert run["status"] == "completed"
    assert (run["deltas"][0], run["flags"]) == (detail["planned_session"]["deltas"][0], ["match_inferred_same_day"])
    # Placed with the activity's identity, ahead of its device facts.
    keys = list(detail)
    assert set(keys[:keys.index("planned_session")]) <= {
        "activity_key", "date", "sport", "title", "minutes", "km", "load", "tier", "intervals", "rpe", "rpe_source"}


def test_where_the_comparator_applied_its_score_and_verdict_are_said_once_in_interval_adherence():
    """The 5 x 5 threshold ride (``session_analysis_fixtures``): the reps were compared. The planned
    session carries the status week_review prints, and the comparator's headline stays in
    interval_adherence alone, the same score and verdict week_review(detail) prints."""
    with time_machine.travel(fx.CLOCK, tick=False):
        fx.seed_five_by_five()
    detail = mcp_call(fx.SUBJECT, "activity_detail", {"activity_key": fx.KEY}, clock=fx.CLOCK)

    planned = detail["planned_session"]
    assert (planned["session_id"], planned["title"], planned["date"]) == (
        fx.PLANNED_SESSION_ID, "5x5 threshold", fx.DAY.isoformat())
    assert not {"adherence_score", "adherence_verdict"} & set(planned)
    adherence = detail["interval_adherence"]
    assert adherence["applicable"] is True
    review = mcp_call(fx.SUBJECT, "week_review", {"iso_week": fx.ISO_WEEK, "detail": True}, clock=fx.CLOCK)
    [ride] = [s for s in review["planned"]["sessions"] if s["session_id"] == fx.PLANNED_SESSION_ID]
    assert (planned["status"], adherence["adherence_score"], adherence["verdict"]) == (
        ride["status"], ride["adherence_score"], ride["adherence_verdict"])


def test_an_unmatched_activity_names_no_planned_session(athlete):
    detail = _mcp("activity_detail", activity_key=EVENING_RUN_KEY)

    assert detail["activity_key"] == EVENING_RUN_KEY
    assert "planned_session" not in detail and "interval_adherence" not in detail


# ── recent_activities: the start and the session each row completed (D276) ─


def test_a_double_day_lists_both_starts_and_the_one_session_completed(athlete):
    rows = {row["activity_key"]: row for row in _rows(_mcp("recent_activities", limit=10))}

    morning, evening = rows[MORNING_RUN_KEY], rows[EVENING_RUN_KEY]
    assert (morning["date"], morning["start"], morning["session_id"]) == ("2026-10-11", "07:30", RUN)
    assert (evening["date"], evening["start"], evening["session_id"]) == ("2026-10-11", "18:00", "")
    assert (rows[RIDE_KEY]["start"], rows[RIDE_KEY]["session_id"]) == ("08:00", RIDE)
    assert rows[STRENGTH_KEY]["session_id"] == STRENGTH and rows[OTHER_KEY]["session_id"] == OTHER


def test_each_rows_session_is_the_one_week_review_counts(athlete):
    """Inferred matches count as the week does: the session each row names is the session_id
    week_review prints on the same activity, every week of the page."""
    listed = {row["activity_key"]: row["session_id"] or None for row in _rows(_mcp("recent_activities", limit=10))}

    reviewed: dict[str, str | None] = {}
    for week in ("2026-W41", "2026-W42"):
        for day in _mcp("week_review", iso_week=week)["days"]:
            for activity in day["activities"]:
                reviewed[activity["activity_key"]] = activity.get("session_id")
    assert listed == reviewed and len(listed) == 5


def test_a_stale_link_across_a_weeks_edge_completes_what_week_review_says(athlete):
    """A Monday run whose stored link names the Sunday session of the week before (a link left
    stale): week_review hands the rule one ISO week, so the link claims nothing in the Monday's week
    and the Sunday session is completed by the run of its own day. recent_activities, activity_detail
    and week_review name the same session on every activity, by construction."""
    with use_athlete(athlete), open_session() as s:
        add_activity(s, _local(12, 6, 45), key=STALE_LINK_KEY, sport=SportType.RUN, minutes=45,
                     distance_km=9.1, load_score=50.0, planned_session_id=RUN, title="Monday run")

    listed = {row["activity_key"]: row["session_id"] or None for row in _rows(_mcp("recent_activities", limit=10))}
    reviewed: dict[str, str | None] = {}
    for week in ("2026-W41", "2026-W42"):
        for day in _mcp("week_review", iso_week=week)["days"]:
            for activity in day["activities"]:
                reviewed[activity["activity_key"]] = activity.get("session_id")
    detailed = {key: (_mcp("activity_detail", activity_key=key).get("planned_session") or {}).get("session_id")
                for key in listed}

    assert (listed[STALE_LINK_KEY], listed[MORNING_RUN_KEY]) == (None, RUN)
    assert listed == reviewed == detailed and len(listed) == 6


def test_a_self_report_given_no_clock_time_lists_no_start(athlete):
    _mcp("log_activity", sport="run", date="2026-10-14", duration_minutes=25, title="Untimed jog")
    [row] = [r for r in _rows(_mcp("recent_activities", limit=10)) if r["title"] == "Untimed jog"]

    assert row["date"] == "2026-10-14" and row["start"] == ""
