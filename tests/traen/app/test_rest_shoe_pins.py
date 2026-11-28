"""The shoe table and the pins over REST (WP46 PR 2).

``GET /api/shoes`` carries the table "Which shoe for which run", and so does every route that changes a shoe, so
the card never shows a stale table. ``PUT /api/shoes/kinds/{kind}`` sets or removes the pin of one kind. The
answer to "set this planned run's shoe" carries an offer naming the kind exactly when the run has a kind that is
not ``test`` and the chosen shoe is not the table's shoe for that kind.
"""

from __future__ import annotations

import pytest

from tests.traen.app.test_rest_shoes import _add
from tests.traen.plan_seed import seed_week
from tests.traen.shoe_fixtures import WEEK
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.shoes.pick_job import store_job_pick
from traen.shoes.rules import RuleRow
from traen.shoes.store import session_content_hash, shoes_fingerprint

pytestmark = pytest.mark.usefixtures("copenhagen_midday")

EASY = "s_easy000042"


def _table(listing: dict) -> dict[str, dict]:
    return {row["kind"]: row for row in listing["table"]}


def _job_pick(athlete_id, shoe_id: str, row: str = "easy") -> None:
    """The job's pick on the easy session, as the sweep leaves it."""
    import uuid

    from sqlalchemy import select

    from traen.db.coach_models import PlanSession

    with use_athlete(athlete_id), open_session() as s:
        session = s.execute(select(PlanSession).where(PlanSession.id == EASY)).scalar_one()
        store_job_pick(s, EASY, uuid.UUID(shoe_id), RuleRow(row), session_content_hash(session),
                       shoes_hash=shoes_fingerprint(s))


def test_the_table_comes_back_from_the_list_and_every_shoe_write(client, alice):
    assert client.get("/api/shoes").json()["table"] == []  # no shoe: no table to show
    daily = _add(client)
    assert _table(daily)["long"]["shoe"]["id"] == daily["id"]  # the add answers with the table
    cushion = _add(client, name="Soft pair", shoe_type="max_cushion")
    assert _table(cushion)["easy"]["shoe"]["id"] == cushion["id"]
    changed = client.patch(f"/api/shoes/{cushion['id']}", json={"retired": True}).json()
    assert changed["id"] == cushion["id"] and changed["retired"]
    assert _table(changed)["easy"]["shoe"]["id"] == daily["id"]
    assert _table(changed)["easy"]["stand_in"] == "Stand-in: you have no active max-cushion shoe"
    listed = client.get("/api/shoes").json()
    assert listed["table"] == changed["table"]


def test_a_pin_is_set_replaced_and_removed_and_each_answer_carries_the_table(client, alice):
    daily = _add(client)
    race = _add(client, name="Fast pair", shoe_type="race")
    r = client.put("/api/shoes/kinds/easy", json={"shoe_id": race["id"]})
    assert r.status_code == 200, r.text
    easy = _table(r.json())["easy"]
    assert (easy["shoe"]["id"], easy["set_by_you"]) == (race["id"], True)
    easy = _table(client.put("/api/shoes/kinds/easy", json={"shoe_id": daily["id"]}).json())["easy"]
    assert (easy["shoe"]["id"], easy["set_by_you"]) == (daily["id"], True)
    easy = _table(client.put("/api/shoes/kinds/easy", json={"shoe_id": None}).json())["easy"]
    assert (easy["shoe"]["id"], easy["set_by_you"], easy["stand_in"]) == (
        daily["id"], False, "Stand-in: you have no active max-cushion shoe")
    assert client.get("/api/shoes").json()["table"] == client.put(
        "/api/shoes/kinds/easy", json={"shoe_id": None}).json()["table"]


@pytest.mark.parametrize(("kind", "status"), [("test", 422), ("only_shoe", 422), ("sprint", 404)])
def test_a_kind_that_cannot_be_pinned_is_refused_with_a_sentence(client, alice, kind, status):
    shoe = _add(client)
    r = client.put(f"/api/shoes/kinds/{kind}", json={"shoe_id": shoe["id"]})
    assert r.status_code == status and r.json()["detail"]


def test_a_retired_shoe_cannot_be_pinned(client, alice):
    shoe = _add(client)
    client.patch(f"/api/shoes/{shoe['id']}", json={"retired": True})
    r = client.put("/api/shoes/kinds/easy", json={"shoe_id": shoe["id"]})
    assert r.status_code == 409 and r.json()["detail"]


def test_another_athletes_shoe_cannot_be_pinned(client, alice, monkeypatch):


    hers = _add(client)
    provision_user("bob-shoes@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "bob-shoes@example.com")
    assert client.put("/api/shoes/kinds/easy", json={"shoe_id": hers["id"]}).status_code == 404


# ── the offer ───────────────────────────────────────────────────────────────


def test_changing_a_job_picked_run_offers_its_kind_and_keeps_it(client, alice):
    with use_athlete(alice):
        seed_week(WEEK)
    cushion = _add(client, name="Soft pair", shoe_type="max_cushion")
    race = _add(client, name="Fast pair", shoe_type="race")
    _job_pick(alice, cushion["id"])

    r = client.put(f"/api/sessions/{EASY}/shoe", json={"shoe_id": race["id"]})
    assert r.status_code == 200, r.text
    answer = r.json()
    assert (answer["chosen_by"], answer["rule_row"]) == ("athlete", "easy")
    assert answer["offer"] == {"kind": "easy", "label": "Easy run", "shoe_id": race["id"],
                               "sentence": "Use Fast pair for every Easy run"}

    taken = client.put("/api/shoes/kinds/easy", json={"shoe_id": race["id"]}).json()
    assert _table(taken)["easy"]["shoe"]["id"] == race["id"]
    # Now the run's shoe is the table's: setting it again offers nothing.
    assert client.put(f"/api/sessions/{EASY}/shoe", json={"shoe_id": race["id"]}).json()["offer"] is None


def test_no_offer_when_the_chosen_shoe_is_the_tables_or_none(client, alice):
    with use_athlete(alice):
        seed_week(WEEK)
    cushion = _add(client, name="Soft pair", shoe_type="max_cushion")
    _job_pick(alice, cushion["id"])
    confirm = client.put(f"/api/sessions/{EASY}/shoe", json={"shoe_id": cushion["id"]}).json()
    assert (confirm["rule_row"], confirm["offer"]) == ("easy", None)
    cleared = client.put(f"/api/sessions/{EASY}/shoe", json={"shoe_id": None}).json()
    assert (cleared["rule_row"], cleared["offer"]) == ("easy", None)


def test_no_offer_on_a_run_with_no_kind_or_a_test(client, alice):
    with use_athlete(alice):
        seed_week(WEEK)
    cushion = _add(client, name="Soft pair", shoe_type="max_cushion")
    race = _add(client, name="Fast pair", shoe_type="race")
    never_read = client.put(f"/api/sessions/{EASY}/shoe", json={"shoe_id": race["id"]}).json()
    assert (never_read["rule_row"], never_read["offer"]) == (None, None)

    client.put(f"/api/sessions/{EASY}/shoe", json={"shoe_id": None})
    with use_athlete(alice), open_session() as s:  # the row the athlete set: give it a test's kind by hand
        from sqlalchemy import update

        from traen.db.shoe_models import SessionShoe

        s.execute(update(SessionShoe).where(SessionShoe.session_id == EASY).values(rule_row="test"))
    test = client.put(f"/api/sessions/{EASY}/shoe", json={"shoe_id": cushion["id"]}).json()
    assert (test["rule_row"], test["offer"]) == ("test", None)
