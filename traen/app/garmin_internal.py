"""Internal freshener bridge (step 6c) — the app side of the token-refresh loop.

The Cloudflare token-freshener Worker is the one thing that can run Garmin's OAuth
refresh grant (Garmin's token endpoint answers Cloudflare's network, not a datacenter IP).
It stays a **stateless egress relay**: these Bearer-gated endpoints hand it the
refresh material for every onboarded athlete and take back the rotated tokens —
the Fernet key and all DB access stay inside the app. Not the athlete OAuth surface
(no user session); authenticated by the shared ``freshener_key``.
"""

from __future__ import annotations

import hmac
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from traen import job_queue
from traen.config import get_settings
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.garmin import store, tokens

router = APIRouter(prefix="/internal/garmin", tags=["internal"])


def _require_freshener(authorization: str = Header(default="")) -> None:
    """Gate on the shared Bearer secret; 404 when unconfigured (surface hidden)."""
    key = get_settings().freshener_key
    if not key:
        raise HTTPException(status_code=404, detail="not found")
    presented = authorization[7:] if authorization.startswith("Bearer ") else ""
    # Constant-time compare — a shared-secret gate, like the Worker's own inbound
    # check (crypto.subtle.timingSafeEqual); don't leak the secret via timing. As bytes:
    # compare_digest refuses a non-ASCII str with a TypeError, which was a 500, not a 401.
    if not hmac.compare_digest(presented.encode(), key.encode()):
        raise HTTPException(status_code=401, detail="unauthorized")


class RotatedItem(BaseModel):
    """One athlete's rotated token, returned by the Worker after the grant."""

    athlete_id: str
    di_token: str
    di_refresh_token: str
    di_client_id: str


@router.get("/refresh-set", dependencies=[Depends(_require_freshener)])
def refresh_set() -> dict:
    """Every onboarded athlete's ``{athlete_id, di_client_id, di_refresh_token}``."""
    items: list[dict] = []
    for athlete_id in job_queue.athlete_ids():
        with use_athlete(athlete_id), open_session() as s:
            creds = store.get_credentials(s)
        if creds is None or creds["token"] is None:
            continue
        try:
            di = tokens.extract_di(creds["token"])
        except (ValueError, KeyError):
            continue  # a malformed/legacy token — skip, don't break the whole set
        items.append({"athlete_id": str(athlete_id), **di})
    return {"items": items}


@router.post("/refresh-set", dependencies=[Depends(_require_freshener)])
def apply_refresh(rotated: list[RotatedItem]) -> dict:
    """Persist each athlete's rotated token (folded back into the stored blob)."""
    applied = 0
    for item in rotated:
        blob = tokens.make_di_blob(
            di_token=item.di_token,
            di_refresh_token=item.di_refresh_token,
            di_client_id=item.di_client_id,
        )
        with use_athlete(uuid.UUID(item.athlete_id)), open_session() as s:
            if store.has_credentials(s):
                store.update_token(s, blob)
                applied += 1
    return {"applied": applied}
