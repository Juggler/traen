"""Step 4c: browser Google login → session cookie → REST access (closed circle).

The real Google handshake can't run here, so ``_google_userinfo`` is mocked to
return a validated userinfo; everything else (the closed-circle refusal, the
session cookie, and REST access gated on it) is exercised for real.
"""

from __future__ import annotations

import types

import pytest
from fastapi import HTTPException

from traen.app import web_login
from traen.db.tenancy import provision_user


def _mock_google(monkeypatch, email: str):
    async def _fake(request):
        return {"userinfo": {"email": email, "email_verified": True}}

    monkeypatch.setattr(web_login, "_google_userinfo", _fake)


def test_establish_session_refuses_unprovisioned():
    req = types.SimpleNamespace(session={})
    with pytest.raises(HTTPException) as exc:
        web_login._establish_session(req, "stranger@example.com")
    assert exc.value.status_code == 403
    assert req.session == {}


def test_login_flow_grants_rest_access(client, monkeypatch):
    provision_user("luka@example.com")
    _mock_google(monkeypatch, "luka@example.com")
    monkeypatch.delenv("DEV_SUBJECT", raising=False)  # session is the only auth path here

    # before login: refused
    assert client.get("/api/snapshot").status_code == 401
    assert client.get("/me").json() == {"email": None}

    # the OAuth callback establishes the session
    cb = client.get("/auth/callback", follow_redirects=False)
    assert cb.status_code == 303 and cb.headers["location"] == "/"

    # after login: the session cookie carries the identity
    assert client.get("/me").json() == {"email": "luka@example.com"}
    assert client.get("/api/snapshot").status_code == 200

    # logout clears it
    client.get("/logout", follow_redirects=False)
    assert client.get("/me").json() == {"email": None}
    assert client.get("/api/snapshot").status_code == 401


def test_callback_refuses_unprovisioned_email(client, monkeypatch):
    _mock_google(monkeypatch, "stranger@example.com")
    monkeypatch.delenv("DEV_SUBJECT", raising=False)
    assert client.get("/auth/callback", follow_redirects=False).status_code == 403


def test_a_refused_sign_in_explains_and_offers_another_account(client, monkeypatch):
    """A Google account that is not one of traen's lands on a page that says so and offers the
    account chooser, not FastAPI's bare JSON; the 403 stays, no session is set, and the address
    the athlete signed in with is nowhere on the page."""
    _mock_google(monkeypatch, "stranger@example.com")
    monkeypatch.delenv("DEV_SUBJECT", raising=False)
    refused = client.get("/auth/callback", follow_redirects=False)
    assert refused.status_code == 403
    assert refused.headers["content-type"].startswith("text/html")
    assert "not one of traen" in refused.text
    assert 'href="/login?prompt=select_account"' in refused.text
    assert "stranger@example.com" not in refused.text
    assert client.get("/me").json() == {"email": None}


def test_an_unverified_or_missing_email_gets_the_same_page(client, monkeypatch):
    """The other two refusals keep their status and answer with the same page."""
    for userinfo, status in (({"email": "luka@example.com", "email_verified": False}, 403), ({}, 400)):
        async def _fake(request, userinfo=userinfo):
            return {"userinfo": userinfo}

        monkeypatch.setattr(web_login, "_google_userinfo", _fake)
        refused = client.get("/auth/callback", follow_redirects=False)
        assert refused.status_code == status
        assert refused.headers["content-type"].startswith("text/html")
        assert 'href="/login?prompt=select_account"' in refused.text
        assert "luka@example.com" not in refused.text


@pytest.mark.parametrize("claim", [
    {}, {"email_verified": None}, {"email_verified": False}, {"email_verified": "false"},
    {"email_verified": "yes"}, {"email_verified": 1},
])
def test_a_provisioned_email_without_a_true_email_verified_claim_never_signs_in(client, monkeypatch, claim):
    """Only an email Google marks verified is an identity; a missing, null or false claim is
    refused, with the same page and no session."""
    provision_user("luka@example.com")
    monkeypatch.delenv("DEV_SUBJECT", raising=False)

    async def _fake(request):
        return {"userinfo": {"email": "luka@example.com", **claim}}

    monkeypatch.setattr(web_login, "_google_userinfo", _fake)
    refused = client.get("/auth/callback", follow_redirects=False)
    assert refused.status_code == 403
    assert 'href="/login?prompt=select_account"' in refused.text
    assert client.get("/me").json() == {"email": None}


@pytest.mark.parametrize("verified", [True, "true", "True", "TRUE"])
def test_email_verified_as_true_or_the_string_true_signs_in(client, monkeypatch, verified):
    """Google carries the claim as a boolean or, in some responses, as the string "true"."""
    provision_user("luka@example.com")
    monkeypatch.delenv("DEV_SUBJECT", raising=False)

    async def _fake(request):
        return {"userinfo": {"email": "luka@example.com", "email_verified": verified}}

    monkeypatch.setattr(web_login, "_google_userinfo", _fake)
    assert client.get("/auth/callback", follow_redirects=False).status_code == 303
    assert client.get("/me").json() == {"email": "luka@example.com"}


def test_login_without_google_config_is_unavailable(client, monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    assert client.get("/login", follow_redirects=False).status_code == 503


def test_callback_refuses_unverified_email(client, monkeypatch):
    """An email claim Google marks unverified is attacker-chosen text, not an
    identity — it must never match a provisioned address."""
    provision_user("luka@example.com")

    async def _fake(request):
        return {"userinfo": {"email": "luka@example.com", "email_verified": False}}

    monkeypatch.setattr(web_login, "_google_userinfo", _fake)
    assert client.get("/auth/callback").status_code == 403
    assert client.get("/me").json() == {"email": None}  # no session established
