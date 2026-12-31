"""The schedule REST endpoints: the athlete's own week, added to, changed and taken back on their Profile.

Under the dashboard's own login and row-level security. What a write does is ``test_schedule_edit``'s; here are the
routes: what they answer, whose week they reach, what each refusal is, and that the page reads what the answer said. No
route deletes an entry. Made-up entries only.
"""

from __future__ import annotations

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from tests.traen.plan_items.examples import FIXED_SESSION, MINIMAL
from tests.traen.plan_items.seed import seed_item
from traen.app.server import build_app
from traen.coach.items.write import lock_items
from traen.db import scoped
from traen.db.context import use_athlete
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.interactions.input_log import APP

pytestmark = pytest.mark.usefixtures("copenhagen_midday")

CLUB = {"schedule_type": "fixed", "title": "Rowing club", "weekday": "tue", "sport": "other", "minutes": 75}
TIME = {"schedule_type": "time", "day_minutes": {"mon": 45, "sat": 150}}
TRIP = {"schedule_type": "dates", "title": "Cabin week", "starts_on": "2027-02-06", "ends_on": "2027-02-14",
        "sports_closed": ["swim"]}


@pytest.fixture
def rower(monkeypatch):
    """The athlete whose week this is, signed in."""
    athlete = provision_user("rower-week@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "rower-week@example.com")
    return athlete


def _add(client, body: dict) -> dict:
    answer = client.post("/api/schedule", json=body)
    assert answer.status_code == 201, answer.text
    return answer.json()


def _change(client, entry: dict, body: dict | None = None, **fields):
    return client.patch(f"/api/schedule/{entry['id']}", json={
        "revision": entry["revision"], **({} if body is None else {"entry": body}), **fields})


def _touched(entry: dict) -> dict:
    """Who changed the entry last and how, without the day: a revision's time is the database's clock."""
    return {name: value for name, value in entry["touched"].items() if name != "on"}


def _refused(answer, status: int, code: str) -> str:
    assert (answer.status_code, answer.json()["code"]) == (status, code), answer.text
    return answer.json()["detail"]


def _page(client) -> dict:
    return client.get("/api/snapshot").json()["profile"]["my_week"]


def test_an_added_entry_is_answered_as_the_profile_shows_it(client, rower):
    _add(client, TIME)
    _add(client, TRIP)
    week = _add(client, {**CLUB, "coached": True})
    assert week["time"]["day_minutes"] == {"mon": 45, "sat": 150}
    (club,), (trip,) = week["fixed"], week["dates"]
    assert {name: club[name] for name in (*CLUB, "coached", "revision")} == {**CLUB, "coached": True, "revision": 1}
    assert {name: trip[name] for name in TRIP} == TRIP
    assert _touched(club) == {"by": "You", "added": True, "was": [], "undo": False}
    assert _page(client) == week


def test_a_change_an_undo_and_a_removal_are_answered_with_the_week_as_it_then_stands(client, rower):
    (club,) = _add(client, CLUB)["fixed"]
    changed = _change(client, club, {**CLUB, "weekday": "thu", "minutes": 60})
    assert changed.status_code == 200, changed.text
    (club,) = changed.json()["fixed"]
    assert (club["weekday"], club["minutes"], club["revision"]) == ("thu", 60, 2)
    assert _touched(club) == {"by": "You", "added": False, "undo": True, "was": [
        {"label": "Day", "text": "Tuesday"}, {"label": "Length", "text": "1:15 h"}]}

    undone = client.post(f"/api/schedule/{club['id']}/undo", json={"revision": 2})
    assert undone.status_code == 200, undone.text
    (club,) = undone.json()["fixed"]
    assert (club["weekday"], club["minutes"], club["revision"]) == ("tue", 75, 3)

    after = _change(client, club, removed=True).json()
    assert after["fixed"] == []
    (removed,) = after["removed"]
    assert (removed["id"], removed["by"], removed["revision"]) == (club["id"], "You", 4)
    back = _change(client, removed, removed=False).json()
    assert ([entry["id"] for entry in back["fixed"]], back["removed"]) == ([club["id"]], [])


def test_the_page_already_stored_is_read_again_after_a_change(client, rower):
    """The dashboard serves a stored page until the athlete's data moves: a write of their week moves it."""
    (club,) = _add(client, CLUB)["fixed"]
    assert _page(client)["fixed"][0]["minutes"] == 75
    assert _change(client, club, {**CLUB, "minutes": 60}).status_code == 200
    assert _page(client)["fixed"][0]["minutes"] == 60


# ── refusals ─────────────────────────────────────────────────────────────────


def test_each_refusal_has_its_status_and_a_sentence_for_the_athlete(client, rower):
    (club,) = _add(client, CLUB)["fixed"]
    past = {**TRIP, "starts_on": "2026-10-03", "ends_on": "2026-10-04"}
    assert "Choose today or a later day" in _refused(client.post("/api/schedule", json=past), 422, "SCHEDULE_DAY_PAST")
    _refused(client.post("/api/schedule", json={**CLUB, "weekday": None}), 422, "SCHEDULE_INVALID")
    _refused(client.patch("/api/schedule/i_absent000001", json={"revision": 1, "removed": True}), 404,
             "NO_SUCH_SCHEDULE")
    _refused(client.post(f"/api/schedule/{club['id']}/undo", json={"revision": 1}), 409, "SCHEDULE_NOT_UNDONE")
    assert _change(client, club, {**CLUB, "minutes": 60}).status_code == 200
    assert "changed while you had it open" in _refused(
        _change(client, club, {**CLUB, "minutes": 90}), 409, "SCHEDULE_CHANGED")
    with use_athlete(rower), open_session() as s:
        seed_item(s, "i_schedover001", {**MINIMAL["schedule"], "starts_on": "2026-10-03", "ends_on": "2026-10-04"})
    _refused(client.patch("/api/schedule/i_schedover001", json={"revision": 1, "removed": True}), 409,
             "SCHEDULE_CLOSED")


@pytest.mark.parametrize("body", [
    {"revision": 1},
    {"revision": 1, "removed": None},
    {"revision": 1, "removed": True, "entry": CLUB},
    {"revision": 0, "removed": True},
    {"removed": True},
    {"entry": CLUB},
    {"revision": 1, "entry": {**CLUB, "schedule_type": "usual"}},
    {"revision": 1, "entry": {**CLUB, "title": "  "}},
    {"revision": 1, "entry": {**CLUB, "title": "x" * 121}},
    {"revision": 1, "entry": {**CLUB, "note": "x" * 301}},
    {"revision": 1, "entry": {**CLUB, "minutes": "75"}},
    {"revision": 1, "entry": {**CLUB, "minutes": 1_441}},
    {"revision": 1, "entry": {**CLUB, "weekday": "Tuesday"}},
    {"revision": 1, "entry": {**TIME, "day_minutes": {"monday": 45}}},
    {"revision": 1, "entry": {**TIME, "day_minutes": {"mon": None}}},
    {"revision": 1, "entry": {**TRIP, "starts_on": "06/02/2027"}},
    {"revision": 1, "entry": {**TRIP, "sports_closed": ["chess"]}},
    {"revision": 1, "entry": {**CLUB, "status": "withdrawn"}},
    {"revision": 1, "entry": {**CLUB, "after_the_fact": True}},
    {"revision": 1, "entry": {**CLUB, "kind": "rule"}},
])
def test_a_body_that_says_nothing_or_too_much_is_not_taken(client, rower, body):
    (club,) = _add(client, CLUB)["fixed"]
    assert client.patch(f"/api/schedule/{club['id']}", json=body).status_code == 422
    assert _page(client)["fixed"] == [club]


# ── whose week ───────────────────────────────────────────────────────────────


def test_another_athletes_entry_is_not_found_and_not_touched(client, rower):
    other = provision_user("other-week@example.com")
    with use_athlete(other), open_session() as s:
        seed_item(s, "i_schedother01", FIXED_SESSION)
    for answer in (client.patch("/api/schedule/i_schedother01", json={"revision": 1, "entry": CLUB}),
                   client.patch("/api/schedule/i_schedother01", json={"revision": 1, "removed": True}),
                   client.post("/api/schedule/i_schedother01/undo", json={"revision": 1})):
        _refused(answer, 404, "NO_SUCH_SCHEDULE")
    assert _add(client, CLUB)["fixed"][0]["id"] != "i_schedother01"
    with use_athlete(other), open_session() as s:
        assert s.execute(select(PlanItem.id, PlanItem.revision)).all() == [("i_schedother01", 1)]


def test_every_route_asks_for_the_sign_in():
    with TestClient(build_app()) as signed_out:
        for answer in (signed_out.post("/api/schedule", json=CLUB),
                       signed_out.patch("/api/schedule/i_absent000001", json={"revision": 1, "removed": True}),
                       signed_out.post("/api/schedule/i_absent000001/undo", json={"revision": 1})):
            assert answer.status_code == 401, answer.text


# ── the store ────────────────────────────────────────────────────────────────


def test_no_route_deletes_an_entry_and_every_write_is_the_athletes_own(client, rower):
    methods = {method for route in iter_route_contexts(client.app.routes)
               if route.path.startswith("/api/schedule") for method in route.methods}
    assert methods == {"POST", "PATCH"}
    (club,) = _add(client, CLUB)["fixed"]
    _change(client, club, removed=True)
    with use_athlete(rower), open_session() as s:
        assert s.scalars(select(PlanItemRevision.author).distinct()).all() == [APP]
        assert s.scalar(select(func.count()).select_from(PlanItemRevision)) == 2


def test_a_schedule_write_that_waits_out_its_bound_answers_503(client, rower, monkeypatch):
    """A coach's plan write holds the athlete's items: the browser sends its own again (``api.js``)."""
    (club,) = _add(client, CLUB)["fixed"]
    with use_athlete(rower), open_session() as coach:
        lock_items(coach)
        monkeypatch.setattr(scoped, "LOCK_WAIT", "300ms")
        assert _change(client, club, removed=True).status_code == 503
        coach.rollback()
    assert _change(client, club, removed=True).json()["fixed"] == []
