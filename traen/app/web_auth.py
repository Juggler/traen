"""Request → athlete for the REST layer (step 4).

The browser REST surface authenticates per HTTP request: the subject resolves to its
``users`` row and so to the athlete. Fail-closed: no subject → 401, unknown subject
→ 403 (the closed circle).

Subject source:
1. **Browser session** — ``request.session["email"]``, set by the Google login in
   4c (Starlette SessionMiddleware).
2. **Dev fallback** — ``settings.dev_subject`` when ``auth_mode == "dev"``.
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict

from traen.config import get_settings
from traen.db.tenancy import UnknownSubjectError, record_seen, resolve_athlete_id

_PASSIVE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _stamp_if_active(request: Request, subject: str) -> None:
    """Non-GET = a deliberate act (a toggle, a form) → engagement.

    GETs are deliberately NOT stamped: the SPA refetches on the midnight
    rollover (App.svelte), so a tab left open forever would read as an engaged
    athlete and ``last_seen_at`` would stop answering "has this person been here
    lately?" for the operator who reads it. The read-only visit signal is the
    explicit dashboard beacon (``POST /api/seen``) instead.
    """
    if request.method not in _PASSIVE_METHODS:
        record_seen(subject)


def signed_in_subject(request: Request) -> str | None:
    """Who the browser is signed in as, or None: the session's email (set by the Google login once it
    found the email provisioned), else ``settings.dev_subject`` when ``auth_mode == "dev"``. The one
    reading of the login: the REST dependencies below, ``/me`` and the MCP consent page
    (``traen.app.mcp.oauth``) each decide from it."""
    if "session" in request.scope:
        email = request.session.get("email")
        if email:
            return email
    settings = get_settings()
    if settings.auth_mode == "dev" and settings.dev_subject:
        return settings.dev_subject
    return None


class Identity(BaseModel):
    """The caller's subject + athlete id: REST needs the athlete id for RLS, and the
    subject names the caller to whatever it writes."""

    model_config = ConfigDict(frozen=True)

    subject: str
    athlete_id: uuid.UUID


def require_identity(request: Request) -> Identity:
    """FastAPI dependency: the caller's subject + athlete id, or 401 (signed out) / 403 (not
    provisioned) fail-closed. A deliberate act (not a GET) stamps the caller as seen."""
    subject = signed_in_subject(request)
    if subject is None:
        raise HTTPException(status_code=401, detail="not authenticated")
    try:
        identity = Identity(subject=subject, athlete_id=resolve_athlete_id(subject))
    except UnknownSubjectError as exc:
        raise HTTPException(status_code=403, detail="not provisioned") from exc
    _stamp_if_active(request, subject)
    return identity


def require_athlete(request: Request) -> uuid.UUID:
    """FastAPI dependency: the caller's athlete id, by :func:`require_identity`.

    Returns the id; the endpoint wraps its work in ``use_athlete(id)`` so RLS
    scopes it (kept explicit rather than relying on cross-dependency ContextVar
    propagation).
    """
    return require_identity(request).athlete_id
