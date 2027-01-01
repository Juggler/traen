"""The profile REST endpoints: the athlete's own limits, preferences and equipment, and the values they state, written
on their Profile.

Under the dashboard's own login and row-level security. What a write does is ``test_profile_edit``'s; here are the
routes: what they answer, whose profile they reach, what each refusal is, and that the page reads what the answer said.
No route deletes anything. Made-up entries and values only.
"""

from __future__ import annotations

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.measure_rows import seed_wellness
from tests.traen.plan_items.seed import seed_item
from traen.app.server import build_app
from traen.db.context import use_athlete
from traen.db.models import WellnessMetric
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.interactions.input_log import APP
from traen.timezone import athlete_today

pytestmark = pytest.mark.usefixtures("copenhagen_midday")

LIMIT = {"profile_type": "limit", "title": "No open water alone"}
TRAILS = {"profile_type": "preference", "title": "Hill runs on trails", "note": "Gravel will do."}
ROWER = {"profile_type": "equipment", "title": "Rowing machine"}


@pytest.fixture
def rower(monkeypatch):
    """The athlete whose profile this is, signed in."""
    athlete = provision_user("rower-profile@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "rower-profile@example.com")
    return athlete


def _add(client, body: dict) -> dict:
    answer = client.post("/api/profile/entries", json=body)
    assert answer.status_code == 201, answer.text
    return answer.json()


def _change(client, shown: dict, **change):
    return client.patch(f"/api/profile/entries/{shown['id']}", json={"revision": shown["revision"], **change})


def _refused(answer, status: int, code: str) -> str:
    assert (answer.status_code, answer.json()["code"]) == (status, code), answer.text
    return answer.json()["detail"]


def _page(client) -> dict:
    return client.get("/api/snapshot").json()["profile"]


# ── an entry ─────────────────────────────────────────────────────────────────


def test_what_the_athlete_adds_is_answered_as_the_profile_shows_it(client, rower):
    _add(client, ROWER)
    _add(client, TRAILS)
    entries = _add(client, LIMIT)
    assert [(e["profile_type"], e["title"], e["note"]) for e in entries["standing"]] == [
        ("limit", "No open water alone", None), ("preference", "Hill runs on trails", "Gravel will do."),
        ("equipment", "Rowing machine", None)]
    assert _page(client)["entries"] == entries


def test_a_change_an_undo_and_a_removal_are_answered_with_the_profile_as_it_then_stands(client, rower):
    (entry,) = _add(client, TRAILS)["standing"]
    changed = _change(client, entry, entry={**LIMIT, "note": None})
    assert changed.status_code == 200, changed.text
    (entry,) = changed.json()["standing"]
    assert (entry["profile_type"], entry["title"], entry["note"], entry["revision"]) == (
        "limit", "No open water alone", None, 2)
    assert {name: entry["touched"][name] for name in ("by", "added", "was", "undo")} == {
        "by": "You", "added": False, "undo": True, "was": [
            {"label": "Type", "text": "preference"}, {"label": "Name", "text": "Hill runs on trails"},
            {"label": "Note", "text": "Gravel will do."}]}

    (entry,) = client.post(f"/api/profile/entries/{entry['id']}/undo", json={"revision": 2}).json()["standing"]
    assert (entry["title"], entry["revision"]) == ("Hill runs on trails", 3)
    after = _change(client, entry, removed=True).json()
    (removed,) = after["removed"]
    assert (after["standing"], removed["title"], removed["by"]) == ([], "Hill runs on trails", "You")
    back = _change(client, removed, removed=False).json()
    assert ([e["id"] for e in back["standing"]], back["removed"]) == ([entry["id"]], [])


def test_each_refusal_has_its_status_and_a_sentence_for_the_athlete(client, rower):
    (entry,) = _add(client, TRAILS)["standing"]
    assert _change(client, entry, entry=LIMIT).status_code == 200
    assert "changed while you had it open" in _refused(_change(client, entry, entry=ROWER), 409, "ENTRY_CHANGED")
    _refused(client.patch("/api/profile/entries/i_absent000001", json={"revision": 1, "removed": True}), 404,
             "NO_SUCH_ENTRY")
    _refused(client.post(f"/api/profile/entries/{entry['id']}/undo", json={"revision": 1}), 409, "ENTRY_NOT_UNDONE")


@pytest.mark.parametrize("body", [
    {**TRAILS, "title": " "}, {**TRAILS, "title": "t" * 121}, {**TRAILS, "note": "n" * 301},
    {**TRAILS, "profile_type": "goal"}, {"profile_type": "limit"}, {**TRAILS, "set_by": "clinician"},
])
def test_a_body_that_is_no_entry_is_refused(client, rower, body):
    assert client.post("/api/profile/entries", json=body).status_code == 422
    assert _page(client)["entries"]["standing"] == []


def test_another_athletes_entry_is_not_found_and_not_touched(client, rower):
    other = provision_user("sculler-profile@example.com")
    with use_athlete(other), open_session() as s:
        seed_item(s, "i_othersone001", MINIMAL["profile"])
    for answer in (client.patch("/api/profile/entries/i_othersone001", json={"revision": 1, "entry": TRAILS}),
                   client.patch("/api/profile/entries/i_othersone001", json={"revision": 1, "removed": True}),
                   client.post("/api/profile/entries/i_othersone001/undo", json={"revision": 1})):
        _refused(answer, 404, "NO_SUCH_ENTRY")
    assert _page(client)["entries"]["standing"] == []
    with use_athlete(other), open_session() as s:
        assert s.execute(select(PlanItem.id, PlanItem.revision)).all() == [("i_othersone001", 1)]


# ── a value ──────────────────────────────────────────────────────────────────


def _said(client, **values):
    return client.patch("/api/profile/you", json=values)


def test_a_stated_value_is_answered_as_the_body_then_stands(client, rower):
    """The whole of it, measured figures included, so the card never shows the value and then loses it."""
    with use_athlete(rower), open_session() as s:
        seed_wellness(s, WellnessMetric.RESTING_HR, athlete_today(), 47)
    answer = _said(client, born_on="1991-03-08", height_cm=171.5, weight_kg=71.4)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert (body["born_on"], body["height_cm"], body["weight_today"]) == ("1991-03-08", 171.5, 71.4)
    assert body["you"].endswith("years, 171.5 cm")
    assert [(row["label"], row["value"], row["stated"]) for row in body["body"]] == [
        ("Weight", "71.4", True), ("Resting HR", "47", False)]
    page = _page(client)
    assert {name: page[name] for name in body} == body


@pytest.mark.parametrize("values", [
    {}, {"height_cm": 99}, {"height_cm": 251}, {"weight_kg": 24}, {"weight_kg": 251}, {"born_on": "1899-12-31"},
    {"born_on": "8 March 1991"}, {"resting_hr": 47},
])
def test_a_value_out_of_bounds_or_not_the_athletes_to_state_here_is_refused(client, rower, values):
    """A resting heart rate is Garmin's, or the coach's to record as they said it: the form has no field for it."""
    assert _said(client, **values).status_code == 422
    assert _page(client)["you"] is None


def test_a_day_of_birth_still_to_come_is_refused_in_words(client, rower):
    assert "still to come" in _refused(_said(client, born_on=str(athlete_today())), 422, "VALUE_INVALID")


# ── the routes ───────────────────────────────────────────────────────────────


def test_every_route_asks_for_the_sign_in():
    with TestClient(build_app()) as signed_out:
        for answer in (signed_out.post("/api/profile/entries", json=TRAILS),
                       signed_out.patch("/api/profile/entries/i_absent000001", json={"revision": 1, "removed": True}),
                       signed_out.post("/api/profile/entries/i_absent000001/undo", json={"revision": 1}),
                       _said(signed_out, height_cm=180)):
            assert answer.status_code == 401, answer.text


def test_no_route_deletes_anything_and_every_write_is_the_athletes_own(client, rower):
    methods = {method for route in iter_route_contexts(client.app.routes)
               if route.path.startswith("/api/profile") for method in route.methods}
    assert methods == {"POST", "PATCH"}
    (entry,) = _add(client, TRAILS)["standing"]
    _change(client, entry, removed=True)
    _said(client, height_cm=180)
    with use_athlete(rower), open_session() as s:
        assert s.scalars(select(PlanItemRevision.author).distinct()).all() == [APP]
        assert s.scalar(select(func.count()).select_from(PlanItemRevision)) == 3
