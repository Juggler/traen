"""The per-athlete pull through the stored Garmin key (WORKLOG D219, D272, D290), with fake clients:
the key is the one route, a row holding only the retired sign-in is not one, a refused key is a
failed sign-in the feed check sees, and the 24-hour token is kept between pulls."""

from __future__ import annotations

import base64
import datetime as dt
import json

import httpx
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


def _jwt(ends: dt.datetime) -> str:
    """An invented token shaped like Garmin's: a JWT whose ``exp`` claim is ``ends``."""
    claims = base64.urlsafe_b64encode(json.dumps({"exp": int(ends.timestamp())}).encode()).decode().rstrip("=")
    return f"eyJhbGciOiJub25lIn0.{claims}.c2ln"


_FRESH = _jwt(dt.datetime.now(dt.UTC) + dt.timedelta(hours=24))


class _FakePersonalClient:
    made: list = []

    def __init__(self, key, *, token=None, relay_url=None):
        self.key = key
        self.relay_url = relay_url
        self.given = token
        self.token = token or _FRESH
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


def test_a_row_without_a_key_is_not_a_route():
    """The second athlete's row after D272: the sign-in gone, no key. The pull says Garmin is not
    connected."""
    aid = provision_user("athlete@example.com")
    with use_athlete(aid):
        with open_session() as s:
            s.execute(text("INSERT INTO garmin_credentials (updated_at) VALUES ('2026-12-01T00:00:00Z')"))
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

    def _refuse(key, **kw):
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

    def _unreachable(key, **kw):
        raise PersonalApiError("Garmin's token endpoint answered 503")

    monkeypatch.setattr(service.personal_api, "PersonalApiClient", _unreachable)
    monkeypatch.setattr(service, "_record_sign_in_failure", lambda exc, days: recorded.append(type(exc).__name__))
    aid = provision_user("athlete@example.com")
    _store_key(aid)
    with use_athlete(aid):
        with pytest.raises(service.GarminAuthError, match="answered 503"):
            service.sync_current_athlete()
    assert recorded == ["PersonalApiError"]


def test_a_kept_token_is_read_with_and_a_new_one_is_kept():
    """Hourly syncs (D286) exchanged the key 24 times a day; the token lasts 24 hours (D290)."""
    aid = provision_user("athlete@example.com")
    _store_key(aid)
    with use_athlete(aid):
        service.sync_current_athlete()
        with open_session() as s:
            assert store.get_token(s) == _FRESH
        service.sync_current_athlete()
    first, second = _FakePersonalClient.made
    assert (first.given, second.given) == (None, _FRESH)


def test_the_relay_is_handed_to_the_client():
    aid = provision_user("athlete@example.com")
    _store_key(aid)
    with use_athlete(aid):
        with open_session() as s:
            store.put_relay_url(s, url="https://script.google.com/macros/s/AKfycbInvented123/exec")
        service.sync_current_athlete()
    assert _FakePersonalClient.made[0].relay_url == "https://script.google.com/macros/s/AKfycbInvented123/exec"


def _refused_by_garmin():
    """What a data call Garmin answered 401 raises through the pipeline: an error caused by it."""
    request = httpx.Request("GET", "https://example.invalid/activity")
    try:
        raise httpx.HTTPStatusError("401", request=request, response=httpx.Response(401, request=request))
    except httpx.HTTPStatusError as exc:
        raise RuntimeError("the listing failed") from exc


def test_a_kept_token_garmin_stopped_taking_is_replaced_and_the_pull_runs_again(monkeypatch):
    """A kept token Garmin refused before its end (a key rotated in Garmin Connect) failed every pull
    until it ran out (review of D290); the pull asks for a new one and reads again."""
    kept = _jwt(dt.datetime.now(dt.UTC) + dt.timedelta(hours=20))

    class _RefusesTheKept(_FakeSyncService):
        def sync(self, garmin_client, days=None):
            if garmin_client.token == kept:
                _refused_by_garmin()
            return super().sync(garmin_client, days)

    monkeypatch.setattr(service, "SyncService", _RefusesTheKept)
    aid = provision_user("athlete@example.com")
    _store_key(aid)
    with use_athlete(aid):
        with open_session() as s:
            store.put_token(s, key="pk-live", token=kept, expires_at=dt.datetime.now(dt.UTC) + dt.timedelta(hours=20))
        assert service.sync_current_athlete()["new_activities"] == 2
        with open_session() as s:
            assert store.get_token(s) == _FRESH
    assert [c.given for c in _FakePersonalClient.made] == [kept, None]


def test_a_new_token_garmin_refuses_is_dropped_and_not_asked_for_again(monkeypatch):
    class _Refusing(_FakeSyncService):
        def sync(self, garmin_client, days=None):
            _refused_by_garmin()

    monkeypatch.setattr(service, "SyncService", _Refusing)
    aid = provision_user("athlete@example.com")
    _store_key(aid)
    with use_athlete(aid):
        with pytest.raises(RuntimeError):
            service.sync_current_athlete()
        with open_session() as s:
            assert store.get_token(s) is None
    assert len(_FakePersonalClient.made) == 1


def test_a_pull_that_failed_otherwise_keeps_the_token(monkeypatch):
    class _Failing(_FakeSyncService):
        def sync(self, garmin_client, days=None):
            raise RuntimeError("the listing failed")

    monkeypatch.setattr(service, "SyncService", _Failing)
    aid = provision_user("athlete@example.com")
    _store_key(aid)
    with use_athlete(aid):
        with pytest.raises(RuntimeError):
            service.sync_current_athlete()
        with open_session() as s:
            assert store.get_token(s) == _FRESH
