"""The /api/notifications surface: fail-closed while unconfigured, idempotent
device registration, the switches, the test send — all RLS-scoped."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from py_vapid.utils import b64urlencode

from tests.traen.notifications.helpers import capture_sends, configure_push, device_keys
from traen.app.server import build_app
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.notifications import store

EMAIL = "dev@example.com"
ENDPOINT = "https://web.push.apple.com/QAbc"


@pytest.fixture
def client(monkeypatch):
    provision_user(EMAIL)
    monkeypatch.setenv("DEV_SUBJECT", EMAIL)
    with TestClient(build_app()) as c:
        yield c


def _subscription(endpoint=ENDPOINT, **over):
    return {"endpoint": endpoint, "keys": device_keys(), "user_agent": "Mozilla/5.0 (iPhone) Safari", **over}


def test_unconfigured_reads_honestly_and_refuses_devices(client):
    st = client.get("/api/notifications").json()
    assert st["configured"] is False and st["vapid_public_key"] is None
    # The two kinds a live producer sends: a check-in, a plan change.
    assert [(k["id"], k["label"]) for k in st["kinds"]] == [("question", "Check-ins"), ("plan_change", "Plan changes")]
    assert all(k["enabled"] and k["description"] for k in st["kinds"])
    assert not any("coach" in (k["label"] + k["description"]).lower() for k in st["kinds"])
    assert st["devices"] == [] and st["recent"] == []

    assert client.post("/api/notifications/subscriptions", json=_subscription()).status_code == 409
    assert client.post("/api/notifications/test").status_code == 409
    # The switches are the athlete's regardless — flipping one needs no server key.
    st = client.put("/api/notifications/preferences", json={"plan_change": False}).json()
    assert {k["id"]: k["enabled"] for k in st["kinds"]}["plan_change"] is False


def test_registering_a_device_is_idempotent_per_endpoint(client, monkeypatch):
    configure_push(monkeypatch)
    st = client.get("/api/notifications").json()
    assert st["configured"] is True and len(st["vapid_public_key"]) == 87

    r1 = client.post("/api/notifications/subscriptions", json=_subscription())
    assert r1.status_code == 201
    dev = r1.json()
    assert dev["id"].startswith("ps_") and dev["user_agent"].startswith("Mozilla")

    r2 = client.post("/api/notifications/subscriptions", json=_subscription(user_agent=None))
    assert r2.status_code == 201 and r2.json()["id"] == dev["id"]  # re-post = refresh, not a second device
    assert len(client.get("/api/notifications").json()["devices"]) == 1

    # A second endpoint is a second device; an old one can be forgotten.
    r3 = client.post("/api/notifications/subscriptions", json=_subscription("https://fcm.googleapis.com/x"))
    assert r3.status_code == 201 and r3.json()["id"] != dev["id"]
    assert client.delete(f"/api/notifications/subscriptions/{dev['id']}").status_code == 204
    assert client.delete(f"/api/notifications/subscriptions/{dev['id']}").status_code == 404
    assert client.delete("/api/notifications/subscriptions/nope").status_code == 400
    assert [d["id"] for d in client.get("/api/notifications").json()["devices"]] == [r3.json()["id"]]


def test_a_malformed_subscription_is_refused(client, monkeypatch):
    configure_push(monkeypatch)
    bad = _subscription()
    bad["keys"]["auth"] = "c2hvcnQ"  # "short" — not 16 bytes
    r = client.post("/api/notifications/subscriptions", json=bad)
    assert r.status_code == 422 and "auth" in r.json()["detail"]
    r = client.post("/api/notifications/subscriptions", json=_subscription("http://plain.example/x"))
    assert r.status_code == 422 and "https" in r.json()["detail"]
    off_curve = _subscription()
    off_curve["keys"]["p256dh"] = b64urlencode(b"\x04" + b"\x01" * 64)  # 65 bytes, 0x04, no P-256 point
    r = client.post("/api/notifications/subscriptions", json=off_curve)
    assert r.status_code == 422 and "p256dh" in r.json()["detail"]
    assert client.get("/api/notifications").json()["devices"] == []


def test_preferences_flip_named_switches_only(client):
    st = client.put("/api/notifications/preferences", json={"plan_change": False, "question": False}).json()
    assert {k["id"]: k["enabled"] for k in st["kinds"]} == {"question": False, "plan_change": False}
    st = client.put("/api/notifications/preferences", json={"question": True}).json()
    assert {k["id"]: k["enabled"] for k in st["kinds"]}["question"] is True
    assert {k["id"]: k["enabled"] for k in st["kinds"]}["plan_change"] is False  # untouched
    assert client.put("/api/notifications/preferences", json={}).status_code == 422
    assert client.put("/api/notifications/preferences", json={"weather": True}).status_code == 422


def test_the_retired_kinds_are_neither_shown_nor_switchable(client):
    """The in-app agents' kinds (a staged decision, a coach message) went with them, so the
    card neither lists nor flips those switches; their columns stand, untouched, until the
    retired columns are dropped."""
    for hidden in ("decision", "message"):
        assert client.put("/api/notifications/preferences", json={hidden: False}).status_code == 422
    assert {k["id"] for k in client.get("/api/notifications").json()["kinds"]} == {"question", "plan_change"}
    with use_athlete(provision_user(EMAIL)), open_session() as s:
        prefs = store.get_preferences(s)
        assert {kind.value: store.enabled(prefs, kind) for kind in store.SWITCHABLE_KINDS} == {
            "question": True, "plan_change": True,
        }


def test_the_test_send_reaches_every_device_and_shows_in_recent(client, monkeypatch):
    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    assert client.post("/api/notifications/test").status_code == 404  # no device yet
    client.post("/api/notifications/subscriptions", json=_subscription())

    out = client.post("/api/notifications/test").json()
    assert out["kind"] == "test" and out["delivered"] == 1 and out["skipped"] is None
    assert cap.payloads[0]["notification"]["title"] == "Notifications are on"

    st = client.get("/api/notifications").json()
    [recent] = st["recent"]
    assert recent["kind"] == "test" and recent["delivered"] == 1
    assert st["devices"][0]["last_sent_at"] is not None


def test_another_athlete_cannot_see_or_delete_my_devices(client, monkeypatch):
    configure_push(monkeypatch)
    mine = client.post("/api/notifications/subscriptions", json=_subscription()).json()
    provision_user("other@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "other@example.com")
    assert client.get("/api/notifications").json()["devices"] == []
    assert client.delete(f"/api/notifications/subscriptions/{mine['id']}").status_code == 404
