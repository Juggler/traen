"""The browser sign-in through authlib itself, against an in-process fake Google.

``test_web_login`` replaces ``_google_userinfo`` to test what traen does with an identity;
this file keeps authlib in the loop: discovery, the redirect with its ``state`` and ``nonce``,
the code exchange, and the ID token's signature, issuer, audience and nonce checks. So a
change in authlib (a security bump changed its ID-token parsing) fails here, not on the
owner's next sign-in. Only the network is fake: every Google request goes to the handler below.
"""

from __future__ import annotations

import time
from urllib.parse import parse_qs, urlparse

import httpx2
import pytest
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import RSAKey

from traen.app.server import build_app
from traen.db.tenancy import provision_user

CLIENT_ID = "test-client.apps.googleusercontent.com"
ISSUER = "https://accounts.google.com"
GOOGLE_KEY = RSAKey.generate_key(2048, parameters={"kid": "google-1", "use": "sig", "alg": "RS256"})
FORGED_KEY = RSAKey.generate_key(2048, parameters={"kid": "google-1", "use": "sig", "alg": "RS256"})


class FakeGoogle:
    """Discovery, JWKS and the token endpoint; issues an ID token for the nonce it was sent."""

    def __init__(self) -> None:
        self.nonce: str | None = None
        self.email = "luka@example.com"
        self.sign_with = GOOGLE_KEY
        self.aud = CLIENT_ID
        #: The token endpoint's refusal (``invalid_client``), when set.
        self.token_error: str | None = None

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        if url.endswith("/.well-known/openid-configuration"):
            return httpx2.Response(
                200,
                json={
                    "issuer": ISSUER,
                    "authorization_endpoint": f"{ISSUER}/o/oauth2/v2/auth",
                    "token_endpoint": "https://oauth2.googleapis.com/token",
                    "jwks_uri": "https://www.googleapis.com/oauth2/v3/certs",
                    "id_token_signing_alg_values_supported": ["RS256"],
                },
            )
        if url == "https://www.googleapis.com/oauth2/v3/certs":
            return httpx2.Response(200, json={"keys": [GOOGLE_KEY.as_dict(private=False)]})
        if url == "https://oauth2.googleapis.com/token":
            if self.token_error:
                return httpx2.Response(401, json={"error": self.token_error, "error_description": "refused"})
            now = int(time.time())
            claims = {
                "iss": ISSUER,
                "aud": self.aud,
                "sub": "1234",
                "iat": now,
                "exp": now + 600,
                "nonce": self.nonce,
                "email": self.email,
                "email_verified": True,
            }
            id_token = jwt.encode({"alg": "RS256", "kid": "google-1"}, claims, self.sign_with)
            return httpx2.Response(
                200,
                json={
                    "access_token": "at",
                    "token_type": "Bearer",
                    "expires_in": 600,
                    "id_token": id_token,
                },
            )
        return httpx2.Response(404)


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.delenv("DEV_SUBJECT", raising=False)
    real_init = httpx2.AsyncClient.__init__

    # authlib's sign-in client is an `httpx2.AsyncClient` (authlib prefers httpx2, which the SDK for
    # Claude brings in, D285).
    def _init(self, *args, **kwargs):
        kwargs["transport"] = httpx2.MockTransport(fake.handle)
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx2.AsyncClient, "__init__", _init)
    return fake


def _sign_in(google: FakeGoogle) -> tuple[TestClient, httpx2.Response]:
    client = TestClient(build_app())
    login = client.get("/login", follow_redirects=False)
    assert login.status_code in (302, 307), login.text
    query = parse_qs(urlparse(login.headers["location"]).query)
    assert query["client_id"] == [CLIENT_ID] and "openid" in query["scope"][0]
    google.nonce = query["nonce"][0]
    callback = client.get(
        "/auth/callback",
        params={"code": "c0de", "state": query["state"][0]},
        follow_redirects=False,
    )
    return client, callback


def test_a_genuine_google_id_token_signs_in(google):
    provision_user("luka@example.com")
    client, callback = _sign_in(google)
    assert callback.status_code == 303
    assert client.get("/me").json() == {"email": "luka@example.com"}


@pytest.mark.parametrize("tamper", ["forged signature", "other audience", "wrong nonce"])
def test_an_id_token_authlib_must_reject_never_signs_in(google, tamper):
    provision_user("luka@example.com")
    if tamper == "forged signature":
        google.sign_with = FORGED_KEY
    elif tamper == "other audience":
        google.aud = "someone-else.apps.googleusercontent.com"
    client = TestClient(build_app())
    login = client.get("/login", follow_redirects=False)
    query = parse_qs(urlparse(login.headers["location"]).query)
    google.nonce = "not-the-one-sent" if tamper == "wrong nonce" else query["nonce"][0]
    with pytest.raises(JoseError):  # authlib verifies the ID token with joserfc
        client.get("/auth/callback", params={"code": "c0de", "state": query["state"][0]}, follow_redirects=False)
    assert client.get("/me").json() == {"email": None}


@pytest.mark.parametrize("case", ["cancelled at Google", "another tab's state", "no sign-in started"])
def test_a_sign_in_google_did_not_finish_is_a_page_that_starts_again(google, case):
    """Cancel at Google comes back as ``?error=access_denied``; a second tab, an expired cookie or Back
    after signing in comes back with a state this session does not hold. authlib raises for each, and
    the callback answers with the sign-in pages' 400 that starts again, never a 500."""
    provision_user("luka@example.com")
    client = TestClient(build_app())
    login = client.get("/login", follow_redirects=False)
    state = parse_qs(urlparse(login.headers["location"]).query)["state"][0]
    if case == "cancelled at Google":
        params = {"error": "access_denied", "state": state}
    elif case == "another tab's state":
        params = {"code": "c0de", "state": "not-this-sessions-state"}
    else:
        client = TestClient(build_app())  # a fresh browser: no state at all
        params = {"code": "c0de", "state": state}
    callback = client.get("/auth/callback", params=params, follow_redirects=False)
    assert callback.status_code == 400
    assert callback.headers["content-type"].startswith("text/html")
    assert "Sign-in did not finish" in callback.text and 'href="/login"' in callback.text
    assert client.get("/me").json() == {"email": None}


def test_back_after_signing_in_is_simply_in(google):
    """The callback revisited after a sign-in (Back) carries a state already spent: the browser is
    signed in, so it goes to the dashboard rather than to a page saying the sign-in did not finish."""
    provision_user("luka@example.com")
    client, callback = _sign_in(google)
    assert callback.status_code == 303
    again = client.get(callback.request.url, follow_redirects=False)
    assert again.status_code == 303 and again.headers["location"] == "/"
    assert client.get("/me").json() == {"email": "luka@example.com"}


def test_a_token_endpoint_that_refuses_the_exchange_is_the_servers_error_not_a_cancel(google):
    """A wrong GOOGLE_CLIENT_SECRET: Google's token endpoint answers invalid_client. That is the
    server's fault, so it stays a 500 with its traceback, never the page that reads like a Cancel."""
    provision_user("luka@example.com")
    google.token_error = "invalid_client"
    client = TestClient(build_app(), raise_server_exceptions=False)
    login = client.get("/login", follow_redirects=False)
    query = parse_qs(urlparse(login.headers["location"]).query)
    google.nonce = query["nonce"][0]
    callback = client.get("/auth/callback", params={"code": "c0de", "state": query["state"][0]}, follow_redirects=False)
    assert callback.status_code == 500 and "did not finish" not in callback.text
    assert client.get("/me").json() == {"email": None}
    # Nor is an ?error= other than the athlete's own Cancel.
    other = client.get("/auth/callback", params={"error": "invalid_scope"}, follow_redirects=False)
    assert other.status_code == 500 and "did not finish" not in other.text
