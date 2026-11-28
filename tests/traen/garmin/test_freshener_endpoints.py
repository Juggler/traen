"""Step 6c: the internal freshener bridge — Bearer-gated refresh-set round-trip."""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from traen.app.server import build_app
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.garmin import store, tokens

_VAULT = Fernet.generate_key().decode()
_FRESHENER = "test-freshener-secret"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("GARMIN_VAULT_KEY", _VAULT)
    monkeypatch.setenv("FRESHENER_KEY", _FRESHENER)
    with TestClient(build_app()) as c:
        yield c


def _auth(key: str = _FRESHENER) -> dict:
    return {"Authorization": f"Bearer {key}"}


def _onboard(subject: str, *, di_client_id: str, di_refresh_token: str) -> str:
    aid = provision_user(subject)
    with use_athlete(aid), open_session() as s:
        store.put_credentials(s, email=f"{subject}@garmin.test", password="pw")
        store.update_token(
            s, tokens.make_di_blob(di_token="acc", di_refresh_token=di_refresh_token, di_client_id=di_client_id)
        )
    return str(aid)


def test_refresh_set_requires_the_bearer_key(client):
    assert client.get("/internal/garmin/refresh-set").status_code == 401
    assert client.get("/internal/garmin/refresh-set", headers=_auth("wrong")).status_code == 401
    # A header byte outside ASCII arrives as a non-ASCII str: still a 401, never a 500.
    assert client.get("/internal/garmin/refresh-set", headers={"Authorization": b"Bearer t\xe9st"}).status_code == 401


def test_refresh_set_lists_onboarded_athletes(client):
    a_alice = _onboard("alice@example.com", di_client_id="cid-a", di_refresh_token="rt-a")
    _onboard("bob@example.com", di_client_id="cid-b", di_refresh_token="rt-b")
    provision_user("carol@example.com")  # onboarded=no → excluded

    items = client.get("/internal/garmin/refresh-set", headers=_auth()).json()["items"]
    by_id = {i["athlete_id"]: i for i in items}
    assert len(items) == 2  # carol has no token
    assert by_id[a_alice]["di_client_id"] == "cid-a"
    assert by_id[a_alice]["di_refresh_token"] == "rt-a"


def test_apply_refresh_folds_rotated_tokens_back(client):
    a_alice = _onboard("alice@example.com", di_client_id="cid-a", di_refresh_token="rt-old")

    resp = client.post(
        "/internal/garmin/refresh-set",
        headers=_auth(),
        json=[{"athlete_id": a_alice, "di_token": "acc-new", "di_refresh_token": "rt-new", "di_client_id": "cid-a"}],
    )
    assert resp.status_code == 200 and resp.json()["applied"] == 1

    # the stored token now carries the rotated refresh token
    import uuid

    with use_athlete(uuid.UUID(a_alice)), open_session() as s:
        di = tokens.extract_di(store.get_credentials(s)["token"])
    assert di["di_refresh_token"] == "rt-new"


def test_endpoints_404_without_a_configured_key(monkeypatch):
    monkeypatch.setenv("GARMIN_VAULT_KEY", _VAULT)
    monkeypatch.delenv("FRESHENER_KEY", raising=False)
    with TestClient(build_app()) as c:
        assert c.get("/internal/garmin/refresh-set", headers=_auth()).status_code == 404
