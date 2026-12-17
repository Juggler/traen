"""The Profile card's Garmin surface (WORKLOG D219, D272, D290): GET /api/garmin says the route and the
key's dates, PUT /api/garmin/key stores a key Garmin takes, refuses one Garmin refuses, and never
hands the key back; PUT and DELETE /api/garmin/relay store and remove the token relay, whose address
is never handed back either."""

from __future__ import annotations

import datetime as dt

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import text

from traen.app.server import build_app
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.garmin import personal_api, store
from traen.timezone import athlete_today

_KEY = Fernet.generate_key().decode()
_SECRET = "pk-0123456789-secret"
_RELAY = "https://script.google.com/macros/s/AKfycbInventedDeployment123/exec"
_TOKEN = "eyJhbGciOiJub25lIn0.eyJleHAiOjQxMDI0NDQ4MDB9.c2ln"  # an invented JWT, exp 2100-01-01


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("GARMIN_VAULT_KEY", _KEY)
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    with TestClient(build_app()) as c:
        c.athlete_id = aid
        yield c


def _check(monkeypatch, outcome, asked: list | None = None):
    def fake(key, *, relay_url=None):
        assert key == _SECRET
        if asked is not None:
            asked.append(relay_url)
        if outcome is not None:
            raise outcome
        return _TOKEN

    monkeypatch.setattr(personal_api, "check_key", fake)


def _check_relay(monkeypatch, outcome):
    def fake(key, relay_url):
        assert (key, relay_url) == (_SECRET, _RELAY)
        if outcome is not None:
            raise outcome
        return _TOKEN

    monkeypatch.setattr(personal_api, "check_relay", fake)


def _store_key(client):
    with use_athlete(client.athlete_id), open_session() as s:
        store.put_api_key(s, key=_SECRET, expires_on=None)


def test_no_garmin_at_all(client):
    body = client.get("/api/garmin").json()
    assert body == {
        "route": "none", "key": None, "relay": None, "create_key_url": personal_api.CREATE_KEY_URL, "check": None,
    }


def test_a_stored_key_is_the_route_and_is_never_handed_back(client, monkeypatch):
    _check(monkeypatch, None)
    expires = athlete_today() + dt.timedelta(days=365)
    r = client.put("/api/garmin/key", json={"key": _SECRET, "expires_on": expires.isoformat()})
    assert r.status_code == 200
    body = r.json()
    assert body["check"] == "accepted" and body["route"] == "key"
    assert body["key"] == {
        "saved_on": athlete_today().isoformat(),
        "expires_on": expires.isoformat(),
        "expires_in_days": 365,
    }
    assert _SECRET not in r.text
    body = client.get("/api/garmin").json()
    assert body["route"] == "key" and body["check"] is None
    with use_athlete(client.athlete_id), open_session() as s:
        assert store.get_api_key(s) == _SECRET


def test_a_row_without_a_key_reads_as_not_connected(client):
    with use_athlete(client.athlete_id), open_session() as s:
        s.execute(text("INSERT INTO garmin_credentials (updated_at) VALUES ('x')"))
    assert client.get("/api/garmin").json()["route"] == "none"


def test_a_refused_key_is_not_stored(client, monkeypatch):
    _check(monkeypatch, personal_api.KeyRefused("Garmin refused the key (401)"))
    r = client.put("/api/garmin/key", json={"key": _SECRET, "expires_on": None})
    assert r.status_code == 422
    assert "did not accept" in r.json()["detail"] and _SECRET not in r.text
    with use_athlete(client.athlete_id), open_session() as s:
        assert store.get_api_key(s) is None


def test_a_key_garmin_could_not_be_asked_about_is_stored_unchecked(client, monkeypatch):
    _check(monkeypatch, personal_api.PersonalApiError("Garmin's token endpoint answered 503"))
    r = client.put("/api/garmin/key", json={"key": _SECRET, "expires_on": None})
    assert r.status_code == 200
    body = r.json()
    assert body["check"] == "unchecked" and body["route"] == "key"  # the next pull reads through it
    assert body["key"]["expires_on"] is None and body["key"]["expires_in_days"] is None


def test_a_past_expiry_and_a_short_key_are_refused_before_garmin_is_asked(client, monkeypatch):
    _check(monkeypatch, AssertionError("Garmin must not be asked"))
    past = (athlete_today() - dt.timedelta(days=1)).isoformat()
    assert client.put("/api/garmin/key", json={"key": _SECRET, "expires_on": past}).status_code == 422
    r = client.put("/api/garmin/key", json={"key": "pk-Xq7", "expires_on": None})
    assert r.status_code == 422 and "pk-Xq7" not in r.text
    assert client.put("/api/garmin/key", json={"key": _SECRET, "extra": 1}).status_code == 422
    # A key travels in a header: a paste slip outside printable ASCII is a 422, not a 500.
    for slip in ("pk-abcdef\u00e9gh", "pk-abc def-gh", "pk-abcdef\x00gh"):
        r = client.put("/api/garmin/key", json={"key": slip, "expires_on": None})
        assert r.status_code == 422 and "abcdef" not in r.text


def test_a_key_save_keeps_its_token_and_asks_through_a_stored_relay(client, monkeypatch):
    asked: list = []
    _check(monkeypatch, None, asked)
    with use_athlete(client.athlete_id), open_session() as s:
        store.put_relay_url(s, url=_RELAY)
    assert client.put("/api/garmin/key", json={"key": _SECRET, "expires_on": None}).status_code == 200
    assert asked == [_RELAY]
    with use_athlete(client.athlete_id), open_session() as s:
        assert store.get_token(s) == _TOKEN


def test_a_relay_that_answered_is_stored_and_never_handed_back(client, monkeypatch):
    _store_key(client)
    _check_relay(monkeypatch, None)
    r = client.put("/api/garmin/relay", json={"url": _RELAY})
    assert r.status_code == 200
    body = r.json()
    assert body["check"] == "accepted" and body["relay"] == {"saved_on": athlete_today().isoformat()}
    assert "AKfycb" not in r.text and _TOKEN not in r.text
    assert "AKfycb" not in client.get("/api/garmin").text
    with use_athlete(client.athlete_id), open_session() as s:
        assert (store.get_relay_url(s), store.get_token(s)) == (_RELAY, _TOKEN)
    r = client.delete("/api/garmin/relay")
    assert r.status_code == 200 and r.json()["relay"] is None
    with use_athlete(client.athlete_id), open_session() as s:
        assert store.get_relay_url(s) is None and store.get_api_key(s) == _SECRET


def test_a_relay_garmin_did_not_answer_just_now_is_stored_unchecked(client, monkeypatch):
    _store_key(client)
    _check_relay(monkeypatch, personal_api.PersonalApiError("Garmin's token endpoint answered 500 to the relay"))
    r = client.put("/api/garmin/relay", json={"url": _RELAY})
    assert r.status_code == 200 and r.json()["check"] == "unchecked"
    with use_athlete(client.athlete_id), open_session() as s:
        assert store.get_relay_url(s) == _RELAY


@pytest.mark.parametrize(
    ("outcome", "says"),
    [
        (personal_api.RelayError("the relay's address answers something other than traen's script"), "didn't answer"),
        # The owner's first set-up, 12-17: deployed for signed-in users, which Google answers 401.
        (personal_api.RelayNotPublic("the relay answered 401: it is not deployed for anyone"), "Who has access"),
        (personal_api.KeyRefused("Garmin refused the key (401)"), "Garmin"),
    ],
)
def test_a_failed_relay_or_a_refused_key_stores_nothing(client, monkeypatch, outcome, says):
    _store_key(client)
    _check_relay(monkeypatch, outcome)
    r = client.put("/api/garmin/relay", json={"url": _RELAY})
    assert r.status_code == 422 and "AKfycb" not in r.text and says in r.json()["detail"]
    with use_athlete(client.athlete_id), open_session() as s:
        assert store.get_relay_url(s) is None


def test_a_relay_elsewhere_or_without_a_key_is_refused_before_it_is_asked(client, monkeypatch):
    _check_relay(monkeypatch, AssertionError("the relay must not be asked"))
    assert client.put("/api/garmin/relay", json={"url": _RELAY}).status_code == 422  # no key yet
    _store_key(client)
    for elsewhere in (
        "https://script.google.com/macros/s/AKfycbInventedDeployment123/dev",
        "http://script.google.com/macros/s/AKfycbInventedDeployment123/exec",
        "https://example.com/macros/s/AKfycbInventedDeployment123/exec",
    ):
        r = client.put("/api/garmin/relay", json={"url": elsewhere})
        assert r.status_code == 422 and "Apps Script" in r.json()["detail"]
