"""The Profile screen's Garmin card: whether the sync reads Garmin through the athlete's Personal API
key, the place to store one (WORKLOG D219; the one route since D272), and the place to store the
address of their token relay (D290, ``traen.garmin.personal_api``).

``GET /api/garmin`` says the route (``key`` while a key is stored, else ``none``) and, when a key
is stored, the day it was saved and the expiry the athlete gave; and the day a relay was stored.
``PUT /api/garmin/key`` stores a key the athlete created in Garmin Connect: it first asks for a
token with it (through the relay when one is stored), refuses a key Garmin refuses (422, nothing
stored), and stores one Garmin could not be asked about now (``check: unchecked``), since the next
pull tries it again. ``PUT /api/garmin/relay`` stores a relay's address once the relay answered as
traen's script does, refusing (422) an address that is not a Google Apps Script web app's, a relay
that failed, or a key Garmin refused through it; ``DELETE /api/garmin/relay`` removes it. A token
either save obtained is kept for the next pull.

The key and the relay's address are secrets: encrypted at rest (``traen.garmin.store``), never
returned, never logged, and a refusal never quotes them (the app's 422 handler drops every error's
``input``). Athlete-scoped via ``require_athlete``.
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


class GarminRelayIn(StorableBody):
    """The address of the athlete's token relay: their Google Apps Script web app's ``/exec`` URL."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    url: str = Field(min_length=10, max_length=600)


class GarminRelayOut(BaseModel):
    """What the athlete may see of their stored relay: never its address."""

    saved_on: dt.date | None


class GarminKeyOut(BaseModel):
    """What the athlete may see of their stored key: never the key."""

    saved_on: dt.date | None
    expires_on: dt.date | None
    expires_in_days: int | None


class GarminStatus(BaseModel):
    """The card's read; after a save, ``check`` says whether Garmin accepted the key just now."""

    route: Literal["key", "none"]
    key: GarminKeyOut | None
    relay: GarminRelayOut | None
    create_key_url: str
    check: Literal["accepted", "unchecked"] | None = None


def _status(check: Literal["accepted", "unchecked"] | None = None) -> GarminStatus:
    with open_session() as s:
        key = store.key_status(s)
        relay = store.relay_status(s)
    out = None
    if key is not None:
        out = GarminKeyOut(
            saved_on=athlete_day_of_stamp(key["saved_at"]),
            expires_on=key["expires_on"],
            expires_in_days=personal_api.key_expires_in_days(key["expires_on"], athlete_today()),
        )
    route = "none" if out is None else "key"
    relay_out = None if relay is None else GarminRelayOut(saved_on=athlete_day_of_stamp(relay["saved_at"]))
    return GarminStatus(
        route=route, key=out, relay=relay_out, create_key_url=personal_api.CREATE_KEY_URL, check=check
    )


def _keep(key: str, token: str) -> None:
    with open_session() as s:
        store.put_token(s, key=key, token=token, expires_at=personal_api.token_expires_at(token))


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
        with open_session() as s:
            relay_url = store.get_relay_url(s)
        token = None
        try:
            token = personal_api.check_key(body.key, relay_url=relay_url)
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
        if token is not None:
            _keep(body.key, token)
        logger.info("garmin key stored", check=check)
        return _status(check)


_RELAY_NOT_APPS_SCRIPT = (
    "That isn't a Google Apps Script web app address. Copy the Web app URL that ends in /exec from the deployment."
)
_RELAY_NO_KEY = "Save your Garmin key first: the relay is checked with it."
_RELAY_NOT_PUBLIC = (
    "Google asked for a sign-in before running the script. In Deploy, Manage deployments, set Who has access "
    "to Anyone (not Anyone with Google account), deploy a new version, and save again. If Anyone isn't offered, "
    "your Google account's admin blocks it: make the script in a personal Google account."
)
_RELAY_FAILED = (
    "The script didn't answer as traen's relay does. Check that it is deployed as a web app that anyone can "
    "open, and that you pasted the whole script."
)


@router.put("/relay")
def put_garmin_relay(body: GarminRelayIn, athlete_id: uuid.UUID = Depends(require_athlete)) -> GarminStatus:
    """Store the athlete's token relay once it answered as traen's script does."""
    with use_athlete(athlete_id):
        if not personal_api.RELAY_URL_PATTERN.match(body.url):
            raise HTTPException(status_code=422, detail=_RELAY_NOT_APPS_SCRIPT)
        with open_session() as s:
            key = store.get_api_key(s)
        if key is None:
            raise HTTPException(status_code=422, detail=_RELAY_NO_KEY)
        token = None
        try:
            token = personal_api.check_relay(key, body.url)
            check: Literal["accepted", "unchecked"] = "accepted"
        except personal_api.RelayNotPublic as exc:
            logger.info("garmin relay refused at save", reason=str(exc))
            raise HTTPException(status_code=422, detail=_RELAY_NOT_PUBLIC) from None
        except personal_api.RelayError as exc:
            logger.info("garmin relay refused at save", reason=str(exc))
            raise HTTPException(status_code=422, detail=_RELAY_FAILED) from None
        except personal_api.KeyRefused:
            logger.info("garmin key refused through the relay")
            raise HTTPException(status_code=422, detail=_REFUSED) from None
        except personal_api.PersonalApiError as exc:
            # The relay answered as traen's script does; Garmin did not hand it a token just now.
            logger.warning("garmin relay unchecked at save", reason=str(exc))
            check = "unchecked"
        with open_session() as s:
            store.put_relay_url(s, url=body.url)
        if token is not None:
            _keep(key, token)
        logger.info("garmin relay stored", check=check)
        return _status(check)


@router.delete("/relay")
def delete_garmin_relay(athlete_id: uuid.UUID = Depends(require_athlete)) -> GarminStatus:
    """Remove the athlete's token relay: the next token is asked of Garmin directly."""
    with use_athlete(athlete_id):
        with open_session() as s:
            store.put_relay_url(s, url=None)
        logger.info("garmin relay removed")
        return _status()
