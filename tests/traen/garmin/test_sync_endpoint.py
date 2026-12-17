"""Step 6b: the dashboard refresh button — POST /api/sync, scoped + fail-closed, and behind the
athlete's pull lock (``sync_current_athlete`` holds it for every caller)."""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from traen.app.server import build_app
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.garmin import service, store

_KEY = Fernet.generate_key().decode()


class _FakePersonalClient:
    def __init__(self, key, *, token=None, relay_url=None):
        self.token = token or "aaa.bbb.ccc"

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


def _store_key():
    with open_session() as s:
        store.put_api_key(s, key="pk-test", expires_on=None)


class _FakeSyncService:
    def __init__(self, db, *, match_plan=False):
        pass

    def sync(self, garmin_client, days=None):
        return {"new_activities": 1, "transformed": 1, "wellness_days": 3, "transform_failed": 0}

    def record_failure(self, exc, *, days=None):
        pass


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("GARMIN_VAULT_KEY", _KEY)
    monkeypatch.setattr(service.personal_api, "PersonalApiClient", _FakePersonalClient)
    monkeypatch.setattr(service, "SyncService", _FakeSyncService)
    with TestClient(build_app()) as c:
        yield c


def test_sync_requires_a_key_then_succeeds(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")

    # no key stored → 409
    assert client.post("/api/sync").status_code == 409

    # a key stored (the Profile card), then the refresh button works
    from traen.db.context import use_athlete
    from traen.db.tenancy import resolve_athlete_id

    with use_athlete(resolve_athlete_id("dev@example.com")):
        _store_key()

    r = client.post("/api/sync")
    assert r.status_code == 200 and r.json()["new_activities"] == 1


def test_sync_unauthenticated_is_refused(client, monkeypatch):
    monkeypatch.delenv("DEV_SUBJECT", raising=False)
    assert client.post("/api/sync").status_code == 401


def _with_key(monkeypatch, subject: str = "dev@example.com"):
    """A provisioned athlete with a Garmin key stored, whom the route is called as."""
    from traen.db.context import use_athlete
    from traen.db.tenancy import resolve_athlete_id

    provision_user(subject)
    monkeypatch.setenv("DEV_SUBJECT", subject)
    athlete_id = resolve_athlete_id(subject)
    with use_athlete(athlete_id):
        _store_key()
    return athlete_id


def _counting_sync(monkeypatch, during=None) -> list:
    """Count the pulls that reach Garmin; ``during()`` runs inside one, while it holds the lock."""
    pulls: list[int | None] = []

    def sync(self, garmin_client, days=None):
        pulls.append(days)
        if during is not None and len(pulls) == 1:
            during()
        return {"new_activities": 0, "transformed": 0, "wellness_days": 0, "wellness_observed": 0,
                "transform_failed": 0}

    monkeypatch.setattr(_FakeSyncService, "sync", sync)
    return pulls


def test_a_second_pull_is_refused_while_one_holds_the_athletes_lock(client, monkeypatch):
    """WP31: the route pulled bare, so two refreshes (two tabs, or a refresh and the ``sync_now``
    tool) pulled Garmin at once from the server's one IP and raced each other's select-then-insert
    writes. The pull lock is ``sync_current_athlete``'s now: a pull that meets it is refused, as
    ``sync_now``'s is, with 423 (409 is "no key stored" to the dashboard)."""
    from traen.db.locks import athlete_pull_lock_key, is_held, try_hold_advisory_lock

    athlete_id = _with_key(monkeypatch)
    pulls = _counting_sync(monkeypatch)
    held = try_hold_advisory_lock(athlete_pull_lock_key(athlete_id), what="test")
    try:
        r = client.post("/api/sync")
        assert r.status_code == 423
        assert "already running" in r.json()["detail"]
        assert pulls == []  # refused before any Garmin call
    finally:
        held.release()
    assert client.post("/api/sync").status_code == 200  # the lock gone, the next pull runs
    assert pulls == [None]
    assert not is_held(athlete_pull_lock_key(athlete_id))


def test_the_route_is_refused_while_the_sync_now_tool_pulls(client, monkeypatch):
    from traen.app import tools
    from traen.app.surface import use_tool_caller
    from traen.db.tenancy import use_subject

    _with_key(monkeypatch)
    statuses: list[int] = []
    pulls = _counting_sync(monkeypatch, during=lambda: statuses.append(client.post("/api/sync").status_code))
    with use_subject("dev@example.com"), use_tool_caller("mcp"):
        out = tools.sync_now()
    assert statuses == [423] and pulls == [None]
    assert out["new_activities"] == []


def test_the_sync_now_tool_is_refused_while_the_route_pulls(client, monkeypatch):
    from traen.app import tools
    from traen.app.surface import use_tool_caller
    from traen.app.tools.sync import SyncRefused
    from traen.db.tenancy import use_subject

    _with_key(monkeypatch)
    refusals: list[str] = []

    def tool_call():
        with use_subject("dev@example.com"), use_tool_caller("mcp"), pytest.raises(SyncRefused) as refused:
            tools.sync_now()
        refusals.append(str(refused.value))

    pulls = _counting_sync(monkeypatch, during=tool_call)
    assert client.post("/api/sync").status_code == 200
    assert pulls == [None]
    assert refusals == [
        "sync refused: a pull for this athlete is already running. Wait a minute, then "
        "recent_activities lists what it brought"
    ]


def test_the_pull_lock_is_released_after_a_garmin_error(client, monkeypatch):
    from traen.db.locks import athlete_pull_lock_key, is_held
    from traen.garmin.personal_api import KeyRefused

    athlete_id = _with_key(monkeypatch)
    pulls = _counting_sync(monkeypatch)

    def refused(key, **kw):
        raise KeyRefused("Garmin refused the key (401)")

    with monkeypatch.context() as m:
        m.setattr(service.personal_api, "PersonalApiClient", refused)
        m.setattr(service, "_record_sign_in_failure", lambda exc, days: None)
        assert client.post("/api/sync").status_code == 502
    assert not is_held(athlete_pull_lock_key(athlete_id))
    assert client.post("/api/sync").status_code == 200
    assert pulls == [None]


def test_a_repull_is_capped_where_the_sync_now_tool_caps_it(client, monkeypatch):
    """``?days=`` took up to a year. Every day of it costs five Garmin wellness calls since the
    re-fetch (bug hunt WP5), so a year was some 1 830 calls inside one HTTP request. The route
    takes the ``sync_now`` tool's bound: a deeper repair is the operator's (``traen sync
    --days``)."""
    from traen.app.tools.sync import MAX_REPULL_DAYS
    from traen.db.context import use_athlete
    from traen.db.tenancy import resolve_athlete_id

    asked: list[int | None] = []

    def sync(self, garmin_client, days=None):
        asked.append(days)
        return {"new_activities": 0, "transformed": 0, "wellness_days": days or 0, "transform_failed": 0}

    monkeypatch.setattr(_FakeSyncService, "sync", sync)
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    with use_athlete(resolve_athlete_id("dev@example.com")):
        _store_key()

    assert client.post(f"/api/sync?days={MAX_REPULL_DAYS + 1}").status_code == 422
    assert client.post("/api/sync?days=365").status_code == 422
    assert client.post(f"/api/sync?days={MAX_REPULL_DAYS}").status_code == 200
    assert client.post("/api/sync").status_code == 200  # the incremental pull, as before
    assert asked == [MAX_REPULL_DAYS, None]
