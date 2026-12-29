"""A session's key-part facts and its assessment, read on every surface that shows them (principle 18).

The facts come from one builder (``analytics.key_part``) and the assessment from one read (``coach.assessments``);
this holds the published surfaces to them on rows the real write paths made: the write's own stamp,
``week_review(detail=true)``, ``activity_detail``, the brief, Memory and the session page's live read. Two sessions
of one made-up week, read on its Friday:

- **Tuesday's intervals, stopped early**: every rep run, then home without the easy running planned after them. The
  plan's minutes say ``partial``; every rep was done, and its coach says so.
- **Wednesday's ride, only ticked**: nothing is known of its key part, on any surface.

Then the athlete comments on the run, and every surface says that a comment came in after the assessment.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
import yaml
from fastapi.testclient import TestClient

from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.mcp_calls import ToolError, mcp_call
from tests.traen.plan_seed import seed_week
from traen.app.server import build_app
from traen.coach import assessments
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import HrSource, SportType

SUBJECT = "one-meaning-assessed@example.invalid"
WEEK = "2026-W42"
#: Friday of the week, noon UTC.
CLOCK = dt.datetime(2026, 10, 16, 12, 0, tzinfo=dt.UTC)
RUN, RIDE, COMING = "s_omasmt0001", "s_omasmt0002", "s_omasmt0003"
RUN_KEY = "omasmt-run"
INTERVALS = """\
        - {type: segment, name: Warm-up, intent: warmup, activity: run, prescription: {mode: time, time_minutes: 10.0}}
        - type: repeat
          name: Main
          intent: work
          repeat: {count: 4}
          children:
            - {type: segment, name: Hard, intent: work, activity: run, prescription: {mode: time, time_minutes: 4.0},
               targets: {intensity: {percent: 100.0, of: threshold_pace}}}
            - {type: segment, name: Jog, intent: recovery, activity: jog,
               prescription: {mode: time, time_minutes: 2.0}, recovery: {style: jog}}
        - {type: segment, name: Easy running, intent: work, activity: run,
           prescription: {mode: time, time_minutes: 26.0}, targets: {rpe: {min: 2, max: 3}}}
"""


def _reps() -> dict:
    """Four 4-minute reps found, each a touch slower than the last."""
    bouts = [{"order": n + 1, "start_sec": 600 + n * 360, "end_sec": 840 + n * 360, "duration_sec": 240,
              "avg_speed": speed, "distance_m": 240 * speed, "avg_hr": 160, "end_hr": 164 + n}
             for n, speed in enumerate((4.0, 4.0, 3.95, 3.9))]
    return {"sets": [{"set_order": 1, "bouts": bouts, "recoveries": []}]}


def _tool(name: str, args: dict) -> dict:
    with use_subject(SUBJECT):
        return mcp_call(SUBJECT, name, args, clock=CLOCK)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(assessments, "ASSESSED_FROM", dt.date(2026, 10, 1))
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    aid = provision_user(SUBJECT)
    with time_machine.travel(CLOCK - dt.timedelta(days=9), tick=False), use_subject(SUBJECT):
        seed_week(week_yaml(WEEK, [
            endurance_session(sport="run", day="tue", minutes=60, workout_type="threshold", sid=RUN,
                              title="Threshold run", difficulty=7, structure_yaml=INTERVALS),
            endurance_session(sport="bike", day="wed", minutes=60, workout_type="threshold", sid=RIDE,
                              title="Threshold ride", difficulty=7),
            endurance_session(sport="run", day="sat", minutes=60, workout_type="threshold", sid=COMING,
                              title="Next one", difficulty=7),
        ]))
    with use_athlete(aid), open_session() as s:
        add_activity(s, dt.datetime(2026, 10, 13, 6, tzinfo=dt.UTC), sport=SportType.RUN, minutes=35, key=RUN_KEY,
                     distance_km=7.6, planned_session_id=RUN, interval_analysis=_reps(), data_tier="full",
                     hr_source=HrSource.PAIRED_SENSOR)
        s.commit()
    with time_machine.travel(CLOCK, tick=False), TestClient(build_app()) as client:
        assert client.put(f"/api/sessions/{RIDE}/completion", json={"completed": True}).status_code == 200
        yield client


def _assess(session: str, **said) -> dict:
    content = {"kind": "assessment", "status": "written", "session": session} | said
    return _tool("put_plan_items", {"items": [{"item_yaml": yaml.safe_dump(content), "base_revision": "new"}],
                                    "reason": "the week's key sessions"})["items"][0]


def _planned(session: str) -> dict:
    sessions = _tool("week_review", {"iso_week": WEEK, "detail": True})["planned"]["sessions"]
    return next(one for one in sessions if one["session_id"] == session)


def _page(client, session: str) -> dict:
    answer = client.get(f"/api/plan/sessions/{session}/assessment")
    assert answer.status_code == 200, answer.text
    return answer.json()


def _shown(facts: dict) -> dict:
    """The page's facts without the empty fields the tools leave out."""
    return {name: value for name, value in facts.items() if value}


def _brief_line(session: str) -> str:
    """The brief's one line on the session's assessment."""
    part = _tool("plan_brief", {})["brief"].split("== key sessions done ==\n")[1].split("\n\n")[0].splitlines()
    (line,) = [line for line in part if line.startswith(session)]
    return line


def test_every_surface_reads_the_same_facts_and_the_same_assessment(client):
    """The run cut short after its key set: its minutes say partial, its facts four reps of four."""
    written = _assess(RUN, outcome="achieved", next="progress", why="All four efforts held; the easy running was cut.")
    facts = written["measures"]["assessment"]["key_part"]
    assert facts["work"][0].startswith("4 of 4 planned reps found")
    review, detail = _planned(RUN), _tool("activity_detail", {"activity_key": RUN_KEY})["planned_session"]
    page = _page(client, RUN)
    assert review["status"] == detail["status"] == written["measures"]["assessment"]["status"] == "partial"
    assert review["key_part"] == detail["key_part"] == _shown(page["key_part"]) == facts
    assert review["assessment"] == detail["assessment"]
    assert (review["assessment"]["id"], review["assessment"]["outcome"], review["assessment"]["next"]) == (
        written["id"], "achieved", "progress")
    assert (page["assessment"]["outcome"], page["assessment"]["next"]) == ("Achieved", "Progress")
    assert page["assessment"]["why"] == review["assessment"]["why"]
    assert page["assessment"]["on"] == review["assessment"]["on"]
    assert _brief_line(RUN).endswith(f"Threshold run: achieved, next progress ({written['id']})")
    (entry,) = [e for e in client.get("/api/memory").json()["entries"] if e["kind"] == "assessment"]
    said = {field["label"]: field["text"] for field in entry["fields"]}
    assert said["Outcome"] == "Achieved" and facts["work"][0] in said["Judged on"]


def test_nothing_is_known_of_a_ticked_session_on_any_surface(client):
    with pytest.raises(ToolError, match="VERDICT_NO_EVIDENCE"):
        _assess(RIDE, outcome="not_achieved", next="repeat", why="made-up")
    _assess(RIDE, outcome="cannot_tell", next="as_planned", why="Ticked, with nothing recorded.")
    review, page = _planned(RIDE), _page(client, RIDE)
    assert review["key_part"] == _shown(page["key_part"])
    assert review["key_part"]["evidence"] == "none"
    assert (review["assessment"]["outcome"], page["assessment"]["outcome"]) == ("cannot_tell", "Can't tell")


def test_a_comment_after_it_is_named_on_every_surface_and_changes_no_word_of_it(client):
    _assess(RUN, outcome="partly", next="repeat", why="The last effort faded.")
    before = _planned(RUN)["assessment"]
    # A revision's time is the database's clock: the comment lands an hour from now by it.
    with time_machine.travel(dt.datetime.now(dt.UTC) + dt.timedelta(days=400), tick=False):
        assert client.post(f"/api/sessions/{RUN}/comments", json={"body": "made-up words"}).status_code < 300
    after = _planned(RUN)["assessment"]
    assert after == before | {"came_in_since": ["a comment"]}
    assert _tool("activity_detail", {"activity_key": RUN_KEY})["planned_session"]["assessment"] == after
    assert _page(client, RUN)["assessment"]["came_in_since"] == ["a comment"]
    assert _brief_line(RUN).endswith("; since then a comment")


def test_a_session_still_to_come_has_neither_and_an_unknown_one_is_no_page(client):
    assert _page(client, COMING) == {"assessment": None, "key_part": None}
    assert client.get("/api/plan/sessions/s_nosuch0001/assessment").status_code == 404
    assert client.get("/api/plan/sessions/not-an-id/assessment").status_code == 400


def test_another_athletes_session_is_no_page(client, monkeypatch):
    provision_user("one-meaning-other@example.invalid")
    monkeypatch.setenv("DEV_SUBJECT", "one-meaning-other@example.invalid")
    assert client.get(f"/api/plan/sessions/{RUN}/assessment").status_code == 404


def test_the_ids_a_text_cites_read_in_words_on_the_page(client):
    _assess(RUN, outcome="partly", next="change", why=f"As {COMING} needs it.", next_note=f"Shorter than {COMING}.")
    page = _page(client, RUN)["assessment"]
    assert page["why"] == "As “Next one” needs it." and page["next_note"] == "Shorter than “Next one”."


def test_a_store_that_cannot_be_read_is_said_and_never_reads_as_no_assessment(client, monkeypatch):
    monkeypatch.setattr(assessments, "items_readable", lambda session: False)
    answer = client.get(f"/api/plan/sessions/{RUN}/assessment")
    assert (answer.status_code, answer.json()) == (500, {"error": "The assessment could not be loaded."})
    assert "assessments_note" in _tool("week_review", {"iso_week": WEEK, "detail": True})["planned"]
    assert "assessment_note" in _tool("activity_detail", {"activity_key": RUN_KEY})["planned_session"]
