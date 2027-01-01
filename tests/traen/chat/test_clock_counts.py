"""What the clock line says changed in traen since the athlete's previous message (``traen.chat.clock``).

Everything others changed is counted, each activity once, and nothing this coach did itself; with nothing
counted the line names what it counts, and a count that could not be read is named. Each change is made by its
real writer: the function behind the dashboard's route, the device sync's write path, or a published tool
called as the plugin's Claude (``mcp``) or as this coach (``coach``). Invented content only.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from contextlib import contextmanager

import pytest
from sqlalchemy import event, func, select, update
from sqlalchemy.engine import Engine
from structlog.testing import capture_logs

from tests.traen.activity_fixtures import garmin_listing, sync_listing
from tests.traen.app.plan_tool_calls import NOTE, item, run_yaml
from tests.traen.chat.conftest import SUBJECT
from tests.traen.mcp_calls import mcp_result
from tests.traen.plan_seed import seed_week
from traen.chat.clock import clock_line
from traen.coach.items.entry_edit import add_entry
from traen.coach.items.goal_edit import add_goal, change_goal
from traen.coach.items.schedule_edit import SCHEDULE
from traen.db.coach_models import PlanRevision
from traen.db.context import use_athlete
from traen.db.interactions_models import AthleteInput
from traen.db.models import RawActivity
from traen.db.session import get_engine, open_session
from traen.interactions import store
from traen.interactions.completion import complete_session
from traen.interactions.input_log import APP, INPUT_SLACK
from traen.interactions.session_report_write import put_session_report
from traen.schemas.goal_edits import GoalChanges, NewGoal
from traen.schemas.schedule_edits import ScheduleEntry
from traen.schemas.session_report import SessionReportPatch
from traen.schemas.strength import StrengthCompletionLog
from traen.sync.manual import remove_completion
from traen.timezone import athlete_today

pytestmark = pytest.mark.fail_closed

UTC = dt.timezone.utc
RUN, LIFT = "s_clockrun01", "s_clocklft01"
THEIRS = "change of a goal or their week by the athlete"
NOTHING = (f"Since then in traen: no new activity, plan change by others, {THEIRS}, check-in answer, session comment "
           "or session report.")
IN_THE_APP = "ticked, logged or taken back in the app"
#: One set of the lift, as the dashboard's strength form sends it.
SET = {"block_index": 0, "item_index": 0, "set_index": 1, "title": "Back squat", "program_exercise_id": "back-squat",
       "prescription_id": "lift-a-squat", "mode": "reps", "actual_reps": 5, "actual_load": 82.5, "load_unit": "kg",
       "load_semantics": "external", "side": "bilateral", "status": "done"}


def _said(athlete, *, previous: dt.timedelta = dt.timedelta(hours=-3)) -> str:
    """What the line says after the gap, the previous message sent ``previous`` from now, in the form the
    store hands its instant back (naive UTC)."""
    since = (dt.datetime.now(UTC) + previous).replace(tzinfo=None)
    with use_athlete(athlete), open_session() as s:
        line = clock_line(s, now=since + dt.timedelta(hours=3), zone=UTC, zone_name="UTC", previous=since)
    opening, _, said = line.partition(" 3 h ago. ")
    assert opening.startswith("Now: ") and said, line
    return said


def _call(name: str, args: dict, *, caller: str) -> dict:
    result = mcp_result(SUBJECT, name, args, caller=caller)
    assert not result.is_error, result.output
    return json.loads(result.output)


@pytest.fixture
def planned(athlete):
    """An easy run of 40 minutes and a lift for today, planned yesterday."""
    with use_athlete(athlete):
        year, week, weekday = athlete_today().isocalendar()
        day = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[weekday - 1]
        seed_week(
            f'iso_week: "{year}-W{week:02d}"\nsessions:\n'
            f"  - id: {RUN}\n    day: {day}\n    sport: run\n    title: Easy run\n    purpose: easy aerobic run\n"
            "    prescription:\n      description: easy\n      general_info:\n        title: Easy run\n"
            "        purpose: easy aerobic run\n        workout_type: easy\n"
            "        estimated_duration_minutes: 40.0\n        difficulty: 3\n      session_structure:\n"
            "        - type: segment\n          name: Easy\n          intent: work\n          activity: run\n"
            "          prescription: {mode: time, time_minutes: 40.0}\n"
            f"  - id: {LIFT}\n    day: {day}\n    sport: strength\n    title: Made-up lift\n    purpose: test\n"
            "    prescription:\n      description: made-up lift\n      general_info:\n        title: Made-up lift\n"
            "        purpose: test\n        workout_type: lower\n        estimated_duration_minutes: 30.0\n"
            "        equipment_needed: [barbell]\n        difficulty: 5\n      blocks:\n"
            "        - block_type: main\n          title: Main lift\n          format: {kind: straight_sets}\n"
            "          items:\n            - type: exercise\n              title: Back squat\n"
            "              program_exercise_id: back-squat\n              prescription_id: lift-a-squat\n"
            "              priority: must_do\n"
            "              dose: {mode: reps, sets: 1, reps: {min: 5, max: 6}, side: bilateral}\n"
            "              load_prescription: {mode: kg, min: 80, max: 85}\n"
            "              effort_target: {mode: rir, min: 2, max: 2}\n"
        )
        with open_session() as s:
            s.execute(update(PlanRevision).values(ts=(dt.datetime.now(UTC) - dt.timedelta(days=1)).isoformat()))
    return athlete


def _recorded(athlete, activity_id: int, type_key: str = "running", *, minutes: int = 40) -> str:
    """An activity the watch recorded today, synced: its key."""
    with use_athlete(athlete):
        today = athlete_today()
    return sync_listing(athlete, garmin_listing(
        activity_id, f"{today} 12:00:00", type_key=type_key, seconds=minutes * 60.0, name="Made-up activity",
        distance_m=minutes * 180.0, avg_hr=140.0))


def _logged_by_the_plugin(athlete, sport: str, minutes: int) -> str:
    with use_athlete(athlete):
        today = athlete_today().isoformat()
    return _call("log_activity", {"sport": sport, "title": "Made-up session", "date": today,
                                  "duration_minutes": minutes}, caller="mcp")["activity_key"]


def _report_in_the_app(athlete, key: str, **words) -> None:
    with use_athlete(athlete), open_session() as s:
        put_session_report(s, key, SessionReportPatch(**words), source=APP)


def test_a_session_comment_after_the_previous_message_is_counted(athlete):
    for said in ("1 session comment", "2 session comments"):
        with use_athlete(athlete), open_session() as s:
            store.add_comment(s, RUN, "made-up comment")
        assert _said(athlete) == f"Since then in traen: {said}."
    assert _said(athlete, previous=dt.timedelta(minutes=5)) == NOTHING  # both came before that message


def test_what_was_written_just_before_the_previous_message_is_counted_again_rather_than_missed(athlete):
    """It may have been stored only after that message's line was read: the counting starts a little before it."""
    with use_athlete(athlete), open_session() as s:
        store.add_comment(s, RUN, "made-up comment")
    assert _said(athlete, previous=INPUT_SLACK / 2) == "Since then in traen: 1 session comment."
    assert _said(athlete, previous=INPUT_SLACK * 3) == NOTHING


@pytest.mark.parametrize("caller, said", [
    ("mcp", "Since then in traen: 1 activity received, 2 plan changes by others, 1 check-in answer, "
            "1 session report."),
    ("coach", NOTHING),
])
def test_what_the_plugins_claude_did_is_news_and_what_this_coach_did_itself_is_not(planned, caller, said):
    with use_athlete(planned):
        today = athlete_today()
    question = _call("create_check_in", {"prompt": "Made-up knee score 0-10?", "kind": "scale_0_10",
                                         "active_to": (today + dt.timedelta(days=7)).isoformat()}, caller="mcp")
    session = {"session_yaml": run_yaml(today.isoformat(), title="Second run"), "base_revision": "new"}
    _call("put_plan_items", {"items": [item(NOTE)], "reason": "made-up reason"}, caller=caller)
    _call("put_sessions", {"items": [session], "reason": "made-up reason"}, caller=caller)
    _call("answer_check_in", {"question_id": question["id"], "value": "4"}, caller=caller)
    logged = _call("log_activity", {"sport": "bike", "title": "Made-up spin", "date": today.isoformat(),
                                    "duration_minutes": 30}, caller=caller)
    _call("record_session_report", {"activity_key": logged["activity_key"], "report": {"feel": 4}}, caller=caller)
    assert _said(planned) == said


def test_what_the_athlete_changed_in_the_app_is_said_as_theirs_and_never_as_another_coachs(athlete):
    """Told of "a plan change by others", a coach looks for another coach's; this one is the athlete's own word."""
    with use_athlete(athlete):
        race_day = (athlete_today() + dt.timedelta(days=200)).isoformat()
        goal_id = add_goal(get_engine(), NewGoal(title="Made-up race", on=race_day, priority="A"), author=APP)
    assert _said(athlete) == f"Since then in traen: 1 {THEIRS} in the app."
    with use_athlete(athlete):
        change_goal(get_engine(), goal_id, GoalChanges(revision=1, target_time_s=5_700), author=APP)
        add_entry(get_engine(), SCHEDULE, ScheduleEntry(schedule_type="time", day_minutes={"mon": 50}), author=APP)
    _call("put_plan_items", {"items": [item(NOTE)], "reason": "made-up reason"}, caller="mcp")
    assert _said(athlete) == ("Since then in traen: 1 plan change by others, 3 changes of a goal or their week by the "
                              "athlete in the app.")
    assert _said(athlete, previous=dt.timedelta(minutes=5)) == NOTHING


def test_a_tick_is_counted_as_the_apps_alone_and_so_is_taking_it_back(planned):
    with use_athlete(planned), open_session() as s:
        complete_session(s, RUN, strength=None)
    assert _said(planned) == f"Since then in traen: 1 activity {IN_THE_APP}."
    with use_athlete(planned), open_session() as s:  # ticked before the previous message, taken back after it
        s.execute(update(AthleteInput).values(at=dt.datetime.now(UTC) - dt.timedelta(days=1)))
        remove_completion(s, RUN)
    assert _said(planned) == f"Since then in traen: 1 activity {IN_THE_APP}."


def test_an_activity_ticked_in_the_app_and_then_recorded_is_counted_once(planned):
    with use_athlete(planned), open_session() as s:
        complete_session(s, RUN, strength=None)
    recording = _recorded(planned, 9_000_001)
    with use_athlete(planned), open_session() as s:  # the recording took the tick's place
        assert s.execute(select(RawActivity.superseded_by).where(RawActivity.provider == "manual")).scalars().all() == [
            recording]
    assert _said(planned) == f"Since then in traen: 1 activity {IN_THE_APP}."
    _recorded(planned, 9_000_002, "road_biking")  # another activity, which nobody ticked
    assert _said(planned) == f"Since then in traen: 1 activity received, 1 activity {IN_THE_APP}."


def test_an_activity_the_plugin_logged_is_received_once_and_the_apps_once_the_athlete_changed_it(planned):
    _logged_by_the_plugin(planned, "run", 40)
    _recorded(planned, 9_000_003)  # the recording took the self-report's place: one run, not two
    _logged_by_the_plugin(planned, "strength", 30)
    assert _said(planned) == "Since then in traen: 2 activities received."
    with use_athlete(planned), open_session() as s:  # the strength form, saved on the lift the plugin logged
        complete_session(s, LIFT, strength=StrengthCompletionLog(sets=[SET]))
    assert _said(planned) == f"Since then in traen: 1 activity received, 1 activity {IN_THE_APP}."


def test_a_session_report_is_news_while_its_latest_writer_is_not_this_coach(athlete):
    key = _recorded(athlete, 9_000_004)
    _report_in_the_app(athlete, key, session_rpe=6)
    assert _said(athlete) == "Since then in traen: 1 activity received, 1 session report."
    _call("record_session_report", {"activity_key": key, "report": {"feel": 4}}, caller="coach")
    assert _said(athlete) == "Since then in traen: 1 activity received."
    _call("record_session_report", {"activity_key": key, "report": {"feel": 3}}, caller="mcp")
    assert _said(athlete) == "Since then in traen: 1 activity received, 1 session report."


def test_the_report_of_an_activity_taken_back_is_not_counted(planned):
    with use_athlete(planned), open_session() as s:
        ticked = complete_session(s, RUN, strength=None)
    _report_in_the_app(planned, ticked.activity_key, session_rpe=6)
    assert _said(planned) == f"Since then in traen: 1 activity {IN_THE_APP}, 1 session report."
    with use_athlete(planned), open_session() as s:
        remove_completion(s, RUN)
    assert _said(planned) == f"Since then in traen: 1 activity {IN_THE_APP}."


@contextmanager
def _unreadable(*tables: str):
    """Postgres refuses every read of ``tables``: the statement reaches it naming one that does not exist."""

    def misnamed(_conn, _cursor, statement, parameters, _context, _executemany):
        for table in tables:
            statement = re.sub(rf"\bFROM {table}\b", f"FROM no_such_{table}", statement)
        return statement, parameters

    event.listen(Engine, "before_cursor_execute", misnamed, retval=True)
    try:
        yield
    finally:
        event.remove(Engine, "before_cursor_execute", misnamed)


@pytest.mark.parametrize("tables, said", [
    (("session_comments", "session_reports"),
     f"Since then in traen: no new activity, plan change by others, {THEIRS} or check-in answer. Not read: session "
     "comments, session reports."),
    (("raw_activities",),  # one of the two reads behind "activity" failed: "no new activity" cannot be said
     f"Since then in traen: no new plan change by others, {THEIRS}, check-in answer, session comment or session "
     "report. Not read: activities received."),
    (("plan_item_revisions",),  # the sessions' trail alone is not the plan's changes
     "Since then in traen: no new activity, check-in answer, session comment or session report. "
     "Not read: plan changes by others, changes of a goal or their week by the athlete in the app."),
    (("raw_activities", "athlete_inputs", "plan_revisions", "plan_item_revisions", "answers", "session_comments",
      "session_reports"),
     f"Not read: activities received, activities {IN_THE_APP}, plan changes by others, changes of a goal or their "
     "week by the athlete in the app, check-in answers, session comments, session reports."),
])
def test_a_count_that_could_not_be_read_is_named_and_never_reads_as_none(athlete, tables, said):
    with _unreadable(*tables):
        assert _said(athlete) == said


def test_a_count_that_could_not_be_read_leaves_the_others_and_logs_the_exceptions_type_alone(athlete):
    with use_athlete(athlete), open_session() as s:
        store.add_comment(s, RUN, "made-up comment")
    with _unreadable("answers"), capture_logs() as logs:
        assert _said(athlete) == "Since then in traen: 1 session comment. Not read: check-in answers."
    assert logs == [{"event": "coach_clock_count_failed", "error_type": "ProgrammingError", "log_level": "warning"}]


def test_a_count_postgres_refused_does_not_lose_the_message_it_is_written_with(athlete):
    """The line is written in the message's own transaction: each read has its savepoint."""
    now = dt.datetime.now(UTC)
    with use_athlete(athlete), open_session() as s, _unreadable("raw_activities"):
        store.add_comment(s, RUN, "made-up comment")
        clock_line(s, now=now, zone=UTC, zone_name="UTC", previous=now - dt.timedelta(hours=3))
        s.commit()
        assert s.execute(select(func.count()).select_from(AthleteInput)).scalar_one() == 1
