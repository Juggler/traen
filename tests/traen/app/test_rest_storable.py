"""The dashboard's REST write bodies refuse text Postgres cannot store, as `/mcp` does.

A NUL or a lone surrogate in a body went straight to the insert: a driver error and a 500, and a
failed jsonb insert puts the words beside it into the database's log. Every `/api` write body is a
`traen.schemas.storable.StorableBody`, which refuses such a body with a 422 before any field is read.
"""

from __future__ import annotations

import pytest
from fastapi.routing import iter_route_contexts

from traen.app.server import build_app
from traen.db.tenancy import provision_user
from traen.schemas.storable import StorableBody

EMAIL = "dev@example.com"
SESSION = "s_0123456789"
WRITES = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def test_every_api_write_body_is_a_storable_body():
    bodies = {
        (method, ctx.path, param.field_info.annotation)
        for ctx in iter_route_contexts(build_app().routes)
        if ctx.path and ctx.path.startswith("/api/")
        for method in (ctx.methods or set()) & WRITES
        for param in ctx.route.dependant.body_params
    }
    assert len(bodies) >= 12, "the routes were not found: the test reads nothing"
    loose = sorted((method, path) for method, path, model in bodies
                   if not (isinstance(model, type) and issubclass(model, StorableBody)))
    assert loose == [], f"a write body that is not a StorableBody: {loose}"


#: Raw JSON, so the escapes reach the server as a client sends them: \u0000 is a NUL, \ud800 a lone surrogate.
REFUSED = [
    ("POST", "/api/suggestions", '{"body": "idea \\u0000 here"}'),
    ("POST", "/api/suggestions", '{"body": "idea \\ud800 here"}'),
    ("POST", f"/api/sessions/{SESSION}/comments", '{"body": "felt \\u0000 heavy"}'),
    ("POST", "/api/questions/q_0123456789/answers", '{"value": "7 \\ud800"}'),
    ("POST", f"/api/sessions/{SESSION}/swim-report", '{"text": "600m WU \\u0000"}'),
    ("PUT", "/api/activities/garmin_1/report", '{"notes": "legs \\u0000 gone"}'),
    ("POST", "/api/shoes", '{"name": "Pegasus \\u0000", "shoe_type": "road"}'),
    ("POST", "/api/notifications/subscriptions",
     '{"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": "a", "auth": "b"}, "user_agent": "UA \\u0000"}'),
    # A key at any depth too.
    ("POST", "/api/suggestions", '{"body": "fine", "kind\\u0000": "idea"}'),
]


@pytest.mark.parametrize(("method", "path", "body"), REFUSED)
def test_a_body_holding_text_postgres_cannot_store_is_a_422(client, monkeypatch, method, path, body):
    """Refused at validation, so the route never ran and nothing was written."""
    provision_user(EMAIL)
    monkeypatch.setenv("DEV_SUBJECT", EMAIL)
    answer = client.request(method, path, content=body, headers={"content-type": "application/json"})
    assert (answer.status_code, answer.json()["code"]) == (422, "UNSTORABLE"), answer.text
    assert "cannot be stored" in answer.text
    assert all("input" not in error for error in answer.json()["detail"])  # the 422 echoes none of it
