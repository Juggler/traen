"""The Profile card's Garmin surface (WORKLOG D219): GET /api/garmin says the route and the key's
dates, PUT /api/garmin/key stores a key Garmin takes, refuses one Garmin refuses, and never hands
the key back."""

from __future__ import annotations

import datetime as dt

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from traen.app.server import build_app
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.garmin import personal_api, store
from traen.timezone import athlete_today

_KEY = Fernet.generate_key().decode()
_SECRET = "pk-0123456789-secret"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("GARMIN_VAULT_KEY", _KEY)
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    with TestClient(build_app()) as c:
        c.athlete_id = aid
        yield c


def _check(monkeypatch, outcome):
    def fake(key):
        assert key == _SECRET
        if outcome is not None:
            raise outcome

    monkeypatch.setattr(personal_api, "check_key", fake)


def test_no_garmin_at_all(client):
    body = client.get("/api/garmin").json()
    assert body == {"route": "none", "key": None, "create_key_url": personal_api.CREATE_KEY_URL, "check": None}


def test_the_sign_in_is_the_route_until_a_key_is_live(client, monkeypatch):
    monkeypatch.setattr(personal_api, "PERSONAL_API_LIVE", False)  # the state before the switch (D233)
    with use_athlete(client.athlete_id), open_session() as s:
        store.put_credentials(s, email="g@garmin.test", password="pw")
    assert client.get("/api/garmin").json()["route"] == "sign_in"

    _check(monkeypatch, None)
    expires = athlete_today() + dt.timedelta(days=365)
    r = client.put("/api/garmin/key", json={"key": _SECRET, "expires_on": expires.isoformat()})
    assert r.status_code == 200
    body = r.json()
    assert body["check"] == "accepted" and body["route"] == "sign_in"
    assert body["key"] == {
        "saved_on": athlete_today().isoformat(),
        "expires_on": expires.isoformat(),
        "expires_in_days": 365,
        "in_use": False,
    }
    assert _SECRET not in r.text

    monkeypatch.setattr(personal_api, "PERSONAL_API_LIVE", True)
    body = client.get("/api/garmin").json()
    assert body["route"] == "key" and body["key"]["in_use"] is True
    with use_athlete(client.athlete_id), open_session() as s:
        assert store.get_credentials(s)["api_key"] == _SECRET


def test_a_refused_key_is_not_stored(client, monkeypatch):
    _check(monkeypatch, personal_api.KeyRefused("Garmin refused the key (401)"))
    r = client.put("/api/garmin/key", json={"key": _SECRET, "expires_on": None})
    assert r.status_code == 422
    assert "did not accept" in r.json()["detail"] and _SECRET not in r.text
    with use_athlete(client.athlete_id), open_session() as s:
        assert store.get_credentials(s) is None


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
