"""The re-pick at once after a shoe or pin write (WP46 PR 2, the coordinator's follow-up).

After the athlete sets or removes a pin, or adds, edits, retires or brings back a shoe, the unconfirmed job
picks of runs not yet done are re-made in the same request, by the sweep's own no-call re-pick
(``pick_job.enqueue`` with ``repick_only``), so the pages read after the write show them, with no sweep in
between. Never a model call; the athlete's own picks and done runs are untouched; a failing re-pick never fails
the write (the sweep repairs it).
"""

from __future__ import annotations

import pytest
import time_machine
from fastapi.testclient import TestClient

from tests.traen.shoe_fixtures import (
    NOW,
    SUBJECT,
    _Client,
    _picks,
    _seeded,
    _sweep,
)
from traen.app.server import build_app
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.shoes import pick_job


@pytest.fixture(autouse=True)
def _midday():
    with time_machine.travel(NOW, tick=False):
        yield


@pytest.fixture
def athlete(monkeypatch):
    athlete_id = provision_user(SUBJECT)
    with use_athlete(athlete_id), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    return athlete_id


@pytest.fixture
def web():
    with TestClient(build_app()) as client:
        yield client


def _forbid_model(monkeypatch):
    """From here on, any model call fails the test (set after the seed, whose sweep asks the stand-in)."""
    async def _never(*args, **kwargs):
        raise AssertionError("the model must not be called")
    monkeypatch.setattr(pick_job, "name_rule_row", _never)


def _shown(web, session_id: str):
    shoe = web.get(f"/api/plan/sessions/{session_id}").json()["shoe"]
    return (shoe["shoe"] or {}).get("name"), shoe["chosen_by"]


def test_a_pin_shows_on_the_unconfirmed_runs_of_its_kind_at_once(athlete, web, monkeypatch):
    shoes = _seeded(athlete)
    _forbid_model(monkeypatch)
    assert _shown(web, "s_fri0000042") == ("Soft pair", "job")
    before = _picks(athlete)

    assert web.put("/api/shoes/kinds/easy", json={"shoe_id": str(shoes["race"])}).status_code == 200

    assert _shown(web, "s_fri0000042") == ("Fast pair", "job")  # no sweep in between
    assert _shown(web, "s_plus700043")[0] == "Grey pair"  # another kind: unchanged, still shown
    after = _picks(athlete)
    for untouched in ("s_today00042", "s_thu0000042", "s_sat0000042"):  # done, confirmed, the athlete's own
        assert after[untouched] == before[untouched]

    assert web.put("/api/shoes/kinds/easy", json={"shoe_id": None}).status_code == 200
    assert _shown(web, "s_fri0000042") == ("Soft pair", "job")


def test_a_retired_shoe_gives_its_runs_the_next_shoe_at_once(athlete, web, monkeypatch):
    shoes = _seeded(athlete)
    _forbid_model(monkeypatch)
    before = _picks(athlete)
    changed = web.patch(f"/api/shoes/{shoes['cushion']}", json={"retired": True})
    assert changed.status_code == 200, changed.text
    assert _shown(web, "s_fri0000042") == ("Grey pair", "job")
    after = _picks(athlete)
    assert after["s_today00042"] == before["s_today00042"]  # the done run keeps its shoe
    assert after["s_thu0000042"] == before["s_thu0000042"]  # the confirmed pick is the athlete's

    back = web.patch(f"/api/shoes/{shoes['cushion']}", json={"retired": False})
    assert back.status_code == 200
    assert _shown(web, "s_fri0000042") == ("Soft pair", "job")


def test_an_added_shoe_takes_its_runs_at_once(athlete, web, monkeypatch):
    _seeded(athlete)
    _forbid_model(monkeypatch)
    assert _shown(web, "s_plus700043") == ("Grey pair", "job")  # tempo: the daily shoe stands in
    added = web.post("/api/shoes", json={"name": "Quick pair", "shoe_type": "tempo"})
    assert added.status_code == 201, added.text
    assert _shown(web, "s_plus700043") == ("Quick pair", "job")


def test_a_failing_re_pick_does_not_fail_the_write(athlete, web, monkeypatch):
    shoes = _seeded(athlete)
    _forbid_model(monkeypatch)
    before = _picks(athlete)

    def _broken(db):
        raise RuntimeError("the re-pick broke")

    with monkeypatch.context() as m:
        m.setattr(pick_job, "active_candidates", _broken)
        r = web.put("/api/shoes/kinds/easy", json={"shoe_id": str(shoes["race"])})
    assert r.status_code == 200, r.text
    assert next(row for row in r.json()["table"] if row["kind"] == "easy")["shoe"]["name"] == "Fast pair"
    assert _picks(athlete) == before  # nothing half-written: the sweep re-makes them
    assert _shown(web, "s_fri0000042") == (None, None)  # hidden until the sweep, as before this change
    _sweep(_Client(lambda request: "easy"))  # the sweep repairs it, with no call
    assert _shown(web, "s_fri0000042") == ("Fast pair", "job")
