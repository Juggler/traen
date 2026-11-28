"""The shoes REST endpoints (WP45 PR 1): list, add, change, and the shoe of a planned session or an activity.

Under the dashboard's own login and row-level security; a refusal is a 4xx with a sentence, and another athlete's
shoe is simply not found. A shoe is never deleted: no route can.
"""

from __future__ import annotations

import pytest
from fastapi.routing import iter_route_contexts
from sqlalchemy import func, select

from tests.traen.activity_fixtures import sync_listing
from tests.traen.plan_seed import seed_week
from tests.traen.shoe_fixtures import WEEK, _listing
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.shoe_models import ActivityShoe, SessionShoe, Shoe
from traen.db.tenancy import provision_user
from traen.enums import ShoeType

pytestmark = pytest.mark.usefixtures("copenhagen_midday")


def _add(client, **fields) -> dict:
    body = {"name": "Grey pair", "shoe_type": "daily"} | fields
    r = client.post("/api/shoes", json=body)
    assert r.status_code == 201, r.text
    return r.json()


# ── add, list, change ───────────────────────────────────────────────────────


def test_a_new_shoe_counts_from_today_and_has_no_limit(client, alice):
    shoe = _add(client, starting_km=120.5)
    assert shoe["counts_from"] == "2026-10-14"
    assert shoe["warn_at_km"] is None
    assert (shoe["starting_km"], shoe["km"], shoe["runs"], shoe["no_distance_runs"]) == (120.5, 120.5, 0, 0)
    assert (shoe["first_choice"], shoe["retired"], shoe["warning"]) == (False, False, None)

    listed = client.get("/api/shoes").json()
    assert [s["id"] for s in listed["shoes"]] == [shoe["id"]]
    assert (listed["unassigned_km"], listed["unassigned_runs"], listed["unassigned_no_distance_runs"]) == (0.0, 0, 0)
    assert listed["possible_double_runs"] == 0


def test_a_fractional_limit_is_refused(client, alice):
    """The limit is a whole number of km, printed as entered (post-review Must 3)."""
    assert client.post("/api/shoes", json={"name": "Grey pair", "shoe_type": "daily",
                                           "warn_at_km": 499.6}).status_code == 422
    shoe = _add(client, warn_at_km=500)
    assert shoe["warn_at_km"] == 500
    assert client.patch(f"/api/shoes/{shoe['id']}", json={"warn_at_km": 650.5}).status_code == 422


@pytest.mark.parametrize("shoe_type", [t.value for t in ShoeType])
def test_no_type_gets_a_default_limit(client, alice, shoe_type):
    assert _add(client, shoe_type=shoe_type)["warn_at_km"] is None


@pytest.mark.parametrize("body", [
    {"name": "", "shoe_type": "daily"},
    {"name": "   ", "shoe_type": "daily"},
    {"name": "x" * 61, "shoe_type": "daily"},
    {"name": "Grey pair", "shoe_type": "sandals"},
    {"name": "Grey pair", "shoe_type": "daily", "starting_km": -1},
    {"name": "Grey pair", "shoe_type": "daily", "warn_at_km": 0},
    {"name": "Grey pair", "shoe_type": "daily", "counts_from": "2026-01-01"},
])
def test_a_bad_shoe_is_refused(client, alice, body):
    assert client.post("/api/shoes", json=body).status_code == 422


def test_a_shoe_is_changed_in_place(client, alice):
    shoe = _add(client)
    r = client.patch(f"/api/shoes/{shoe['id']}", json={
        "name": "Grey pair 2", "shoe_type": "tempo", "starting_km": 50, "warn_at_km": 700,
    })
    assert r.status_code == 200, r.text
    changed = r.json()
    assert (changed["name"], changed["shoe_type"], changed["starting_km"], changed["warn_at_km"]) == (
        "Grey pair 2", "tempo", 50.0, 700.0)
    cleared = client.patch(f"/api/shoes/{shoe['id']}", json={"warn_at_km": None}).json()
    assert cleared["warn_at_km"] is None and cleared["name"] == "Grey pair 2"


def test_the_warning_is_carried_when_the_limit_is_reached(client, alice):
    shoe = _add(client, name="Blue pair", starting_km=650, warn_at_km=600)
    assert shoe["warning"] == "Blue pair has reached 600 km, the limit you set."
    below = client.patch(f"/api/shoes/{shoe['id']}", json={"warn_at_km": 900}).json()
    assert below["warning"] is None


def test_one_first_choice_per_type_and_the_mark_moves(client, alice):
    a = _add(client, name="A", first_choice=True)
    _add(client, name="B", first_choice=True)
    c = _add(client, name="C", shoe_type="tempo", first_choice=True)
    marks = {s["name"]: s["first_choice"] for s in client.get("/api/shoes").json()["shoes"]}
    assert marks == {"A": False, "B": True, "C": True}

    client.patch(f"/api/shoes/{a['id']}", json={"first_choice": True})
    client.patch(f"/api/shoes/{c['id']}", json={"shoe_type": "daily"})  # C keeps its mark in its new type
    marks = {s["name"]: s["first_choice"] for s in client.get("/api/shoes").json()["shoes"]}
    assert marks == {"A": False, "B": False, "C": True}


def test_retire_and_unretire(client, alice):
    shoe = _add(client, first_choice=True)
    retired = client.patch(f"/api/shoes/{shoe['id']}", json={"retired": True}).json()
    assert retired["retired"] is True and retired["first_choice"] is False  # a retired shoe is no one's first choice
    back = client.patch(f"/api/shoes/{shoe['id']}", json={"retired": False}).json()
    assert back["retired"] is False
    assert [s["id"] for s in client.get("/api/shoes").json()["shoes"]] == [shoe["id"]]  # listed throughout


def test_a_shoe_cannot_be_deleted_through_any_route(client, alice):
    shoe = _add(client)
    paths = {
        (method, ctx.path)
        for ctx in iter_route_contexts(client.app.routes)
        if ctx.path and "shoe" in ctx.path
        for method in ctx.methods or ()
    }
    assert paths and not [p for p in paths if p[0] == "DELETE"]
    assert client.delete(f"/api/shoes/{shoe['id']}").status_code == 405
    with use_athlete(alice), open_session() as s:
        assert s.execute(select(func.count()).select_from(Shoe)).scalar_one() == 1


def test_an_unknown_shoe_is_not_found(client, alice):
    r = client.patch("/api/shoes/00000000-0000-0000-0000-00000000abcd", json={"name": "x"})
    assert r.status_code == 404 and r.json()["detail"]


# ── the shoe of a planned session ───────────────────────────────────────────


def test_the_athlete_sets_and_clears_a_planned_sessions_shoe(client, alice):
    with use_athlete(alice):
        seed_week(WEEK)
    shoe = _add(client)
    r = client.put("/api/sessions/s_easy000042/shoe", json={"shoe_id": shoe["id"]})
    assert r.status_code == 200, r.text
    assert r.json() == {"session_id": "s_easy000042", "shoe_id": shoe["id"], "chosen_by": "athlete",
                        "rule_row": None, "offer": None}  # never read: no kind, no offer
    cleared = client.put("/api/sessions/s_easy000042/shoe", json={"shoe_id": None}).json()
    assert cleared["shoe_id"] is None and cleared["chosen_by"] == "athlete"
    with use_athlete(alice), open_session() as s:
        assert s.execute(select(func.count()).select_from(SessionShoe)).scalar_one() == 1  # updated in place


def test_a_planned_sessions_shoe_is_refused_with_a_sentence(client, alice):
    with use_athlete(alice):
        seed_week(WEEK)
    shoe = _add(client)
    unknown = client.put("/api/sessions/s_0000000000/shoe", json={"shoe_id": shoe["id"]})
    assert unknown.status_code == 404 and unknown.json()["detail"]
    client.patch(f"/api/shoes/{shoe['id']}", json={"retired": True})
    retired = client.put("/api/sessions/s_easy000042/shoe", json={"shoe_id": shoe["id"]})
    assert retired.status_code == 409 and retired.json()["detail"]


# ── the shoe of an activity ─────────────────────────────────────────────────


def test_the_athlete_sets_and_clears_an_activitys_shoe_and_the_totals_follow(client, alice):
    shoe = _add(client)
    key = sync_listing(alice, _listing(31600000001, "2026-10-14 05:00:00", distance_m=12000.0))
    r = client.put(f"/api/activities/{key}/shoe", json={"shoe_id": shoe["id"]})
    assert r.status_code == 200, r.text
    assert r.json() == {"activity_key": key, "shoe_id": shoe["id"]}
    listed = client.get("/api/shoes").json()
    assert (listed["shoes"][0]["km"], listed["shoes"][0]["runs"], listed["unassigned_km"]) == (12.0, 1, 0.0)

    client.put(f"/api/activities/{key}/shoe", json={"shoe_id": None})
    listed = client.get("/api/shoes").json()
    assert (listed["shoes"][0]["km"], listed["unassigned_km"], listed["unassigned_runs"]) == (0.0, 12.0, 1)
    with use_athlete(alice), open_session() as s:
        assert s.execute(select(func.count()).select_from(ActivityShoe)).scalar_one() == 1


def test_an_activitys_shoe_is_refused_with_a_sentence(client, alice):
    shoe = _add(client)
    assert client.put("/api/activities/9999999/shoe", json={"shoe_id": shoe["id"]}).status_code == 404
    assert client.put("/api/activities/bad key!/shoe", json={"shoe_id": shoe["id"]}).status_code == 400
    walk = sync_listing(alice, _listing(31600000002, "2026-10-14 06:00:00", type_key="walking", distance_m=3000.0))
    refused = client.put(f"/api/activities/{walk}/shoe", json={"shoe_id": shoe["id"]})
    assert refused.status_code == 422 and refused.json()["detail"]


# ── row-level security ──────────────────────────────────────────────────────


def test_one_athlete_cannot_read_or_write_anothers_shoes(client, alice, monkeypatch):
    with use_athlete(alice):
        seed_week(WEEK)
    hers = _add(client, name="Alice's pair")
    alice_run = sync_listing(alice, _listing(31600000003, "2026-10-14 05:00:00"))

    bob = provision_user("bob-shoes@example.com")
    with use_athlete(bob):
        seed_week(WEEK)  # the same session ids, his own
    bob_run = sync_listing(bob, _listing(31600000004, "2026-10-14 06:00:00"))
    monkeypatch.setenv("DEV_SUBJECT", "bob-shoes@example.com")

    assert client.get("/api/shoes").json()["shoes"] == []
    assert client.patch(f"/api/shoes/{hers['id']}", json={"name": "mine now"}).status_code == 404
    assert client.put("/api/sessions/s_easy000042/shoe", json={"shoe_id": hers["id"]}).status_code == 404
    assert client.put(f"/api/activities/{bob_run}/shoe", json={"shoe_id": hers["id"]}).status_code == 404
    assert client.put(f"/api/activities/{alice_run}/shoe", json={"shoe_id": None}).status_code == 404
    with use_athlete(bob), open_session() as s:
        assert s.execute(select(func.count()).select_from(SessionShoe)).scalar_one() == 0
        assert s.execute(select(func.count()).select_from(ActivityShoe)).scalar_one() == 0

    monkeypatch.setenv("DEV_SUBJECT", "alice-shoes@example.com")
    [mine] = client.get("/api/shoes").json()["shoes"]
    assert mine["name"] == "Alice's pair"


def test_the_routes_need_a_login(client, monkeypatch):
    monkeypatch.delenv("DEV_SUBJECT", raising=False)
    assert client.get("/api/shoes").status_code in (401, 403)
    assert client.post("/api/shoes", json={"name": "x", "shoe_type": "daily"}).status_code in (401, 403)
