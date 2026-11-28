"""Step 6b: per-user onboard + sync — token write-back + scoping, with a fake client."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.garmin import service, store

_KEY = Fernet.generate_key().decode()


class _FakeClient:
    pass


class _FakeSyncService:
    """Stands in for the real SyncService — no network, canned result."""

    def __init__(self, db, *, match_plan=False):
        pass

    def sync(self, garmin_client, days=None):
        return {"new_activities": 2, "transformed": 2, "wellness_days": 7, "transform_failed": 0}


def _token_nonce(token_blob: str) -> int:
    """The `tok` counter inside the stored files-map blob."""
    files = json.loads(token_blob)  # {filename: text}
    return json.loads(files["garmin_tokens.json"])["tok"]


@pytest.fixture(autouse=True)
def _garmin_fakes(monkeypatch):
    monkeypatch.setenv("GARMIN_VAULT_KEY", _KEY)
    calls = {"n": 0}

    def _fake_create(email, password, token_dir):
        # Simulate garth writing/rotating a token file into the token dir.
        calls["n"] += 1
        (Path(token_dir) / "garmin_tokens.json").write_text(
            f'{{"tok": {calls["n"]}, "email": "{email}"}}', encoding="utf-8"
        )
        return _FakeClient()

    monkeypatch.setattr(service, "create_garmin_client", _fake_create)
    monkeypatch.setattr(service, "SyncService", _FakeSyncService)


def test_onboard_stores_credentials_and_token():
    aid = provision_user("luka@example.com")
    with use_athlete(aid):
        service.onboard_current_athlete("g@garmin.test", "pw")
        with open_session() as s:
            creds = store.get_credentials(s)
    assert creds["email"] == "g@garmin.test"
    assert _token_nonce(creds["token"]) == 1  # minted token stored


def test_sync_pulls_and_writes_back_the_rotated_token():
    aid = provision_user("luka@example.com")
    with use_athlete(aid):
        service.onboard_current_athlete("g@garmin.test", "pw")
        result = service.sync_current_athlete()
        with open_session() as s:
            creds = store.get_credentials(s)
    assert result["new_activities"] == 2
    assert _token_nonce(creds["token"]) == 2  # the pull's create-client rotated the token; it was re-persisted


def test_sync_without_onboarding_raises():
    aid = provision_user("luka@example.com")
    with use_athlete(aid):
        with pytest.raises(service.GarminNotOnboarded):
            service.sync_current_athlete()


def test_credentials_and_sync_are_athlete_scoped():
    a_alice = provision_user("alice@example.com")
    a_bob = provision_user("bob@example.com")
    with use_athlete(a_alice):
        service.onboard_current_athlete("alice@garmin.test", "pw")
    with use_athlete(a_bob):
        with pytest.raises(service.GarminNotOnboarded):
            service.sync_current_athlete()  # bob never onboarded — sees none of alice's creds
