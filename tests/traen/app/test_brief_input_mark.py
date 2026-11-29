"""The brief token's input mark (review item 2, WORKLOG D199): the athlete's new input stales it.

An answer, a comment, a session report or a tick the athlete makes in the app between ``plan_brief``
and a plan write makes both writes ``STALE_BRIEF``, naming ``list_interactions``, and writes nothing;
a new brief writes again. What the athlete's Claude records itself through a tool does not move the
mark, and neither does a session write. Part 1 of the next brief counts the athlete's input since the
previous one, by kind, and leaves Claude's out. Driven as the athlete's Claude calls the tools
(``/mcp``'s handler) and as the dashboard calls its routes. Invented text only.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.app.plan_tool_calls import NOTE, SUBJECT, brief, item, ok, provision_two, refused, session_item, state
from tests.traen.plan_seed import seed_week
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.interactions.input_log import input_mark
from traen.timezone import athlete_today

GATED = ("put_sessions", "put_plan_items")
TICKED, OPEN = "s_marktick01", "s_marktick02"


def _session(sid: str, day: str, title: str) -> str:
    return (f"  - id: {sid}\n    day: {day}\n    sport: run\n    title: {title}\n    purpose: easy aerobic run\n"
            "    prescription:\n      description: easy\n      general_info:\n"
            f"        title: {title}\n        purpose: easy aerobic run\n        workout_type: easy\n"
            "        estimated_duration_minutes: 40.0\n        difficulty: 3\n      session_structure:\n"
            "        - type: segment\n          name: Easy\n          intent: work\n          activity: run\n"
            "          prescription: {mode: time, time_minutes: 32.0}\n")


@pytest.fixture
def app(client, monkeypatch):
    """The athlete signed in to the dashboard, two runs planned today (one already ticked done, so it
    has an activity to report on) and a check-in asked today."""
    provision_two()
    aid = provision_user(SUBJECT)
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    with use_athlete(aid):
        today = athlete_today()
    year, week, weekday = today.isocalendar()
    day = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[weekday - 1]
    with use_athlete(aid):
        seed_week(f'iso_week: "{year}-W{week:02d}"\nsessions:\n' + _session(TICKED, day, "Easy run")
                  + _session(OPEN, day, "Second run"))
    ticked = client.put(f"/api/sessions/{TICKED}/completion", json={"completed": True})
    assert ticked.status_code == 200, ticked.text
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
}


def _write(name: str, token: str) -> dict:
    items = [session_item()] if name == "put_sessions" else [item(NOTE)]
    return {"items": items, "brief": token, "reason": "made-up reason"}


@pytest.mark.parametrize("kind", list(ATHLETE_INPUT))
def test_the_athletes_input_in_the_app_makes_both_writes_stale_and_names_list_interactions(app, kind):
    token = brief()
    before = _mark(app)
    answered = ATHLETE_INPUT[kind](app)
    assert answered.status_code in (200, 201), answered.text
    assert _mark(app) == before + 1
    stored = state()
    for name in GATED:
        text = refused(name, _write(name, token))
        assert text.startswith("ERROR: STALE_BRIEF: ") and "the athlete added input since the brief was built" in text
        assert "list_interactions" in text and "plan_brief()" in text and text.endswith("Nothing was written.")
    assert state() == stored
    fresh = brief()
    assert ok("put_sessions", _write("put_sessions", fresh))["changed"]
    assert ok("put_plan_items", _write("put_plan_items", fresh))["write_id"]


def test_the_same_answer_again_or_an_unchanged_report_is_no_new_input(app):
    app["client"].post(f"/api/questions/{app['question']}/answers", json={"value": "3"})
    app["client"].put(f"/api/activities/{app['activity']}/report", json={"session_rpe": 6})
    token, before = brief(), _mark(app)
    assert app["client"].post(f"/api/questions/{app['question']}/answers", json={"value": "3"}).status_code == 201
    assert app["client"].put(f"/api/activities/{app['activity']}/report", json={"session_rpe": 6}).status_code == 200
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
        "ERROR: STALE_BRIEF: the athlete added input")


def test_an_item_change_keeps_its_own_words(app):
    token = brief()
    ok("put_plan_items", _write("put_plan_items", brief()))
    app["client"].post(f"/api/sessions/{OPEN}/comments", json={"body": "made-up comment"})
    text = refused("put_sessions", _write("put_sessions", token))
    assert text.startswith("ERROR: STALE_BRIEF: the plan's items changed since the brief was built"), text


def test_part_one_counts_the_athletes_input_since_the_previous_brief_and_not_claudes(app):
    client = app["client"]
    assert "previous plan_brief call: none recorded" in ok("plan_brief", {})["brief"]
    # The fixture's tick came before the first brief: nothing since it.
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
