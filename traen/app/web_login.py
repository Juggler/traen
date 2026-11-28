"""Browser Google login for the dashboard (step 4c).

The browser authenticates a person with a **session cookie**. ``/login`` bounces to Google,
``/auth/callback`` exchanges the code and — for the closed circle — refuses any
email that has no provisioned ``users`` row, otherwise stamps ``session["email"]``
(which ``web_auth`` reads). ``/logout`` clears it. The same two routes sign the athlete
in for /mcp's consent page (``traen.app.mcp.oauth``), which is where the callback
returns the browser when that page sent it.

Google network calls (discovery + token exchange) live behind ``_google_userinfo``
so tests can inject the userinfo without a real handshake.
"""

from __future__ import annotations

import anyio
from authlib.integrations.base_client import MismatchingStateError
from fastapi import APIRouter, HTTPException, Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from traen.app.mcp.oauth import LOGIN_NEXT, _page, safe_login_next
from traen.app.web_auth import signed_in_subject
from traen.config import get_settings
from traen.db.tenancy import UnknownSubjectError, resolve_athlete_id

router = APIRouter(tags=["auth"])

_DISCOVERY = "https://accounts.google.com/.well-known/openid-configuration"


def _google():
    """Authlib's Google client, or 503 if OAuth isn't configured."""
    settings = get_settings()
    if not (settings.google_client_id and settings.google_client_secret):
        raise HTTPException(status_code=503, detail="Google OAuth is not configured")
    from authlib.integrations.starlette_client import OAuth

    oauth = OAuth()
    oauth.register(
        name="google",
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        server_metadata_url=_DISCOVERY,
        client_kwargs={"scope": "openid email"},
    )
    return oauth.google


async def _google_userinfo(request: Request) -> dict:
    """Exchange the callback code for the Google token+userinfo (seam for tests)."""
    return await _google().authorize_access_token(request)


def _establish_session(request: Request, email: str) -> None:
    """Closed circle: refuse an unprovisioned email; else record it on the session."""
    try:
        resolve_athlete_id(email)
    except UnknownSubjectError as exc:
        raise HTTPException(status_code=403, detail="this Google account is not provisioned") from exc
    request.session["email"] = email


def _refused(status: int) -> HTMLResponse:
    """The callback's refusal, as a page in the sign-in pages' look (``traen.app.mcp.oauth``) rather
    than FastAPI's bare JSON: what happened, and the Google account chooser to try another. The status
    is kept, the address is never on it, and ``LOGIN_NEXT`` stays, so a sign-in that started on the
    consent page still returns there after a second, accepted account."""
    body = (
        "<h1>Not a traen account</h1>"
        "<p>This Google account is not one of traen's, so it cannot sign in.</p>"
        '<p><a href="/login?prompt=select_account">Use another Google account</a></p>'
    )
    return _page("Not a traen account", body, status=status)


def _not_finished(request: Request) -> Response:
    """The callback when the athlete came back without a sign-in: they pressed Cancel at Google
    (``?error=access_denied``), or the state is not this session's (``MismatchingStateError``: an
    expired cookie, a second tab, a fresh browser). A 400 in the sign-in pages' look that starts
    again; ``LOGIN_NEXT`` stays, as for ``_refused``. A browser already signed in (Back after
    signing in) is simply in, so it goes to ``/``."""
    if request.session.get("email"):
        return RedirectResponse(url="/", status_code=303)
    body = (
        "<h1>Sign-in did not finish</h1>"
        "<p>Google did not complete this sign-in.</p>"
        '<p><a href="/login">Sign in again</a></p>'
    )
    return _page("Sign-in did not finish", body, status=400)


@router.get("/login")
async def login(request: Request):
    redirect_uri = get_settings().app_base_url.rstrip("/") + "/auth/callback"
    # The MCP sign-in's "use another Google account" asks Google for the chooser.
    extra = {"prompt": "select_account"} if request.query_params.get("prompt") == "select_account" else {}
    return await _google().authorize_redirect(request, redirect_uri, **extra)


@router.get("/auth/callback")
async def auth_callback(request: Request):
    # Only the athlete's own ways back without a sign-in. authlib raises OAuthError for these and also
    # when Google's token endpoint refuses the exchange (invalid_client after a mistyped or rotated
    # GOOGLE_CLIENT_SECRET, redirect_uri_mismatch): that is the server's fault, and stays a 500 with its
    # traceback, never a page that reads like a Cancel.
    if request.query_params.get("error") == "access_denied":
        return _not_finished(request)
    try:
        token = await _google_userinfo(request)
    except MismatchingStateError:
        return _not_finished(request)
    userinfo = token.get("userinfo") or {}
    email = userinfo.get("email")
    if not email:
        return _refused(400)
    # Standard OIDC guard: an unverified email claim is attacker-chosen text,
    # not an identity — refuse it before it can match a provisioned address. Only
    # true counts (some Google responses carry it as the string "true"); a missing,
    # null or false claim is unverified.
    verified = userinfo.get("email_verified")
    if not (verified is True or (isinstance(verified, str) and verified.lower() == "true")):
        return _refused(403)
    # Provisioning check hits the DB (sync) — keep it off the event loop.
    try:
        await anyio.to_thread.run_sync(_establish_session, request, email)
    except HTTPException as exc:
        return _refused(exc.status_code)
    # A sign-in that started on /mcp's consent page goes back to it; nothing else is
    # ever a stored destination (traen.app.mcp.oauth.safe_login_next).
    destination = safe_login_next(request.session.pop(LOGIN_NEXT, None)) or "/"
    return RedirectResponse(url=destination, status_code=303)


@router.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/", status_code=303)


@router.get("/me")
def me(request: Request) -> dict:
    """The logged-in email (or null) — the SPA uses this to gate the login screen.

    In dev auth mode the API already authenticates as ``dev_subject``, so /me
    reflects it too — otherwise the served SPA showed a dead Google login screen
    over a fully working API. (Its ``owner`` flag, which only decided whether the
    SPA offered the owner's admin page, went with that page.)"""
    return {"email": signed_in_subject(request)}
