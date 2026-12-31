"""The goals REST endpoints: the athlete adds, changes, drops, brings back and undoes on their Profile.

Under the dashboard's own login and row-level security. What a write does is ``test_goal_edit``'s; here are the routes:
what they answer, whose goal they reach, what each refusal is, and that the page reads what the answer said. No route
deletes a goal. Made-up goals only.
"""

from __future__ import annotations

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.seed import seed_item
from traen.app.server import build_app
from traen.coach.items.write import lock_items
from traen.db import scoped
from traen.db.context import use_athlete
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.interactions.input_log import APP
from traen.schemas.plan_items import EVENT_FIELDS, GOAL_OWN_FIELDS, ONGOING_FIELDS

pytestmark = pytest.mark.usefixtures("copenhagen_midday")

RACE = {"title": "Harbour 10 km", "on": "2027-04-18", "priority": "A"}


@pytest.fixture
def rower(monkeypatch):
    """The athlete whose goals these are, signed in."""
    athlete = provision_user("rower-goals@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "rower-goals@example.com")
    return athlete


def _add(client, **fields) -> dict:
    answer = client.post("/api/goals", json={**RACE, **fields})
    assert answer.status_code == 201, answer.text
    return answer.json()


def _change(client, goal: dict, **fields):
    return client.patch(f"/api/goals/{goal['id']}", json={"revision": goal["revision"], **fields})


def _touched(goal: dict) -> dict:
    """Who changed the goal last and how, without the day: a revision's time is the database's clock, not the test's."""
    return {name: value for name, value in goal["touched"].items() if name != "on"}


def _refused(answer, status: int, code: str) -> str:
    assert (answer.status_code, answer.json()["code"]) == (status, code), answer.text
    return answer.json()["detail"]


def test_an_added_goal_is_answered_as_the_profile_shows_it(client, rower):
    (goal,) = _add(client, target="Finish it.", target_time_s=2_700)["goals"]
    assert (goal["title"], goal["on"], goal["priority"], goal["target"], goal["target_time_s"], goal["revision"]) == (
        "Harbour 10 km", "2027-04-18", "A", "Finish it.", 2_700, 1)
    assert _touched(goal) == {"by": "You", "added": True, "was": [], "undo": False}
    profile = client.get("/api/snapshot").json()["profile"]
    assert profile["goals"] == [goal]


def test_a_change_an_undo_and_a_drop_are_answered_with_the_goals_as_they_then_stand(client, rower):
    (goal,) = _add(client)["goals"]
    changed = _change(client, goal, on="2027-04-19", target_time_s=2_700)
    assert changed.status_code == 200, changed.text
    (goal,) = changed.json()["goals"]
    assert (goal["on"], goal["target_time_s"], goal["revision"]) == ("2027-04-19", 2_700, 2)
    assert _touched(goal) == {"by": "You", "added": False, "undo": True, "was": [
        {"label": "Day", "text": "Sun 18 Apr 2027"}, {"label": "Target time", "text": None}]}

    undone = client.post(f"/api/goals/{goal['id']}/undo", json={"revision": 2})
    assert undone.status_code == 200, undone.text
    (goal,) = undone.json()["goals"]
    assert (goal["on"], goal["target_time_s"], goal["revision"]) == ("2027-04-18", None, 3)

    after = _change(client, goal, dropped=True).json()
    assert after["goals"] == []
    (dropped,) = after["dropped"]
    assert (dropped["id"], dropped["by"], dropped["revision"]) == (goal["id"], "You", 4)
    back = _change(client, dropped, dropped=False).json()
    assert ([g["id"] for g in back["goals"]], back["dropped"]) == ([goal["id"]], [])


def test_the_page_already_stored_is_read_again_after_a_change(client, rower):
    """The dashboard serves a stored page until the athlete's data moves: a goal's write moves it."""
    (goal,) = _add(client)["goals"]
    assert client.get("/api/snapshot").json()["profile"]["goals"][0]["title"] == "Harbour 10 km"
    assert _change(client, goal, title="Harbour ten").status_code == 200
    assert client.get("/api/snapshot").json()["profile"]["goals"][0]["title"] == "Harbour ten"


def test_a_race_is_answered_under_the_a_race_it_leads_to(client, rower):
    lead = _add(client)["goals"][0]["id"]
    goals = _add(client, title="A shorter one", on="2027-03-07", priority="B")["goals"]
    assert [(g["title"], g["leads_to"]) for g in goals] == [("Harbour 10 km", None), ("A shorter one", lead)]


# ── refusals ─────────────────────────────────────────────────────────────────


def test_each_refusal_has_its_status_and_a_sentence_for_the_athlete(client, rower):
    (goal,) = _add(client)["goals"]
    assert "Choose today or a later day" in _refused(_change(client, goal, on="2026-10-13"), 422, "GOAL_DAY_PAST")
    _refused(client.post("/api/goals", json={"title": "A race with no day", "priority": "A"}), 422, "GOAL_INVALID")
    _refused(client.patch("/api/goals/i_goalabsent01", json={"revision": 1, "title": "x"}), 404, "NO_SUCH_GOAL")
    _refused(client.post(f"/api/goals/{goal['id']}/undo", json={"revision": 1}), 409, "GOAL_NOT_UNDONE")
    assert _change(client, goal, title="Harbour ten").status_code == 200
    said = _refused(_change(client, goal, title="Another name"), 409, "GOAL_CHANGED")
    assert "changed while you had it open" in said
    with use_athlete(rower), open_session() as s:
        seed_item(s, "i_goalover0001", {**MINIMAL["goal"], "on": "2026-10-04", "status": "done"})
    _refused(client.patch("/api/goals/i_goalover0001", json={"revision": 1, "title": "x"}), 409, "GOAL_CLOSED")


@pytest.mark.parametrize("body", [
    {"revision": 1, "title": ""},
    {"revision": 1, "title": "   "},
    {"revision": 1, "title": None},
    {"revision": 1, "title": "x" * 121},
    {"revision": 1, "target": "x" * 601},
    {"revision": 1, "target": ""},
    {"revision": 1, "target_time_s": 0},
    {"revision": 1, "target_time_s": "45:00"},
    {"revision": 1, "target_time_s": 30 * 86_400 + 1},
    {"revision": 1, "priority": "D"},
    {"revision": 1, "on": "18/04/2027"},
    {"revision": 1, "on": None},
    {"revision": 1, "dropped": None},
    {"revision": 0, "title": "Harbour ten"},
    {"title": "Harbour ten"},
])
def test_a_body_that_says_nothing_or_too_much_is_not_taken(client, rower, body):
    (goal,) = _add(client)["goals"]
    assert client.patch(f"/api/goals/{goal['id']}", json=body).status_code == 422
    assert client.get("/api/snapshot").json()["profile"]["goals"] == [goal]


@pytest.mark.parametrize("field", sorted(
    {*EVENT_FIELDS, *ONGOING_FIELDS, "role", "supports", "measures", "sources", "status", "goal_type", "after_the_fact"}
    - {*GOAL_OWN_FIELDS}))
def test_no_field_of_the_coachs_can_be_sent(client, rower, field):
    """What the coach keeps on a goal, and how it ended, have no way in from the screen."""
    (goal,) = _add(client)["goals"]
    assert _change(client, goal, **{field: "x"}).status_code == 422


# ── whose goal ───────────────────────────────────────────────────────────────


def test_another_athletes_goal_is_not_found_and_not_touched(client, rower):
    other = provision_user("other-goals@example.com")
    with use_athlete(other), open_session() as s:
        seed_item(s, "i_goalother001", {**MINIMAL["goal"], "on": "2027-04-18"})
    for answer in (client.patch("/api/goals/i_goalother001", json={"revision": 1, "title": "x"}),
                   client.patch("/api/goals/i_goalother001", json={"revision": 1, "dropped": True}),
                   client.post("/api/goals/i_goalother001/undo", json={"revision": 1})):
        _refused(answer, 404, "NO_SUCH_GOAL")
    assert _add(client)["goals"][0]["id"] != "i_goalother001"
    with use_athlete(other), open_session() as s:
        assert s.execute(select(PlanItem.id, PlanItem.revision)).all() == [("i_goalother001", 1)]


def test_every_route_asks_for_the_sign_in():
    with TestClient(build_app()) as signed_out:
        for answer in (signed_out.post("/api/goals", json=RACE),
                       signed_out.patch("/api/goals/i_goalabsent01", json={"revision": 1, "title": "x"}),
                       signed_out.post("/api/goals/i_goalabsent01/undo", json={"revision": 1})):
            assert answer.status_code == 401, answer.text


# ── the store ────────────────────────────────────────────────────────────────


def test_no_route_deletes_a_goal_and_every_write_is_the_athletes_own(client, rower):
    methods = {method for route in iter_route_contexts(client.app.routes)
               if route.path.startswith("/api/goals") for method in route.methods}
    assert methods == {"POST", "PATCH"}
    (goal,) = _add(client)["goals"]
    _change(client, goal, dropped=True)
    with use_athlete(rower), open_session() as s:
        assert s.scalars(select(PlanItemRevision.author).distinct()).all() == [APP]
        assert s.scalar(select(func.count()).select_from(PlanItemRevision)) == 2


def test_a_goals_write_that_waits_out_its_bound_answers_503(client, rower, monkeypatch):
    """A coach's plan write holds the athlete's items: the browser sends its own again (``api.js``)."""
    (goal,) = _add(client)["goals"]
    with use_athlete(rower), open_session() as coach:
        lock_items(coach)
        monkeypatch.setattr(scoped, "LOCK_WAIT", "300ms")
        assert _change(client, goal, title="Harbour ten").status_code == 503
        coach.rollback()
    (changed,) = _change(client, goal, title="Harbour ten").json()["goals"]
    assert (changed["title"], changed["revision"]) == ("Harbour ten", 2)
