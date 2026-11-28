"""The sign-in in front of ``/mcp``: an OAuth 2.1 authorization server for the traen plugin.

Claude — claude.ai, Desktop and Cowork, and Claude Code, where an installed plugin also
syncs — reaches ``/mcp`` as a remote connector and signs the athlete in here. The steps,
in the order a connection meets them:

1. ``/mcp`` without a valid token answers 401 with ``WWW-Authenticate: Bearer
   resource_metadata="…"`` (``traen.app.mcp.server``); Claude ignores that header on any
   other status.
2. Protected-resource metadata (RFC 9728) at ``/.well-known/oauth-protected-resource/mcp``:
   the resource is exactly ``<APP_BASE_URL>/mcp`` — Claude compares it character for
   character — and the one authorization server is the app itself.
3. Authorization-server metadata (RFC 8414) at ``/.well-known/oauth-authorization-server``.
   It advertises no client-ID metadata documents, so Claude registers dynamically.
4. Dynamic client registration (RFC 7591) at ``/oauth/register``. A redirect URI must be
   Claude's hosted callback (:data:`HOSTED_CALLBACKS`) or a loopback address, where Claude
   Code listens; anything else is refused, so no other site can ever be handed a code.
5. ``/oauth/authorize`` (PKCE S256 required, an RFC 8707 resource accepted only when it
   names ``/mcp``) sends the browser to ``/oauth/consent``. Without a traen session the
   page first signs the athlete in with Google through the dashboard's own ``/login`` and
   ``/auth/callback``, so the Google client needs no new redirect URI. Then it asks once,
   Allow or Deny, naming the client, the account and where the browser returns.
6. ``/oauth/token`` exchanges the code, then each refresh token, for a new pair: a refresh
   token is rotated on every use.

**Stateless.** Every artifact this server issues — a registered client, a pending
authorization, a code, an access token, a refresh token — is a payload signed with a key
derived from ``SESSION_SECRET`` (HKDF, under its own label, one salt per kind), so nothing
is stored, no migration exists for it, and a redeploy signs no one out. What that costs,
said plainly: a token cannot be revoked on its own before it expires (an hour for an
access token, 30 days for a refresh token), so no revocation endpoint is advertised.
Instead the closed circle is checked at every step — consent refuses an email with no
``users`` row, a token is issued and accepted only while its subject is provisioned, and
every tool call resolves the subject again — so removing a user cuts them off at once,
and rotating ``SESSION_SECRET`` ends every connection (and every dashboard session). A
code lives five minutes and is spent once in the process that issued it (one always-warm
container, ``infra/scaleway/app.tf``).
"""

from __future__ import annotations

import hashlib
import hmac
import html
import secrets
import threading
import time
from functools import lru_cache
from typing import Any
from urllib.parse import urlencode, urlparse

import anyio
from itsdangerous import BadData, URLSafeTimedSerializer
from mcp.server.auth.handlers.authorize import AuthorizationHandler
from mcp.server.auth.handlers.token import TokenHandler
from mcp.server.auth.middleware.client_auth import ClientAuthenticator
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.server.auth.routes import cors_middleware
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken
from pydantic import AnyUrl, ValidationError
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from traen.app.web_auth import signed_in_subject
from traen.config import get_settings
from traen.db.tenancy import UnknownSubjectError, resolve_athlete_id

#: Where the MCP endpoint lives; the resource every token is bound to is the app's base
#: URL plus this path.
MCP_PATH = "/mcp"
#: The one scope: everything the athlete may do in traen. Every token carries it.
SCOPE = "traen"
ACCESS_TTL_S = 60 * 60
REFRESH_TTL_S = 30 * 24 * 60 * 60
CODE_TTL_S = 5 * 60
#: How long a sign-in may take between Claude opening the page and the athlete answering
#: it, Google sign-in included.
PENDING_TTL_S = 15 * 60
#: Claude's hosted OAuth callbacks: the only https redirect URIs a client may register.
HOSTED_CALLBACKS = frozenset({
    "https://claude.ai/api/mcp/auth_callback",
    "https://claude.com/api/mcp/auth_callback",
})
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_AUTH_METHODS = ("client_secret_post", "client_secret_basic", "none")
#: The session key the consent page leaves for ``/auth/callback`` (``traen.app.web_login``):
#: where the browser goes once Google has signed the athlete in.
LOGIN_NEXT = "oauth_next"
#: The only path ``LOGIN_NEXT`` may name.
CONSENT_PATH = "/oauth/consent"
_CSRF = "oauth_csrf"


# ── keys ─────────────────────────────────────────────────────────────────────


@lru_cache(maxsize=4)
def _derived_key(secret: str) -> bytes:
    """The signing key, derived from ``SESSION_SECRET`` under this server's own label, so
    nothing it signs is valid as a session cookie or the other way round."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"traen /mcp oauth", info=b"signing key v1").derive(
        secret.encode()
    )


def _key() -> bytes:
    return _derived_key(get_settings().session_secret)


def _sign(kind: str, payload: dict[str, Any]) -> str:
    return URLSafeTimedSerializer(_key(), salt=f"traen-mcp-{kind}", signer_kwargs={"digest_method": hashlib.sha256}
                                  ).dumps(payload)


def _open(kind: str, value: str | None, *, max_age: int | None) -> dict[str, Any] | None:
    """The payload ``value`` carries, if this server signed it as ``kind`` and it is
    younger than ``max_age`` seconds; None otherwise, whatever is wrong with it."""
    if not value:
        return None
    serializer = URLSafeTimedSerializer(_key(), salt=f"traen-mcp-{kind}",
                                        signer_kwargs={"digest_method": hashlib.sha256})
    try:
        payload = serializer.loads(value, max_age=max_age)
    except BadData:
        return None
    return payload if isinstance(payload, dict) else None


# ── urls and metadata ────────────────────────────────────────────────────────


def base_url() -> str:
    """The app's public origin (``APP_BASE_URL``): the issuer and the resource's base."""
    return get_settings().app_base_url.rstrip("/")


def resource_url() -> str:
    """The protected resource, exactly as Claude is configured with it."""
    return base_url() + MCP_PATH


def resource_metadata_url() -> str:
    """Where the protected-resource metadata lives (RFC 9728 §3.1: the well-known
    prefix inserted before the resource's path)."""
    return f"{base_url()}/.well-known/oauth-protected-resource{MCP_PATH}"


def protected_resource_metadata() -> dict[str, Any]:
    """RFC 9728's document for ``/mcp``."""
    return {
        "resource": resource_url(),
        "authorization_servers": [base_url()],
        "scopes_supported": [SCOPE],
        "bearer_methods_supported": ["header"],
        "resource_name": "traen",
    }


def authorization_server_metadata() -> dict[str, Any]:
    """RFC 8414's document. No revocation endpoint (see the module docstring) and no
    client-ID metadata documents: Claude registers through ``/oauth/register``."""
    base = base_url()
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/oauth/authorize",
        "token_endpoint": f"{base}/oauth/token",
        "registration_endpoint": f"{base}/oauth/register",
        "scopes_supported": [SCOPE],
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "token_endpoint_auth_methods_supported": list(_AUTH_METHODS),
        "code_challenge_methods_supported": ["S256"],
    }


def redirect_allowed(uri: str) -> bool:
    """Whether a client may register ``uri``: Claude's hosted callback, or a plain-http
    loopback address (RFC 8252 §7.3, any port and path), as Claude Code uses."""
    if uri in HOSTED_CALLBACKS:
        return True
    parsed = urlparse(uri)
    return (
        parsed.scheme == "http" and parsed.hostname in _LOOPBACK_HOSTS
        and not parsed.username and not parsed.password and not parsed.fragment
    )


# ── clients ──────────────────────────────────────────────────────────────────


def client_ref(client_id: str) -> str:
    """A fixed-size reference to a client, which codes and tokens carry instead of the
    whole id; a code or a token is honoured only for the client it was issued to."""
    return hashlib.sha256(client_id.encode()).hexdigest()[:32]


def _client_secret(client_id: str) -> str:
    return hmac.new(_key(), b"client secret\n" + client_id.encode(), hashlib.sha256).hexdigest()


def _client_info(client_id: str, body: dict[str, Any]) -> OAuthClientInformationFull:
    confidential = body["m"] != "none"
    return OAuthClientInformationFull(
        client_id=client_id,
        client_secret=_client_secret(client_id) if confidential else None,
        client_id_issued_at=body["t"],
        # RFC 7591 §3.2.1: 0 is "does not expire", and it is required with a secret.
        client_secret_expires_at=0 if confidential else None,
        redirect_uris=body["r"],
        token_endpoint_auth_method=body["m"],
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        scope=body["s"],
        client_name=body["n"],
    )


def register_client(metadata: OAuthClientMetadata) -> OAuthClientInformationFull:
    """Register a client without storing it: its id IS its registration, signed.

    Refused (:class:`RegistrationError`) when a redirect URI is not one
    :func:`redirect_allowed` admits, or the client asks for anything but the code flow."""
    uris = [str(uri) for uri in metadata.redirect_uris or ()]
    refused = [uri for uri in uris if not redirect_allowed(uri)]
    if not uris or refused:
        raise RegistrationError(
            "invalid_redirect_uri",
            "traen's sign-in returns only to Claude's callback (https://claude.ai/api/mcp/auth_callback) or a "
            f"loopback address; refused: {', '.join(refused) or 'no redirect_uris'}",
        )
    method = metadata.token_endpoint_auth_method or "client_secret_post"
    if method not in _AUTH_METHODS:
        raise RegistrationError("invalid_client_metadata", f"token_endpoint_auth_method must be one of {_AUTH_METHODS}")
    if "authorization_code" not in metadata.grant_types or "code" not in metadata.response_types:
        raise RegistrationError("invalid_client_metadata", "only the authorization code flow (with PKCE) is offered")
    scopes = dict.fromkeys([SCOPE, *(metadata.scope or "").split()])
    body = {
        "r": uris, "m": method, "s": " ".join(scopes), "n": (metadata.client_name or "").strip()[:80] or None,
        # Every registration is its own client, even two identical ones in one second.
        "t": int(time.time()), "k": secrets.token_hex(8),
    }
    return _client_info(_sign("client", body), body)


def client_from_id(client_id: str) -> OAuthClientInformationFull | None:
    """The registration ``client_id`` carries, if this server issued it."""
    body = _open("client", client_id, max_age=None)
    if body is None:
        return None
    try:
        return _client_info(client_id, body)
    except (KeyError, TypeError, ValidationError):
        return None


# ── the closed circle ────────────────────────────────────────────────────────


def _is_provisioned(subject: str | None) -> bool:
    if not subject:
        return False
    try:
        resolve_athlete_id(subject)
    except UnknownSubjectError:
        return False
    return True


async def provisioned(subject: str | None) -> bool:
    """Whether ``subject`` has a ``users`` row — read off the event loop."""
    return await anyio.to_thread.run_sync(_is_provisioned, subject)


# ── codes and tokens ─────────────────────────────────────────────────────────

#: Codes already exchanged in this process, until each would have expired anyway.
_SPENT: dict[str, float] = {}
_SPENT_LOCK = threading.Lock()


def _spend(jti: str, *, until: float) -> bool:
    """Mark a code spent; False when it already was."""
    now = time.time()
    with _SPENT_LOCK:
        for spent, expires in list(_SPENT.items()):
            if expires < now:
                del _SPENT[spent]
        if jti in _SPENT:
            return False
        _SPENT[jti] = until
        return True


def _mint_code(pending: dict[str, Any], subject: str) -> str:
    return _sign("code", {
        "c": client_ref(pending["c"]), "u": pending["u"], "x": pending["x"], "h": pending["h"], "p": pending["p"],
        "r": pending["r"], "sub": subject, "e": time.time() + CODE_TTL_S, "j": secrets.token_hex(8),
    })


def _issue(client_id: str, subject: str, scopes: list[str]) -> OAuthToken:
    """A new access token and a new refresh token for ``subject``, bound to the client
    and to ``/mcp``."""
    now = int(time.time())

    def token(kind: str, ttl: int) -> str:
        return _sign(kind, {
            "sub": subject, "c": client_ref(client_id), "p": scopes, "r": resource_url(), "e": now + ttl,
            "j": secrets.token_hex(8),
        })

    return OAuthToken(
        access_token=token("access", ACCESS_TTL_S), token_type="Bearer", expires_in=ACCESS_TTL_S,
        scope=" ".join(scopes), refresh_token=token("refresh", REFRESH_TTL_S),
    )


class TraenAuthProvider:
    """The SDK's ``OAuthAuthorizationServerProvider``, over signed payloads instead of a
    store (the module docstring). Registration is :func:`register_client`, behind
    traen's own ``/oauth/register``."""

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        return client_from_id(client_id)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        raise RegistrationError("invalid_client_metadata", "register through /oauth/register")

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        """Where the browser goes next: the consent page, carrying the request signed."""
        if params.resource is not None and params.resource.rstrip("/") != resource_url():
            raise AuthorizeError("invalid_request", f"this server protects one resource: {resource_url()}")
        pending = {
            "c": client.client_id, "u": str(params.redirect_uri), "x": params.redirect_uri_provided_explicitly,
            "h": params.code_challenge, "s": params.state, "p": params.scopes or [SCOPE], "r": resource_url(),
        }
        return f"{base_url()}{CONSENT_PATH}?{urlencode({'request': _sign('pending', pending)})}"

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str,
    ) -> AuthorizationCode | None:
        body = _open("code", authorization_code, max_age=CODE_TTL_S)
        if body is None or body.get("c") != client_ref(client.client_id or ""):
            return None
        return AuthorizationCode(
            code=authorization_code, scopes=body["p"], expires_at=body["e"], client_id=client.client_id,
            code_challenge=body["h"], redirect_uri=AnyUrl(body["u"]), redirect_uri_provided_explicitly=body["x"],
            resource=body["r"], subject=body["sub"],
        )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode,
    ) -> OAuthToken:
        # The code may have expired since it was loaded: one that no longer opens, or
        # carries no id to spend, issues nothing.
        body = _open("code", authorization_code.code, max_age=CODE_TTL_S)
        if body is None or not body.get("j"):
            raise TokenError("invalid_grant", "this authorization code is invalid or has expired")
        if not _spend(str(body["j"]), until=authorization_code.expires_at):
            raise TokenError("invalid_grant", "this authorization code was already used")
        if not await provisioned(authorization_code.subject):
            raise TokenError("invalid_grant", "this account has no traen access")
        return _issue(client.client_id or "", authorization_code.subject or "", authorization_code.scopes)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        body = _open("refresh", refresh_token, max_age=REFRESH_TTL_S)
        if body is None or body.get("c") != client_ref(client.client_id or ""):
            return None
        return RefreshToken(
            token=refresh_token, client_id=client.client_id or "", scopes=body["p"], expires_at=body["e"],
            subject=body["sub"],
        )

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str],
    ) -> OAuthToken:
        if not await provisioned(refresh_token.subject):
            raise TokenError("invalid_grant", "this account has no traen access")
        return _issue(client.client_id or "", refresh_token.subject or "", scopes)

    async def load_access_token(self, token: str) -> AccessToken | None:
        body = _open("access", token, max_age=ACCESS_TTL_S + 60)
        if body is None or body.get("r") != resource_url() or body.get("e", 0) < time.time():
            return None
        return AccessToken(
            token=token, client_id=body["c"], scopes=body["p"], expires_at=body["e"], resource=body["r"],
            subject=body["sub"],
        )

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        raise NotImplementedError("traen's tokens are stateless and not revoked one by one (module docstring)")


class TraenTokenVerifier:
    """What ``/mcp`` accepts: an access token this server issued for ``/mcp``, unexpired,
    whose subject is still provisioned."""

    def __init__(self, provider: TraenAuthProvider) -> None:
        self.provider = provider

    async def verify_token(self, token: str) -> AccessToken | None:
        access = await self.provider.load_access_token(token)
        if access is None or not await provisioned(access.subject):
            return None
        return access


# ── the consent page ─────────────────────────────────────────────────────────

_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · traen</title>
<style>
:root {{ color-scheme: light dark; --bg: #f5f4ef; --fg: #161815; --muted: #575b54; --card: #ffffff;
  --line: #d8d6cd; --accent: #1d5a43; --on-accent: #ffffff; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg: #111311; --fg: #ecebe5; --muted: #a6a9a1; --card: #1a1d1a;
  --line: #30342f; --accent: #86c9aa; --on-accent: #0b1a13; }} }}
body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; background: var(--bg); color: var(--fg);
  font: 16px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }}
main {{ box-sizing: border-box; width: min(30rem, calc(100% - 2rem)); margin: 1rem 0; padding: 1.5rem;
  background: var(--card); border: 1px solid var(--line); border-radius: 12px; }}
h1 {{ margin: 0 0 .75rem; font-size: 1.3rem; }}
p {{ margin: .6rem 0; }}
.muted {{ color: var(--muted); font-size: .9rem; }}
.actions {{ display: flex; flex-wrap: wrap; gap: .75rem; margin-top: 1.25rem; }}
button {{ font: inherit; padding: .6rem 1.2rem; border-radius: 8px; border: 1px solid var(--line);
  background: transparent; color: var(--fg); cursor: pointer; }}
button.primary {{ background: var(--accent); border-color: var(--accent); color: var(--on-accent); font-weight: 600; }}
button:focus-visible, a:focus-visible {{ outline: 3px solid var(--accent); outline-offset: 2px; }}
a {{ color: inherit; }}
</style>
</head>
<body><main>{body}</main></body>
</html>
"""


def _page(title: str, body: str, *, status: int = 200, form_origin: str | None = None) -> HTMLResponse:
    """One of the sign-in's pages, never cached and never framed. ``form_origin`` is
    where a form on it may send the browser on (its redirect), beside this origin."""
    form_action = "'self'" + (f" {form_origin}" if form_origin else "")
    response = HTMLResponse(_PAGE.format(title=html.escape(title), body=body), status_code=status)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        f"default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; "
        f"form-action {form_action}"
    )
    return response


def _message(title: str, text: str, *, status: int) -> HTMLResponse:
    return _page(title, f"<h1>{html.escape(title)}</h1><p>{html.escape(text)}</p>", status=status)


def _expired() -> HTMLResponse:
    return _message("This sign-in has expired", "Start the connection again from Claude.", status=400)


def _origin(uri: str) -> str:
    parsed = urlparse(uri)
    return f"{parsed.scheme}://{parsed.netloc}"


async def consent(request: Request) -> Response:
    """``/oauth/consent``: GET shows the question, POST records the answer."""
    if request.method == "POST":
        return await _answer(request)
    raw = request.query_params.get("request")
    pending = _open("pending", raw, max_age=PENDING_TTL_S)
    client = client_from_id(pending["c"]) if pending else None
    if pending is None or client is None:
        return _expired()
    email = signed_in_subject(request)
    if email is None:
        request.session[LOGIN_NEXT] = f"{CONSENT_PATH}?{urlencode({'request': raw})}"
        return RedirectResponse("/login", status_code=303)
    if not await provisioned(email):
        return _message("No traen account", f"{email} has no traen account, so it cannot connect Claude.", status=403)
    csrf = secrets.token_urlsafe(24)
    request.session[_CSRF] = csrf
    who = html.escape(client.client_name or "An application")
    back = html.escape(urlparse(pending["u"]).netloc)
    body = (
        "<h1>Connect Claude to traen</h1>"
        f"<p><strong>{who}</strong> asks to use traen as <strong>{html.escape(email)}</strong>.</p>"
        "<p>It will be able to read your training, plan, thresholds, check-ins and session reports, change "
        "your plan, check-ins, reports and logged activities, and pull your Garmin data — with traen's tools.</p>"
        f"<p class=\"muted\">When you answer, you return to {back}.</p>"
        f"<form method=\"post\" action=\"{CONSENT_PATH}\">"
        f"<input type=\"hidden\" name=\"request\" value=\"{html.escape(raw or '')}\">"
        f"<input type=\"hidden\" name=\"csrf\" value=\"{csrf}\">"
        "<div class=\"actions\">"
        "<button class=\"primary\" type=\"submit\" name=\"decision\" value=\"allow\">Allow</button>"
        "<button type=\"submit\" name=\"decision\" value=\"deny\">Deny</button>"
        "</div></form>"
        f"<p class=\"muted\"><a href=\"/oauth/switch?{html.escape(urlencode({'request': raw}))}\">"
        "Not you? Use another Google account</a></p>"
    )
    return _page("Connect Claude", body, form_origin=_origin(pending["u"]))


async def _answer(request: Request) -> Response:
    form = await request.form()
    raw = str(form.get("request") or "")
    pending = _open("pending", raw, max_age=PENDING_TTL_S)
    if pending is None or not redirect_allowed(str(pending.get("u", ""))):
        return _expired()
    expected = request.session.pop(_CSRF, None) if "session" in request.scope else None
    if not expected or not hmac.compare_digest(expected, str(form.get("csrf") or "")):
        return _message("Please try again", "This answer could not be checked. Start again from Claude.", status=400)
    email = signed_in_subject(request)
    if email is None or not await provisioned(email):
        return _message("No traen account", "Sign in with a traen account to connect Claude.", status=403)
    redirect_uri, state = pending["u"], pending["s"]
    if form.get("decision") != "allow":
        target = construct_redirect_uri(redirect_uri, error="access_denied",
                                        error_description="the athlete declined", state=state)
    else:
        target = construct_redirect_uri(redirect_uri, code=_mint_code(pending, email), state=state)
    return RedirectResponse(target, status_code=303)


async def switch_account(request: Request) -> Response:
    """``/oauth/switch``: sign this browser out of traen and back in with another Google
    account, then return to the same consent question."""
    raw = request.query_params.get("request")
    if _open("pending", raw, max_age=PENDING_TTL_S) is None:
        return _expired()
    request.session.clear()
    request.session[LOGIN_NEXT] = f"{CONSENT_PATH}?{urlencode({'request': raw})}"
    return RedirectResponse("/login?prompt=select_account", status_code=303)


def safe_login_next(value: object) -> str | None:
    """``LOGIN_NEXT`` when it names the consent page, else None — a stored redirect is
    never an open one."""
    return value if isinstance(value, str) and value.startswith(f"{CONSENT_PATH}?") else None


# ── routes ───────────────────────────────────────────────────────────────────


async def _protected_resource(_: Request) -> Response:
    return JSONResponse(protected_resource_metadata(), headers={"Cache-Control": "public, max-age=3600"})


async def _authorization_server(_: Request) -> Response:
    return JSONResponse(authorization_server_metadata(), headers={"Cache-Control": "public, max-age=3600"})


async def _register(request: Request) -> Response:
    """RFC 7591 §3: 201 with the client's information, or 400 with the error."""
    try:
        metadata = OAuthClientMetadata.model_validate(await request.json())
    except (ValueError, ValidationError) as exc:
        return JSONResponse({"error": "invalid_client_metadata", "error_description": str(exc)[:500]},
                            status_code=400)
    try:
        client = register_client(metadata)
    except RegistrationError as exc:
        return JSONResponse({"error": exc.error, "error_description": exc.error_description}, status_code=400)
    return JSONResponse(client.model_dump(mode="json", exclude_none=True), status_code=201,
                        headers={"Cache-Control": "no-store"})


def routes(provider: TraenAuthProvider) -> list[Route]:
    """Every route of the sign-in. The documents, the registration and the token
    endpoint take cross-origin requests, as the SDK's own routes do; the browser pages
    do not."""
    return [
        Route(f"/.well-known/oauth-protected-resource{MCP_PATH}",
              endpoint=cors_middleware(_protected_resource, ["GET", "OPTIONS"]), methods=["GET", "OPTIONS"]),
        Route("/.well-known/oauth-protected-resource",
              endpoint=cors_middleware(_protected_resource, ["GET", "OPTIONS"]), methods=["GET", "OPTIONS"]),
        Route("/.well-known/oauth-authorization-server",
              endpoint=cors_middleware(_authorization_server, ["GET", "OPTIONS"]), methods=["GET", "OPTIONS"]),
        Route("/oauth/register", endpoint=cors_middleware(_register, ["POST", "OPTIONS"]), methods=["POST", "OPTIONS"]),
        Route("/oauth/authorize", endpoint=AuthorizationHandler(provider).handle, methods=["GET", "POST"]),
        Route("/oauth/token", endpoint=cors_middleware(TokenHandler(provider, ClientAuthenticator(provider)).handle,
                                                       ["POST", "OPTIONS"]), methods=["POST", "OPTIONS"]),
        Route(CONSENT_PATH, endpoint=consent, methods=["GET", "POST"]),
        Route("/oauth/switch", endpoint=switch_account, methods=["GET"]),
    ]
