"""The app's own OAuth sign-in as Claude runs it, for the tests that call ``/mcp`` with a real token.

``signed_in_app`` is the app at ``BASE`` with ``SUBJECT`` signed in; ``signed_in_tokens`` registers
Claude (``CLAUDE`` its callback), consents and trades the code: (the registration, the token pair).
``register_claude``, ``consent_page``, ``auth_code`` and ``token_response`` are its steps, for a test of
one of them. Made-up accounts only.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import html
import re
import secrets
from collections.abc import Iterator
from urllib.parse import parse_qs, urlparse

import httpx
from fastapi.testclient import TestClient

from traen.app.mcp import oauth
from traen.app.server import build_app
from traen.db.tenancy import provision_user

SUBJECT = "plugin-athlete@example.com"
BASE = "https://traen.example.com"
CLAUDE = "https://claude.ai/api/mcp/auth_callback"
#: The Accept header an MCP client sends.
ACCEPT = {"Accept": "application/json, text/event-stream"}


def sign_in_env(monkeypatch, *, base: str = BASE, mode: str = "dev") -> None:
    """The app's sign-in settings: ``dev`` signs the browser in as ``SUBJECT``; ``oauth`` names a
    Google client and skips the boot checks a test server cannot pass."""
    monkeypatch.setenv("AUTH_MODE", mode)
    monkeypatch.setenv("APP_BASE_URL", base)
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret-for-the-plugin")
    if mode == "dev":
        monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    else:
        monkeypatch.delenv("DEV_SUBJECT", raising=False)
        monkeypatch.setenv("GOOGLE_CLIENT_ID", "x.apps.googleusercontent.com")
        monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
        monkeypatch.setattr("traen.app.server._assert_model_runtime", lambda: None)
        monkeypatch.setattr("traen.app.server._assert_rls_enforcing_role", lambda: None)


@contextlib.contextmanager
def signed_in_app(monkeypatch) -> Iterator[TestClient]:
    """The app at ``BASE``, entered, in dev auth mode: the browser is signed in as ``SUBJECT``,
    provisioned. A module's ``client`` fixture yields it."""
    sign_in_env(monkeypatch)
    provision_user(SUBJECT)
    with TestClient(build_app(), base_url=BASE) as c:
        yield c


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


def register_claude(client, redirect: str = CLAUDE, method: str = "client_secret_post") -> dict:
    response = client.post("/oauth/register", json={
        "redirect_uris": [redirect], "client_name": "Claude", "token_endpoint_auth_method": method,
        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
    })
    assert response.status_code == 201, response.text
    return response.json()


def consent_page(client, registered: dict, *, challenge: str, redirect: str = CLAUDE,
             state: str = "st-1") -> tuple[str, str, str]:
    """Authorize, then load the consent page: (the page, its request, its csrf)."""
    response = client.get("/oauth/authorize", params={
        "response_type": "code", "client_id": registered["client_id"], "redirect_uri": redirect,
        "code_challenge": challenge, "code_challenge_method": "S256", "state": state, "scope": oauth.SCOPE,
        "resource": f"{BASE}/mcp",
    }, follow_redirects=False)
    assert response.status_code == 302, response.text
    assert response.headers["location"].startswith(f"{BASE}{oauth.CONSENT_PATH}?request=")
    page = client.get(response.headers["location"], follow_redirects=False)
    assert page.status_code == 200, page.text
    request = html.unescape(re.search(r'name="request" value="([^"]+)"', page.text).group(1))
    csrf = re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)
    return page.text, request, csrf


def auth_code(client, registered: dict, *, challenge: str, redirect: str = CLAUDE) -> str:
    _, request, csrf = consent_page(client, registered, challenge=challenge, redirect=redirect)
    answer = client.post(oauth.CONSENT_PATH, data={"request": request, "csrf": csrf, "decision": "allow"},
                         follow_redirects=False)
    assert answer.status_code == 303, answer.text
    location = urlparse(answer.headers["location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == redirect
    query = parse_qs(location.query)
    assert query["state"] == ["st-1"]
    return query["code"][0]


def token_response(client, registered: dict, code: str, verifier: str, redirect: str = CLAUDE) -> httpx.Response:
    return client.post("/oauth/token", data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": redirect, "code_verifier": verifier,
        "client_id": registered["client_id"], "client_secret": registered.get("client_secret") or "",
        "resource": f"{BASE}/mcp",
    })


def signed_in_tokens(client) -> tuple[dict, dict]:
    registered = register_claude(client)
    verifier, challenge = pkce_pair()
    response = token_response(client, registered, auth_code(client, registered, challenge=challenge), verifier)
    assert response.status_code == 200, response.text
    return registered, response.json()
