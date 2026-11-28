"""A self-report books its load on a day that has happened, and its echo speaks the columns'
words (the bug hunt's BH-49, BH-82 and BH-83).

The dashboard's completion tick booked a session on its planned day and accepted one planned
next week, and ``log_activity`` accepted any future date: load landed on a day that had not
happened. Both now refuse a day after the athlete's today, on the athlete's calendar. The
echo of a manual log named the load ladder's rung (``sport_default``) where every read says
the column's basis (``duration``), and the transient synthetic match id where every other
surface names the durable ``s_`` session.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import time_machine
from sqlalchemy import func, select

from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.identity import Athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.sync.manual import ManualLogError, materialize_completion
from traen.timezone import use_athlete_zone

SUBJECT = "wp8-dates@example.invalid"
CPH = ZoneInfo("Europe/Copenhagen")
#: Wednesday 14 October 2026, midday on the athlete's clock (ISO week 2026-W42).
NOW = dt.datetime(2026, 10, 14, 12, 0, tzinfo=CPH)


def _week(iso_week: str, session_id: str, sport: str = "run") -> str:
    return f"""\
iso_week: "{iso_week}"
sessions:
  - id: {session_id}
    day: wed
    sport: {sport}
    title: Easy Run
    purpose: easy aerobic run
    prescription:
      description: easy run, quiet feet
      general_info:
        title: Easy Run
        purpose: easy aerobic run
        workout_type: easy
        estimated_duration_minutes: 40.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Easy run
          intent: work
          activity: run
          prescription:
            mode: time
            time_minutes: 32.0
"""


@pytest.fixture(autouse=True)
def _copenhagen_midday():
    with time_machine.travel(NOW, tick=False), use_tool_caller("chat"):
        yield


def _raw_count(athlete_id) -> int:
    with use_athlete(athlete_id), open_session() as s:
        return s.execute(select(func.count()).select_from(RawActivity)).scalar_one()


# ── BH-49: no load on a day that has not happened ───────────────────────────


def test_a_session_planned_after_today_cannot_be_ticked_and_nothing_is_written(seed_coach_db):
    """The hunt's P12, inverted: next week's Wednesday run, ticked today, is refused."""
    seed_coach_db(weeks={"2026-W43": _week("2026-W43", "s_run0000043")})
    with use_athlete_zone("Europe/Copenhagen"), use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        with pytest.raises(ManualLogError, match="2026-10-21.*after today"):
            materialize_completion(s, "s_run0000043")
    assert _raw_count(DEFAULT_ATHLETE_ID) == 0


def test_todays_session_is_still_ticked_on_its_day(seed_coach_db):
    seed_coach_db(weeks={"2026-W42": _week("2026-W42", "s_run0000042")})
    with use_athlete_zone("Europe/Copenhagen"), use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        done = materialize_completion(s, "s_run0000042")
    assert done.date == "2026-10-14"


def test_log_activity_refuses_a_day_after_the_athletes_today():
    provision_user(SUBJECT)
    with use_athlete_zone("Europe/Copenhagen"), use_subject(SUBJECT):
        with pytest.raises(ValueError, match="2026-10-15.*after today"):
            tools.log_activity("run", "Easy run", "2026-10-15", 40)
        assert tools.log_activity("run", "Easy run", "2026-10-14", 40)["date"] == "2026-10-14"


#: The run, strength and swim sessions of 2026-W42 that the boundary test ticks, captures
#: and reports on: Wednesday the 14th, Thursday the 15th and Friday the 16th.
_RUN = """\
  - id: s_run{day}0042
    day: {day}
    sport: run
    title: Easy Run
    purpose: easy aerobic run
    prescription:
      description: easy run, quiet feet
      general_info: {{title: Easy Run, purpose: easy aerobic run, workout_type: easy,
        estimated_duration_minutes: 40.0, difficulty: 3}}
      session_structure:
        - {{type: segment, name: Easy run, intent: work, activity: run,
           prescription: {{mode: time, time_minutes: 32.0}}}}
"""
_STRENGTH = """\
  - id: s_str{day}0042
    day: {day}
    sport: strength
    title: Lower Strength
    purpose: test
    export_to_garmin: false
    prescription:
      description: Lower body strength
      general_info: {{title: Lower Strength, workout_type: strength, estimated_duration_minutes: 60.0,
        purpose: test, equipment_needed: [], difficulty: 5}}
      blocks:
        - block_type: main
          title: Main lift
          format: {{kind: straight_sets}}
          items:
            - type: exercise
              title: Back squat
              program_exercise_id: back-squat
              prescription_id: lower-a-squat
              priority: must_do
              dose: {{mode: reps, sets: 1, reps: {{min: 5, max: 5}}, side: bilateral}}
              load_prescription: {{mode: kg, min: 80, max: 85}}
              effort_target: {{mode: rir, min: 2, max: 2}}
"""
_SWIM = """\
  - id: s_swm{day}0042
    day: {day}
    sport: swim
    title: CSS sets
    purpose: aerobic sets
    export_to_garmin: false
    prescription:
      description: aerobic swim
      general_info: {{title: CSS sets, purpose: aerobic, workout_type: aerobic_endurance,
        estimated_duration_minutes: 40.0, estimated_distance_meters: 1200.0, pool_length: "25m", difficulty: 4}}
      session_structure:
        - {{type: segment, name: Main, intent: work, activity: swim,
           prescription: {{mode: distance, distance_meters: 1200.0}}, targets: {{rpe: {{min: 3, max: 4}}}}}}
"""


def _boundary_week() -> str:
    sessions = [template.format(day=day) for day in ("wed", "thu", "fri") for template in (_RUN, _SWIM)]
    sessions += [_STRENGTH.format(day=day) for day in ("thu", "fri")]
    return 'iso_week: "2026-W42"\nsessions:\n' + "".join(sessions)


def _swim_report():
    from traen.schemas.swim_report import SwimReport, SwimSet

    return SwimReport(
        text="12x100 on 2:15", total_minutes=27, pool_length_m=25, css_seconds_per_100m=100.0, confirmed=True,
        sets=[SwimSet(order=1, label="12x100 on 2:15", intent="work", reps=12, rep_distance_m=100, rep_seconds=120,
                      send_off_seconds=135, stated=["rep_distance_m", "rep_seconds", "send_off_seconds"])],
    )


@pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)
@pytest.mark.parametrize("zone, clock, today", [
    # Each side of the athlete's midnight, east and west of UTC. At 23:30 in New York the UTC
    # date — the server's — is already the 15th; at 00:30 in Copenhagen it is still the 14th.
    ("Europe/Copenhagen", dt.datetime(2026, 10, 15, 0, 30), "thu"),
    ("Europe/Copenhagen", dt.datetime(2026, 10, 14, 23, 30), "wed"),
    ("America/New_York", dt.datetime(2026, 10, 15, 0, 30), "thu"),
    ("America/New_York", dt.datetime(2026, 10, 14, 23, 30), "wed"),
])
def test_every_entry_path_takes_today_and_refuses_tomorrow_on_the_athletes_clock(seed_coach_db, zone, clock, today):
    """BH-49 at the boundary: the tick, both captures, the swim-report gate (before a parse is
    bought) and ``log_activity`` all take the athlete's today and refuse the day after it."""
    from traen.interactions.swim_jobs import SessionRefusedError, planned_swim_date
    from traen.schemas.strength import StrengthCompletionLog

    tomorrow = {"wed": "thu", "thu": "fri"}[today]
    today_date = {"wed": "2026-10-14", "thu": "2026-10-15"}[today]
    tomorrow_date = {"thu": "2026-10-15", "fri": "2026-10-16"}[tomorrow]
    seed_coach_db(weeks={"2026-W42": _boundary_week()})
    provision_user(SUBJECT, athlete_id=DEFAULT_ATHLETE_ID)
    with time_machine.travel(clock.replace(tzinfo=ZoneInfo(zone)), tick=False), use_athlete_zone(zone):
        with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
            assert materialize_completion(s, f"s_run{today}0042").date == today_date
            with pytest.raises(ManualLogError, match=f"{tomorrow_date}.*after today"):
                materialize_completion(s, f"s_run{tomorrow}0042")
            with pytest.raises(ManualLogError, match="after today"):
                materialize_completion(s, f"s_str{tomorrow}0042", strength=StrengthCompletionLog())
            with pytest.raises(ManualLogError, match="after today"):
                materialize_completion(s, f"s_swm{tomorrow}0042", swim_report=_swim_report())
            assert planned_swim_date(f"s_swm{today}0042").isoformat() == today_date
            with pytest.raises(SessionRefusedError, match=f"{tomorrow_date}.*after today"):
                planned_swim_date(f"s_swm{tomorrow}0042")
        with use_subject(SUBJECT):
            # A ride: the tick above already holds today's run, and the duplicate guard is not on trial.
            assert tools.log_activity("bike", "Night ride", today_date, 30)["date"] == today_date
            with pytest.raises(ValueError, match="after today"):
                tools.log_activity("bike", "Night ride", tomorrow_date, 30)
    # One tick and one log, both on the athlete's today; nothing booked on the day after it.
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        dates = sorted(row["date"] for row in s.execute(select(RawActivity.raw_data)).scalars())
    assert dates == [today_date, today_date]


@pytest.mark.parametrize("zone, accepted", [("Europe/Copenhagen", True), ("America/New_York", False)])
def test_the_future_is_the_athletes_calendar(zone, accepted):
    """At 01:00 on the 15th in Copenhagen it is still the 14th in New York: the 15th has
    happened for one athlete and not for the other."""
    provision_user(SUBJECT)
    late = dt.datetime(2026, 10, 15, 1, 0, tzinfo=CPH)
    with time_machine.travel(late, tick=False), use_athlete_zone(zone), use_subject(SUBJECT):
        if accepted:
            assert tools.log_activity("run", "Night run", "2026-10-15", 30)["date"] == "2026-10-15"
        else:
            with pytest.raises(ValueError, match="after today"):
                tools.log_activity("run", "Night run", "2026-10-15", 30)


def test_log_activity_freezes_the_athletes_stored_zone_not_the_servers():
    """Found in passing (WP8): the tool built its log outside the athlete's scope, so the zone it
    froze on the row (the one its date and start time are read in on every transform) was the
    server's. A New York athlete's 07:00 run is 07:00 in New York: 11:00 UTC, not 05:00."""
    aid = provision_user(SUBJECT)
    with open_session() as s:
        s.get(Athlete, aid).timezone = "America/New_York"
    with use_subject(SUBJECT):
        tools.log_activity("run", "Morning run", "2026-10-13", 40, start_time="07:00")
    with use_athlete(aid), open_session() as s:
        payload = s.execute(select(RawActivity.raw_data)).scalar_one()
        started = s.execute(select(ActivityResult.started_at)).scalar_one()
    assert payload["timezone"] == "America/New_York"
    assert started == dt.datetime(2026, 10, 13, 11, 0)  # naive UTC, as the column reads back


# ── BH-82, BH-83: the echo speaks the columns' words ────────────────────────


def test_log_activity_echoes_the_columns_basis_and_the_durable_session_id(seed_coach_db):
    seed_coach_db(weeks={"2026-W42": _week("2026-W42", "s_run0000042")})
    provision_user(SUBJECT, athlete_id=DEFAULT_ATHLETE_ID)
    with use_athlete_zone("Europe/Copenhagen"), use_subject(SUBJECT):
        logged = tools.log_activity("run", "Easy run", "2026-10-14", 40)
        rated = tools.log_activity("run", "Shakeout", "2026-10-13", 20, rpe=3)
        detail = tools.activity_detail(logged["activity_key"])
        rated_detail = tools.activity_detail(rated["activity_key"])
    assert logged["load_basis"] == detail["load_basis"] == "duration"
    assert rated["load_basis"] == rated_detail["load_basis"] == "rpe"
    assert logged["session_id"] == "s_run0000042"  # the durable id, not the positional match id
    assert "planned_session_id" not in logged
    assert "session_id" not in rated  # unplanned: nothing to name


def test_the_completion_tick_echoes_the_same_words(seed_coach_db):
    seed_coach_db(weeks={"2026-W42": _week("2026-W42", "s_run0000042")})
    with use_athlete_zone("Europe/Copenhagen"), use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        done = materialize_completion(s, "s_run0000042")
    assert (done.load_basis, done.session_id) == ("planned", "s_run0000042")
