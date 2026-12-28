"""The brief token's input mark (review item 2, WORKLOG D200): the athlete's new input stales it.

An answer, a comment, a session report, a tick or a strength capture re-saved on a ticked session
that the athlete makes in the app between ``plan_brief`` and a plan write makes both writes
``STALE_BRIEF``, in one sentence naming ``list_interactions`` and ``recent_activities``, and writes
nothing; a new brief writes again. What the athlete's Claude records itself through a tool does not move the
mark, and neither does a session write. Part 1 of the next brief counts the athlete's input since the
previous one, by kind, and leaves Claude's out; the plugin's Claude and the app's coach each count from
their own previous brief. Driven as the athlete's Claude calls the tools (``/mcp``'s handler) and as the
dashboard calls its routes. Invented text only.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re

import pytest
from sqlalchemy import update
from structlog.testing import capture_logs

from tests.traen.app.plan_tool_calls import (
    NOTE,
    SUBJECT,
    brief,
    item,
    ok,
    provision_two,
    recorded,
    refused,
    session_item,
    state,
)
from tests.traen.mcp_calls import mcp_result
from tests.traen.plan_seed import seed_week
from traen.app.tools.plan_gate import RETRY_WITH_TOKEN
from traen.db.coach_models import PlanRevision
from traen.db.context import use_athlete
from traen.db.interactions_models import AthleteInput
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.db.tool_call_models import ToolCall
from traen.interactions.input_log import ATHLETE_WROTE, NEWS_LINE_MAX, NEWS_SHOWN, input_mark
from traen.timezone import athlete_today

GATED = ("put_sessions", "put_plan_items")
TICKED, OPEN, LIFT = "s_marktick01", "s_marktick02", "s_marklift01"
#: A made-up marker that must reach the athlete's Claude in the refusal and never a log.
SECRET = "Quokka-Zebra-0703"


def _session(sid: str, day: str, title: str) -> str:
    return (f"  - id: {sid}\n    day: {day}\n    sport: run\n    title: {title}\n    purpose: easy aerobic run\n"
            "    prescription:\n      description: easy\n      general_info:\n"
            f"        title: {title}\n        purpose: easy aerobic run\n        workout_type: easy\n"
            "        estimated_duration_minutes: 40.0\n        difficulty: 3\n      session_structure:\n"
            "        - type: segment\n          name: Easy\n          intent: work\n          activity: run\n"
            "          prescription: {mode: time, time_minutes: 32.0}\n")


def _lift(sid: str, day: str) -> str:
    return (f"  - id: {sid}\n    day: {day}\n    sport: strength\n    title: Made-up lift\n    purpose: test\n"
            "    prescription:\n      description: made-up lift\n"
            "      general_info:\n        title: Made-up lift\n        purpose: test\n        workout_type: lower\n"
            "        estimated_duration_minutes: 10.0\n        equipment_needed: [barbell]\n        difficulty: 5\n"
            "      blocks:\n        - block_type: main\n          title: Main lift\n"
            "          format: {kind: straight_sets}\n          items:\n            - type: exercise\n"
            "              title: Back squat\n              program_exercise_id: back-squat\n"
            "              prescription_id: lift-a-squat\n              priority: must_do\n"
            "              dose: {mode: reps, sets: 1, reps: {min: 5, max: 6}, side: bilateral}\n"
            "              load_prescription: {mode: kg, min: 80, max: 85}\n"
            "              effort_target: {mode: rir, min: 2, max: 2}\n")


#: One set of the lift, as the dashboard's strength form sends it.
SET = {"block_index": 0, "item_index": 0, "set_index": 1, "title": "Back squat", "program_exercise_id": "back-squat",
       "prescription_id": "lift-a-squat", "mode": "reps", "actual_reps": 5, "actual_load": 82.5, "load_unit": "kg",
       "load_semantics": "external", "side": "bilateral", "status": "done"}


def _capture(app, load: float = 82.5):
    """The strength form saved on the lift the fixture already ticked: an upgrade of that completion."""
    return app["client"].put(f"/api/sessions/{LIFT}/completion",
                             json={"completed": True, "strength": {"sets": [{**SET, "actual_load": load}]}})


@pytest.fixture
def app(client, monkeypatch):
    """The athlete signed in to the dashboard, two runs and a lift planned today (one run and the lift
    already ticked done, so there is an activity to report on and a completion to upgrade) and a
    check-in asked today."""
    provision_two()
    aid = provision_user(SUBJECT)
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    with use_athlete(aid):
        today = athlete_today()
    year, week, weekday = today.isocalendar()
    day = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[weekday - 1]
    with use_athlete(aid):
        seed_week(f'iso_week: "{year}-W{week:02d}"\nsessions:\n' + _session(TICKED, day, "Easy run")
                  + _session(OPEN, day, "Second run") + _lift(LIFT, day))
    ticked = client.put(f"/api/sessions/{TICKED}/completion", json={"completed": True})
    assert ticked.status_code == 200, ticked.text
    lifted = client.put(f"/api/sessions/{LIFT}/completion", json={"completed": True})
    assert lifted.status_code == 200, lifted.text
    question = ok("create_check_in", {"prompt": "Made-up knee score 0-10?", "kind": "scale_0_10",
                                      "active_to": (today + dt.timedelta(days=7)).isoformat()})
    return {"client": client, "aid": aid, "question": question["id"],
            "activity": ticked.json()["activity"]["activity_key"], "today": today}


def _mark(app) -> int:
    with use_athlete(app["aid"]), open_session() as s:
        return input_mark(s)


ATHLETE_INPUT = {
    "answer": lambda app: app["client"].post(f"/api/questions/{app['question']}/answers", json={"value": "3"}),
    "comment": lambda app: app["client"].post(f"/api/sessions/{OPEN}/comments", json={"body": "made-up comment"}),
    "report": lambda app: app["client"].put(f"/api/activities/{app['activity']}/report", json={"session_rpe": 6}),
    "tick": lambda app: app["client"].put(f"/api/sessions/{OPEN}/completion", json={"completed": True}),
    "untick": lambda app: app["client"].put(f"/api/sessions/{TICKED}/completion", json={"completed": False}),
    "capture": _capture,
}


def _write(name: str, token: str) -> dict:
    items = [session_item()] if name == "put_sessions" else [item(NOTE)]
    return {"items": items, "brief": token, "reason": "made-up reason"}


def _news(text: str) -> list[str]:
    """The input a refusal lists: the lines between its opening and its token."""
    assert text.startswith(f"ERROR: STALE_BRIEF: {ATHLETE_WROTE}:\n"), text
    return text.split("\n")[1:text.split("\n").index(next(line for line in text.split("\n")
                                                             if line.startswith("brief_token: ")))]


def _token(text: str) -> str:
    (line,) = [line for line in text.split("\n") if line.startswith("brief_token: ")]
    return line.removeprefix("brief_token: ")


#: How each kind's line opens.
OPENS = {"answer": "answer ", "comment": f"comment on {OPEN} at ", "report": f"report on {TICKED} at ",
         "tick": "activity man_", "untick": "activity man_", "capture": "activity man_"}


@pytest.mark.parametrize("kind", list(ATHLETE_INPUT))
def test_the_athletes_input_makes_both_writes_stale_and_hands_out_a_token_for_one_retry(app, kind):
    token = brief()
    before = _mark(app)
    answered = ATHLETE_INPUT[kind](app)
    assert answered.status_code in (200, 201), answered.text
    assert _mark(app) == before + 1
    stored = state()
    retry = {}
    for name in GATED:
        text = refused(name, _write(name, token))
        assert "list_interactions and recent_activities read it" in ATHLETE_WROTE
        (line,) = _news(text)
        assert line.startswith(OPENS[kind]) and len(line) <= NEWS_LINE_MAX, line
        assert text.endswith(f"\n{RETRY_WITH_TOKEN}") and "plan_brief()" not in text
        retry[name] = _token(text)
    assert state() == stored
    # One informed retry, no brief re-read: the token signs the marks the refused write read.
    assert ok("put_sessions", _write("put_sessions", retry["put_sessions"]))["changed"]
    assert ok("put_plan_items", _write("put_plan_items", retry["put_plan_items"]))["write_id"]


def test_an_answer_is_listed_with_its_question_and_value_and_the_retry_writes(app):
    token = brief()
    app["client"].post(f"/api/questions/{app['question']}/answers", json={"value": "3"})
    text = refused("put_plan_items", _write("put_plan_items", token))
    (line,) = _news(text)
    assert re.fullmatch(rf"answer {app['question']} at \d{{4}}-\d\d-\d\d \d\d:\d\d, for {app['today']}: 3", line), line
    assert ok("put_plan_items", _write("put_plan_items", _token(text)))["write_id"]


def test_the_news_is_picked_by_how_far_the_mark_moved_not_by_when(app):
    """An input the token's mark missed is listed even when it is stamped well before the token was
    signed (a brief that took long to build after reading the mark), and the fixture's inputs, made
    moments before the brief and counted by its mark, are not."""
    now = dt.datetime.now(dt.UTC)
    with use_athlete(app["aid"]), open_session() as s:
        s.execute(update(AthleteInput).values(at=now - dt.timedelta(hours=2)))
    token = brief()
    app["client"].post(f"/api/sessions/{OPEN}/comments", json={"body": "made-up late comment"})
    with use_athlete(app["aid"]), open_session() as s:
        s.execute(update(AthleteInput).where(AthleteInput.at > now - dt.timedelta(hours=1))
                  .values(at=now - dt.timedelta(hours=1)))
    (line,) = _news(refused("put_sessions", _write("put_sessions", token)))
    assert line.startswith(OPENS["comment"]) and line.endswith("made-up late comment"), line


def test_an_item_write_between_brief_and_write_hands_out_no_token(app):
    token = brief()
    ok("put_plan_items", _write("put_plan_items", brief()))
    app["client"].post(f"/api/sessions/{OPEN}/comments", json={"body": "made-up comment"})
    for name in GATED:
        text = refused(name, _write(name, token))
        assert text.startswith("ERROR: STALE_BRIEF: ") and "items changed since the brief was built" in text, text
        assert "brief_token: " not in text and "made-up comment" not in text and "plan_brief()" in text


def test_more_than_ten_inputs_list_the_ten_oldest_and_count_the_rest(app):
    token = brief()
    for n in range(12):
        app["client"].post(f"/api/sessions/{OPEN}/comments", json={"body": f"made-up comment {n:02d}"})
    news = _news(refused("put_sessions", _write("put_sessions", token)))
    assert len(news) == NEWS_SHOWN + 1 and news[-1] == "+2 more"
    assert [line.rsplit(" ", 1)[1] for line in news[:NEWS_SHOWN]] == [f"{n:02d}" for n in range(NEWS_SHOWN)]


def test_a_long_text_is_cut_short(app):
    token = brief()
    app["client"].post(f"/api/sessions/{OPEN}/comments", json={"body": "made-up words that run on " * 20})
    (line,) = _news(refused("put_sessions", _write("put_sessions", token)))
    assert len(line) == NEWS_LINE_MAX and line.endswith("…") and line.startswith(OPENS["comment"])


def test_the_refusal_with_the_athletes_words_is_never_logged(app, caplog):
    token = brief()
    app["client"].post(f"/api/sessions/{OPEN}/comments", json={"body": f"made-up {SECRET}"})
    caplog.set_level(logging.DEBUG)
    with capture_logs() as logs:
        texts = [refused(name, _write(name, token)) for name in GATED]
    assert all(SECRET in text for text in texts)
    fresh = [_token(text) for text in texts]
    assert {entry.get("code") for entry in logs if entry["event"] == "plan_tool_refused"} == {"STALE_BRIEF"}
    for secret in (SECRET, *fresh):
        assert secret not in repr(logs) and secret not in caplog.text
    assert [row.refusal_code for row in recorded("put_sessions")][-1] == "STALE_BRIEF"


def test_the_same_answer_again_or_an_unchanged_report_is_no_new_input(app):
    app["client"].post(f"/api/questions/{app['question']}/answers", json={"value": "3"})
    app["client"].put(f"/api/activities/{app['activity']}/report", json={"session_rpe": 6})
    assert _capture(app).status_code == 200
    token, before = brief(), _mark(app)
    assert app["client"].post(f"/api/questions/{app['question']}/answers", json={"value": "3"}).status_code == 201
    assert app["client"].put(f"/api/activities/{app['activity']}/report", json={"session_rpe": 6}).status_code == 200
    assert _capture(app).status_code == 200  # the same sets again: the completion's log is unchanged
    assert _mark(app) == before
    assert ok("put_sessions", _write("put_sessions", token))["changed"]


def test_what_claude_records_itself_leaves_the_token_good(app):
    token, before = brief(), _mark(app)
    assert ok("answer_check_in", {"question_id": app["question"], "value": "4"})["changed"]
    assert ok("record_session_report", {"activity_key": app["activity"], "report": {"session_rpe": 7}})["recorded"]
    logged = ok("log_activity", {"sport": "bike", "title": "Made-up spin", "date": app["today"].isoformat(),
                                 "duration_minutes": 30, "rpe": 4})
    assert ok("record_session_report", {"activity_key": logged["activity_key"], "report": {"feel": 4}})["recorded"]
    assert _mark(app) == before
    assert ok("put_sessions", _write("put_sessions", token))["changed"]
    assert ok("put_plan_items", _write("put_plan_items", token))["write_id"]


def test_a_session_write_moves_no_mark_and_the_item_writes_token_keeps_the_one_it_compared(app):
    token = brief()
    assert ok("put_sessions", _write("put_sessions", token))["changed"]
    out = ok("put_plan_items", _write("put_plan_items", token))
    app["client"].post(f"/api/sessions/{OPEN}/comments", json={"body": "made-up comment"})
    # The fresh token signs the mark the write compared, so input after it is still news to it.
    assert refused("put_sessions", _write("put_sessions", out["brief_token"])).startswith(
        f"ERROR: STALE_BRIEF: {ATHLETE_WROTE}")


def test_part_one_counts_the_athletes_input_since_the_previous_brief_and_not_claudes(app):
    client = app["client"]
    assert "previous plan_brief call through the plugin: none recorded" in ok("plan_brief", {})["brief"]
    # The fixture's ticks came well before the first brief, past the window's slack: nothing since it.
    with use_athlete(app["aid"]), open_session() as s:
        s.execute(update(AthleteInput).values(at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=1)))
    assert "athlete's input in the app since: none" in ok("plan_brief", {})["brief"].split("\n\n")[0]
    client.post(f"/api/questions/{app['question']}/answers", json={"value": "2"})
    client.post(f"/api/questions/{app['question']}/answers", json={"value": "5"})  # the same day, changed
    client.post(f"/api/sessions/{OPEN}/comments", json={"body": "made-up comment"})
    client.post(f"/api/sessions/{OPEN}/comments", json={"body": "another made-up comment"})
    client.put(f"/api/activities/{app['activity']}/report", json={"notes": "made-up words"})
    client.put(f"/api/sessions/{OPEN}/completion", json={"completed": True})
    ok("answer_check_in", {"question_id": app["question"], "value": "6"})
    ok("record_session_report", {"activity_key": app["activity"], "report": {"session_rpe": 5}})
    ok("log_activity", {"sport": "bike", "title": "Made-up spin", "date": app["today"].isoformat(),
                        "duration_minutes": 30})
    about = ok("plan_brief", {})["brief"].split("\n\n")[0]
    assert ("athlete's input in the app since: check-in answers 1 · session comments 2 · session reports 1 · "
            "activities ticked, logged or taken back 1 (list_interactions and recent_activities read it)") in about
    assert "made-up" not in about


def _about(caller: str) -> list[str]:
    """Part 1 of the brief ``caller`` reads, by line."""
    result = mcp_result(SUBJECT, "plan_brief", {}, caller=caller, fill_brief=False)
    assert not result.is_error, result.output
    return json.loads(result.output)["brief"].split("\n\n")[0].splitlines()


def test_a_brief_one_coach_read_hides_nothing_new_from_the_other(app):
    """The plugin's Claude and the app's coach both read briefs: each counts from its own previous one. What the
    reader that checks the weekly review reads (``traen.chat.check``) counts for neither."""
    whose = {"coach": "in the app's coach chat", "mcp": "through the plugin"}
    for caller in ("mcp", "coach"):  # the coach's first, though the plugin's Claude has just read one
        assert _about(caller)[-1] == f"previous plan_brief call {whose[caller]}: none recorded"
    now = dt.datetime.now(dt.UTC)
    with use_athlete(app["aid"]), open_session() as s:  # both read two hours ago, after the fixture's plan and ticks
        s.execute(update(ToolCall).values(called_at=now - dt.timedelta(hours=2)))
        s.execute(update(AthleteInput).values(at=now - dt.timedelta(hours=3)))
        s.execute(update(PlanRevision).values(ts=(now - dt.timedelta(hours=3)).isoformat()))
    app["client"].post(f"/api/sessions/{OPEN}/comments", json={"body": "made-up comment"})
    with use_athlete(app["aid"]), open_session() as s:
        s.execute(update(AthleteInput).where(AthleteInput.kind == "comment").values(at=now - dt.timedelta(hours=1)))
    written = mcp_result(SUBJECT, "put_plan_items", {"items": [item(NOTE)], "reason": "made-up reason"})
    assert not written.is_error, written.output
    assert _about("check")[-1] == "previous plan_brief call: none recorded"
    for caller, said in whose.items():  # the coach reads it first; it is still new to the plugin's Claude
        called, news = _about(caller)[-2:]
        assert called.startswith(f"previous plan_brief call {said}: 20") and called.endswith(" · plan writes since: 1")
        assert news.startswith("athlete's input in the app since: session comments 1 (")
    for caller in whose:  # and new to neither once it has read it
        called, news = _about(caller)[-2:]
        assert called.endswith(" · plan writes since: 0") and news == "athlete's input in the app since: none"
