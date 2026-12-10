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

    def record_failure(self, exc, *, days=None):
        pass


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


def test_a_first_sync_whose_sign_in_fails_records_a_failed_run_and_the_feed_check_fails(monkeypatch):
    """A first sync that failed at the Garmin sign-in left no `SyncRun`, so the feed check read a
    brand-new athlete and `traen doctor` said OK while nothing could ever sync."""
    from sqlalchemy import select

    from traen.analytics.sync_health import check_sync_health
    from traen.db.models import SyncRun
    from traen.sync.garmin_client import GarminAuthError
    from traen.sync.service import SyncService

    aid = provision_user("luka@example.com")
    with use_athlete(aid):
        service.onboard_current_athlete("g@garmin.test", "pw")

        def _refused(email, password, token_dir):
            raise GarminAuthError("Garmin rejected the stored credentials")

        monkeypatch.setattr(service, "create_garmin_client", _refused)
        monkeypatch.setattr(service, "SyncService", SyncService)
        with pytest.raises(GarminAuthError):
            service.sync_current_athlete()
        with open_session() as s:
            run = s.execute(select(SyncRun)).scalar_one()
            findings = check_sync_health(s).sync_findings
    assert (run.status, run.window_start == run.window_end) == ("failed", True)
    assert run.error == "GarminAuthError: Garmin rejected the stored credentials"
    assert [(f.code, f.severity) for f in findings] == [("SYNC_FAILING", "critical")]


# ── the Personal API route (WORKLOG D219) ───────────────────────────────────


class _FakePersonalClient:
    made: list = []

    def __init__(self, key):
        self.key = key
        self.closed = False
        _FakePersonalClient.made.append(self)

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _with_key_and_sign_in(aid):
    with use_athlete(aid):
        service.onboard_current_athlete("g@garmin.test", "pw")
        with open_session() as s:
            store.put_api_key(s, key="pk-live", expires_on=None)


def test_a_stored_key_is_not_used_until_the_route_is_live(monkeypatch):
    monkeypatch.setattr(service.personal_api, "PERSONAL_API_LIVE", False)  # the switch off (D233's reverse)
    _FakePersonalClient.made = []
    monkeypatch.setattr(service.personal_api, "PersonalApiClient", _FakePersonalClient)
    aid = provision_user("luka@example.com")
    _with_key_and_sign_in(aid)
    with use_athlete(aid):
        service.sync_current_athlete()
        with open_session() as s:
            creds = store.get_credentials(s)
    assert _FakePersonalClient.made == []  # the unofficial sign-in pulled
    assert _token_nonce(creds["token"]) == 2


def test_a_live_route_pulls_through_the_key_and_writes_no_token(monkeypatch):
    _FakePersonalClient.made = []
    monkeypatch.setattr(service.personal_api, "PersonalApiClient", _FakePersonalClient)
    monkeypatch.setattr(service.personal_api, "PERSONAL_API_LIVE", True)
    aid = provision_user("luka@example.com")
    _with_key_and_sign_in(aid)
    with use_athlete(aid):
        result = service.sync_current_athlete()
        with open_session() as s:
            creds = store.get_credentials(s)
    assert result["new_activities"] == 2
    assert [c.key for c in _FakePersonalClient.made] == ["pk-live"] and _FakePersonalClient.made[0].closed
    assert _token_nonce(creds["token"]) == 1  # the sign-in's token was neither used nor rotated


def test_a_refused_key_on_the_live_route_is_a_failed_sign_in(monkeypatch):
    from traen.garmin.personal_api import KeyRefused
    from traen.sync.garmin_client import GarminAuthError

    recorded = []

    def _refuse(key):
        raise KeyRefused("Garmin refused the key (401)")

    monkeypatch.setattr(service.personal_api, "PersonalApiClient", _refuse)
    monkeypatch.setattr(service.personal_api, "PERSONAL_API_LIVE", True)
    monkeypatch.setattr(service, "_record_sign_in_failure", lambda exc, days: recorded.append(type(exc).__name__))
    aid = provision_user("luka@example.com")
    with use_athlete(aid):
        with open_session() as s:
            store.put_api_key(s, key="pk-dead", expires_on=None)
        with pytest.raises(GarminAuthError, match="Profile screen"):
            service.sync_current_athlete()
    assert recorded == ["KeyRefused"]


def test_a_key_alone_is_a_route_only_while_the_switch_is_on(monkeypatch):
    monkeypatch.setattr(service.personal_api, "PERSONAL_API_LIVE", False)
    aid = provision_user("luka@example.com")
    with use_athlete(aid):
        with open_session() as s:
            store.put_api_key(s, key="pk-only", expires_on=None)
        with pytest.raises(service.GarminNotOnboarded):
            service.sync_current_athlete()
    monkeypatch.setattr(service.personal_api, "PERSONAL_API_LIVE", True)
    pulled = []
    monkeypatch.setattr(service, "_pull_with_key", lambda key, days: pulled.append(key) or {})
    with use_athlete(aid):
        service.sync_current_athlete()
    assert pulled == ["pk-only"]
