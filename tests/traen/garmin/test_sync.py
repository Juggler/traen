"""The per-athlete pull through the stored Garmin key (WORKLOG D219, D272), with fake clients: the
key is the one route, a row holding only the retired sign-in is not one, and a refused key is a
failed sign-in the feed check sees."""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text

from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.garmin import service, store

_VAULT_KEY = Fernet.generate_key().decode()


class _FakeSyncService:
    """Stands in for the real SyncService — no network, canned result."""

    def __init__(self, db, *, match_plan=False):
        pass

    def sync(self, garmin_client, days=None):
        return {"new_activities": 2, "transformed": 2, "wellness_days": 7, "transform_failed": 0}

    def record_failure(self, exc, *, days=None):
        pass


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


@pytest.fixture(autouse=True)
def _garmin_fakes(monkeypatch):
    monkeypatch.setenv("GARMIN_VAULT_KEY", _VAULT_KEY)
    _FakePersonalClient.made = []
    monkeypatch.setattr(service.personal_api, "PersonalApiClient", _FakePersonalClient)
    monkeypatch.setattr(service, "SyncService", _FakeSyncService)


def _store_key(aid, key="pk-live"):
    with use_athlete(aid):
        with open_session() as s:
            store.put_api_key(s, key=key, expires_on=None)


def test_a_stored_key_pulls_and_the_client_is_closed():
    aid = provision_user("athlete@example.com")
    _store_key(aid)
    with use_athlete(aid):
        result = service.sync_current_athlete()
    assert result["new_activities"] == 2
    assert [c.key for c in _FakePersonalClient.made] == ["pk-live"] and _FakePersonalClient.made[0].closed


def test_no_key_is_not_connected():
    aid = provision_user("athlete@example.com")
    with use_athlete(aid):
        with pytest.raises(service.GarminNotOnboarded, match="^no Garmin key stored$"):
            service.sync_current_athlete()
    assert _FakePersonalClient.made == []


def test_a_row_holding_only_the_retired_sign_in_is_not_a_route():
    """The second athlete's row after D272: an email, a password and a token, no key. The pull reads
    none of them and says Garmin is not connected."""
    aid = provision_user("athlete@example.com")
    with use_athlete(aid):
        with open_session() as s:
            s.execute(text(
                "INSERT INTO garmin_credentials (email_enc, password_enc, token_enc, token_version, updated_at) "
                "VALUES ('e', 'p', 't', 3, '2026-12-01T00:00:00Z')"
            ))
        with pytest.raises(service.GarminNotOnboarded):
            service.sync_current_athlete()
    assert _FakePersonalClient.made == []


def test_a_key_is_athlete_scoped():
    alice = provision_user("alice@example.com")
    bob = provision_user("bob@example.com")
    _store_key(alice)
    with use_athlete(bob):
        with pytest.raises(service.GarminNotOnboarded):
            service.sync_current_athlete()  # bob stored none and sees none of alice's


def test_a_refused_key_is_a_failed_sign_in_the_feed_check_sees(monkeypatch):
    """A first sync refused at the key exchange left no `SyncRun` before the failure was recorded, so the
    feed check read a brand-new athlete and `traen doctor` said OK while nothing could ever sync."""
    from sqlalchemy import select

    from traen.analytics.sync_health import check_sync_health
    from traen.db.models import SyncRun
    from traen.garmin.personal_api import KeyRefused
    from traen.sync.service import SyncService

    def _refuse(key):
        raise KeyRefused("Garmin refused the key (401)")

    monkeypatch.setattr(service.personal_api, "PersonalApiClient", _refuse)
    monkeypatch.setattr(service, "SyncService", SyncService)
    aid = provision_user("athlete@example.com")
    _store_key(aid, "pk-dead")
    with use_athlete(aid):
        with pytest.raises(service.GarminAuthError, match="Profile screen"):
            service.sync_current_athlete()
        with open_session() as s:
            run = s.execute(select(SyncRun)).scalar_one()
            findings = check_sync_health(s).sync_findings
    assert (run.status, run.window_start == run.window_end) == ("failed", True)
    assert run.error.startswith("KeyRefused")
    assert [(f.code, f.severity) for f in findings] == [("SYNC_FAILING", "critical")]


def test_an_unreachable_token_endpoint_is_a_failed_sign_in(monkeypatch):
    from traen.garmin.personal_api import PersonalApiError

    recorded = []

    def _unreachable(key):
        raise PersonalApiError("Garmin's token endpoint answered 503")

    monkeypatch.setattr(service.personal_api, "PersonalApiClient", _unreachable)
    monkeypatch.setattr(service, "_record_sign_in_failure", lambda exc, days: recorded.append(type(exc).__name__))
    aid = provision_user("athlete@example.com")
    _store_key(aid)
    with use_athlete(aid):
        with pytest.raises(service.GarminAuthError, match="answered 503"):
            service.sync_current_athlete()
    assert recorded == ["PersonalApiError"]
