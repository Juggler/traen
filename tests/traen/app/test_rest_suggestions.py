"""The feedback REST endpoints — "submit a suggestion", athlete-scoped over Postgres."""

from __future__ import annotations

import httpx
import httpx2

from traen.db.tenancy import provision_user


def test_submit_and_list_roundtrip(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")

    r = client.post("/api/suggestions", json={"body": "  the calendar should show week totals  ", "kind": "idea"})
    assert r.status_code == 201
    saved = r.json()
    assert saved["body"] == "the calendar should show week totals"  # trimmed
    assert saved["kind"] == "idea"
    assert isinstance(saved["id"], int) and saved["created_at"]

    listed = client.get("/api/suggestions").json()["suggestions"]
    assert len(listed) == 1 and listed[0]["body"] == "the calendar should show week totals"


def test_newest_first_ordering(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")

    for body in ("first", "second", "third"):
        assert client.post("/api/suggestions", json={"body": body}).status_code == 201

    bodies = [row["body"] for row in client.get("/api/suggestions").json()["suggestions"]]
    assert bodies[0] == "third" and bodies[-1] == "first"


def test_kind_defaults_and_normalises(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")

    # kind omitted -> default "idea"
    assert client.post("/api/suggestions", json={"body": "no kind given"}).json()["kind"] == "idea"
    # a bug report
    assert client.post("/api/suggestions", json={"body": "crash on sync", "kind": "bug"}).json()["kind"] == "bug"
    # an unknown kind is coerced to "other" rather than rejected
    assert client.post("/api/suggestions", json={"body": "weird", "kind": "banana"}).json()["kind"] == "other"


def test_empty_body_is_rejected(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")

    assert client.post("/api/suggestions", json={"body": "   "}).status_code == 422
    assert client.post("/api/suggestions", json={"body": ""}).status_code == 422


def test_no_length_cap(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")

    long_body = "x" * 20_000  # far past any textarea maxlength — the box is uncapped
    r = client.post("/api/suggestions", json={"body": long_body})
    assert r.status_code == 201 and len(r.json()["body"]) == 20_000


def test_suggestions_are_athlete_scoped(client, monkeypatch):
    provision_user("alice@example.com")
    provision_user("bob@example.com")

    monkeypatch.setenv("DEV_SUBJECT", "alice@example.com")
    client.post("/api/suggestions", json={"body": "alice's private idea"})
    assert len(client.get("/api/suggestions").json()["suggestions"]) == 1

    monkeypatch.setenv("DEV_SUBJECT", "bob@example.com")
    assert client.get("/api/suggestions").json()["suggestions"] == []  # Alice's is invisible


def test_submit_calls_nothing_outside_the_app_and_stores_the_row(client, monkeypatch):
    # The box has no outward mirror (WP30 step 5): the container still receives
    # GITHUB_TOKEN and GITHUB_REPO, and a suggestion still opens no connection anywhere.
    # The guard records rather than raises, since a mirror that swallows its own errors
    # would hide a raise.
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_unused")
    monkeypatch.setenv("GITHUB_REPO", "owner/name")
    sent: list[str] = []

    def _record(self, request):
        sent.append(f"{request.method} {request.url}")
        raise ConnectionError("no network in this test")

    async def _record_async(self, request):
        _record(self, request)

    # Both HTTP clients in the environment: traen's own `httpx`, and the `httpx2` the SDK for
    # Claude brings and authlib takes (D285).
    for module in (httpx, httpx2):
        monkeypatch.setattr(module.HTTPTransport, "handle_request", _record)
        monkeypatch.setattr(module.AsyncHTTPTransport, "handle_async_request", _record_async)

    r = client.post("/api/suggestions", json={"body": "add week totals", "kind": "bug"})
    assert r.status_code == 201
    assert sent == []
    listed = client.get("/api/suggestions").json()["suggestions"]
    assert [(row["body"], row["kind"]) for row in listed] == [("add week totals", "bug")]


def test_a_suggestion_answers_with_its_own_fields_only(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")

    saved = client.post("/api/suggestions", json={"body": "dark mode", "kind": "idea"}).json()
    assert set(saved) == {"id", "body", "kind", "created_at"}
    listed = client.get("/api/suggestions").json()["suggestions"]
    assert [set(row) for row in listed] == [{"id", "body", "kind", "created_at"}]


def test_requires_auth(client, monkeypatch):
    # No subject resolvable -> fail closed (auth_mode is "dev" with no dev_subject).
    monkeypatch.delenv("DEV_SUBJECT", raising=False)
    assert client.post("/api/suggestions", json={"body": "hi"}).status_code in (401, 403)
    assert client.get("/api/suggestions").status_code in (401, 403)
