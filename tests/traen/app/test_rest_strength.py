"""The Strength screen's page and the maxes typed in on it (``traen.pages.strength``, ``traen.app.strength_api``).
Invented lifts only."""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select

from tests.traen.activity_fixtures import add_activity, lifted_set
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.strength_models import StrengthMax
from traen.db.tenancy import provision_user
from traen.enums import SportType
from traen.timezone import athlete_today

SQUAT = "program:back-squat"


@pytest.fixture
def athlete(client, monkeypatch):
    """An athlete who squatted 21, 14 and 3 days ago."""
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    athlete_id = provision_user("dev@example.com")
    with use_athlete(athlete_id):
        today = athlete_today()
        for days_ago, load in ((21, 95), (14, 100), (3, 105)):
            _log(today - dt.timedelta(days=days_ago), [
                lifted_set(1, 60, 8, left=None), lifted_set(2, load, 5), lifted_set(3, load, 4),
                *(lifted_set(n, None, 12, title="Pull-up", exercise="pull-up")
                  for n in (4, 5)),
                lifted_set(6, 20, 8, title="Goblet split squat", exercise="split", side="each_side"),
                lifted_set(7, 20, 10, title="Bike warm-up", exercise="warm"),
            ])
    return athlete_id


def _log(day: dt.date, sets: list[dict]) -> None:
    with open_session() as s:
        add_activity(s, dt.datetime.combine(day, dt.time(12), dt.timezone.utc), sport=SportType.STRENGTH, minutes=45,
                     key=f"strength-{day}", provider="manual", generated_by="dashboard", title="Strength",
                     strength_sets=sets)


def _rows(client) -> dict[str, dict]:
    response = client.get("/api/strength")
    assert response.status_code == 200
    return {row["key"]: row for row in response.json()["exercises"]}


def _type(client, **changes):
    today = dt.date.fromisoformat(client.get("/api/strength").json()["today"])
    return client.post("/api/strength/maxes", json={
        "exercise": SQUAT, "load": 130, "unit": "kg", "reps": 1, "lifted_on": today.isoformat(), **changes})


def test_the_page_lists_each_exercise_with_its_rep_max_and_its_sessions(client, athlete):
    rows = _rows(client)
    assert set(rows) == {SQUAT, "program:pull-up", "program:split"}, "a warm-up is no exercise"
    squat, pull, split = rows[SQUAT], rows["program:pull-up"], rows["program:split"]
    assert (squat["body_part"], pull["body_part"], split["body_part"]) == ("lower", "upper", "lower")
    assert [day["sets"] for day in squat["sessions"]] == ["60 kg × 8 · 105 kg × 5, 4", "60 kg × 8 · 100 kg × 5, 4",
                                                            "60 kg × 8 · 95 kg × 5, 4"]
    assert [day["top"] for day in squat["sessions"]] == [105, 100, 95]
    assert (pull["sessions"][0]["sets"], split["sessions"][0]["sets"]) == ("12, 12 reps", "20 kg × 8 a side")
    assert 105 < squat["one"]["low"] < squat["one"]["load"] < squat["one"]["high"]
    assert squat["three"]["load"] < squat["one"]["load"]
    assert (squat["est_from"], squat["tested"], squat["best"]["load"], len(squat["curve"])) == ("stated", None, 105, 3)
    assert pull["one"] is None and not pull["estimated"] and not split["estimated"]


def test_a_test_is_offered_for_a_lift_whose_estimate_is_recent(client, athlete):
    rows = _rows(client)
    test = rows[SQUAT]["test"]
    assert [step["reps"] for step in test["warm_up"]] == [5, 3, 2]
    assert test["first"] == pytest.approx(0.9 * rows[SQUAT]["one"]["load"], abs=1.3)
    assert rows["program:split"]["test"] is None
    with use_athlete(athlete):
        # Heavy ten months ago, since then light sets that say nothing of a max: the estimate is an old one.
        for days_ago, load, reps in ((300, 200, 5), (293, 200, 5), (12, 60, 20), (5, 60, 20)):
            _log(athlete_today() - dt.timedelta(days=days_ago),
                 [lifted_set(1, load, reps, title="Leg press", exercise="press")])
    press = _rows(client)["program:press"]
    assert press["testable"] and press["one"] and press["test"] is None


def test_a_typed_max_moves_the_estimate_and_can_be_taken_back(client, athlete):
    before = _rows(client)[SQUAT]
    response = _type(client)
    assert response.status_code == 201
    after = _rows(client)[SQUAT]
    assert after["tested"]["load"] == after["best"]["load"] == 130
    assert after["est_from"] == "tested" and after["one"]["load"] > before["one"]["load"]
    assert [typed["id"] for typed in after["maxes"]] == [response.json()["id"]]

    assert client.delete(f"/api/strength/maxes/{response.json()['id']}").status_code == 204
    assert _rows(client)[SQUAT] == before
    assert client.delete(f"/api/strength/maxes/{response.json()['id']}").status_code == 404
    with use_athlete(athlete), open_session() as s:
        assert s.scalars(select(StrengthMax)).one().withdrawn_at is not None, "withdrawn, never deleted"


def test_a_max_typed_again_for_the_same_day_and_reps_replaces_the_first(client, athlete):
    _type(client, load=133)
    _type(client, load=130)
    _type(client, load=120, reps=3)
    assert [(typed["load"], typed["reps"]) for typed in _rows(client)[SQUAT]["maxes"]] == [(120, 3), (130, 1)]


@pytest.mark.parametrize("changes, status, code", [
    ({"exercise": "program:unknown"}, 404, "NO_SUCH_EXERCISE"),
    ({"exercise": "program:pull-up"}, 404, "NO_SUCH_EXERCISE"),
    ({"reps": 6}, 422, "INVALID_REQUEST"), ({"load": 0.1}, 422, "INVALID_REQUEST"),
    ({"unit": "stone"}, 422, "INVALID_REQUEST"),
    ({"lifted_on": "2999-01-01"}, 422, "MAX_DAY"), ({"lifted_on": "0202-12-01"}, 422, "MAX_DAY"),
])
def test_a_max_that_could_not_be_read_is_refused(client, athlete, changes, status, code):
    refused = _type(client, **changes)
    assert (refused.status_code, refused.json()["code"]) == (status, code)
    assert _rows(client)[SQUAT]["maxes"] == []


def test_a_max_is_its_athletes_own(client, athlete, monkeypatch):
    typed = _type(client).json()["id"]
    provision_user("other@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "other@example.com")
    assert client.get("/api/strength").json()["exercises"] == []
    assert client.delete(f"/api/strength/maxes/{typed}").status_code == 404
