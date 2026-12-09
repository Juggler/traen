"""The Profile screen's Garmin card: which route the sync reads Garmin through, and the athlete's
Personal API key (WORKLOG D219).

``GET /api/garmin`` says the route (``key`` once the sync reads through the athlete's Personal API
key, ``sign_in`` while it uses the unofficial sign-in, ``none``) and, when a key is stored, the day
it was saved, the expiry the athlete gave and whether the sync uses it yet. ``PUT /api/garmin/key``
stores a key the athlete created in Garmin Connect: it first asks Garmin to exchange it, refuses a
key Garmin refuses (422, nothing stored), and stores one Garmin could not be asked about now
(``check: unchecked``), since the next pull tries it again.

The key is a secret: it is encrypted at rest (``traen.garmin.store``), never returned, never
logged, and a refusal never quotes it (the app's 422 handler drops every error's ``input``).
Athlete-scoped via ``require_athlete``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from traen.app.web_auth import require_athlete
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.garmin import personal_api, store
from traen.schemas.storable import StorableBody
from traen.timezone import athlete_day_of_stamp, athlete_today

router = APIRouter(prefix="/api/garmin", tags=["garmin"])
logger = structlog.get_logger(__name__)

_REFUSED = (
    "Garmin did not accept this key. Check that you copied all of it, or create a new one in Garmin Connect."
)


class GarminKeyIn(StorableBody):
    """A Personal API key the athlete created in Garmin Connect, and the expiry they chose there."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    # Printable ASCII only: a key travels in an HTTP header, so anything else is a paste slip
    # (a 422 here, rather than a 500 from the header encoder).
    key: str = Field(min_length=8, max_length=4096, pattern=r"^[!-~]+$")
    expires_on: dt.date | None = None


class GarminKeyOut(BaseModel):
    """What the athlete may see of their stored key: never the key."""

    saved_on: dt.date | None
    expires_on: dt.date | None
    expires_in_days: int | None
    in_use: bool


class GarminStatus(BaseModel):
    """The card's read; after a save, ``check`` says whether Garmin accepted the key just now."""

    route: Literal["key", "sign_in", "none"]
    key: GarminKeyOut | None
    create_key_url: str
    check: Literal["accepted", "unchecked"] | None = None


def _status(check: Literal["accepted", "unchecked"] | None = None) -> GarminStatus:
    with open_session() as s:
        held = store.key_status(s)
    today = athlete_today()
    live = personal_api.PERSONAL_API_LIVE
    key = held["api_key"]
    out = None
    if key is not None:
        out = GarminKeyOut(
            saved_on=athlete_day_of_stamp(key["saved_at"]),
            expires_on=key["expires_on"],
            expires_in_days=personal_api.key_expires_in_days(key["expires_on"], today),
            in_use=live,
        )
    route = "key" if key is not None and live else "sign_in" if held["has_sign_in"] else "none"
    return GarminStatus(route=route, key=out, create_key_url=personal_api.CREATE_KEY_URL, check=check)


@router.get("")
def garmin_status(athlete_id: uuid.UUID = Depends(require_athlete)) -> GarminStatus:
    """The route the sync reads Garmin through, and the stored key's dates."""
    with use_athlete(athlete_id):
        return _status()


@router.put("/key")
def put_garmin_key(body: GarminKeyIn, athlete_id: uuid.UUID = Depends(require_athlete)) -> GarminStatus:
    """Store the athlete's Personal API key once Garmin has been asked to take it."""
    with use_athlete(athlete_id):
        if body.expires_on is not None and body.expires_on < athlete_today():
            raise HTTPException(status_code=422, detail="That expiry date has passed.")
        try:
            personal_api.check_key(body.key)
            check: Literal["accepted", "unchecked"] = "accepted"
        except personal_api.KeyRefused:
            logger.info("garmin key refused at save")
            raise HTTPException(status_code=422, detail=_REFUSED) from None
        except personal_api.PersonalApiError as exc:
            # The message names the status or the error's type, never the key.
            logger.warning("garmin key unchecked at save", reason=str(exc))
            check = "unchecked"
        with open_session() as s:
            store.put_api_key(s, key=body.key, expires_on=body.expires_on)
        logger.info("garmin key stored", check=check)
        return _status(check)
