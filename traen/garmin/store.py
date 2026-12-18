"""Athlete-scoped access to the athlete's Garmin Personal API key, their token relay's address and the
kept access token (WORKLOG D219, D290) — plaintext in, ciphertext at rest.

Pure functions over a scoped ``Session``: each secret is Fernet-encrypted on write and decrypted on
read (via ``vault``), so callers deal in plaintext and the DB only ever holds ciphertext. RLS scopes
every row to the athlete on the connection — nothing here names ``athlete_id``; the insert default
fills it. A new key drops the kept token, which was the old key's.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.garmin_models import GarminCredential
from traen.garmin import vault
from traen.refusal import Refused
from traen.timezone import utc_stamp

#: A kept token is used only while it has at least this long left: a pull may run for minutes, and
#: a token that ends mid-pull would fail its last calls.
TOKEN_MARGIN = dt.timedelta(minutes=30)


def _row(s: Session) -> GarminCredential | None:
    return s.execute(select(GarminCredential)).scalar_one_or_none()


def _row_for_write(s: Session) -> GarminCredential:
    row = _row(s)
    if row is None:
        row = GarminCredential(updated_at=utc_stamp())
        s.add(row)
    return row


def get_api_key(s: Session) -> str | None:
    """The athlete's decrypted Personal API key, or None while they have stored none."""
    row = _row(s)
    if row is None or row.api_key_enc is None:
        return None
    return vault.decrypt(row.api_key_enc)


def put_api_key(s: Session, *, key: str, expires_on: dt.date | None) -> None:
    """Store (or replace) the athlete's Personal API key, encrypted, with the expiry they chose.

    Creates the row when the athlete has none yet."""
    key = key.strip()
    if not key:
        raise Refused("an API key is required")
    row = _row_for_write(s)
    now = utc_stamp()
    row.api_key_enc = vault.encrypt(key)
    row.api_key_expires_on = expires_on
    row.api_key_saved_at = now
    row.api_token_enc = None
    row.api_token_expires_at = None
    row.updated_at = now


def key_status(s: Session) -> dict | None:
    """What the athlete may see of their stored key, nothing decrypted: ``{saved_at, expires_on}``,
    or None while they have stored none."""
    row = _row(s)
    if row is None or row.api_key_enc is None:
        return None
    return {"saved_at": row.api_key_saved_at, "expires_on": row.api_key_expires_on}


def get_relay_url(s: Session) -> str | None:
    """The athlete's token relay's address, decrypted, or None while they have stored none."""
    row = _row(s)
    if row is None or row.relay_url_enc is None:
        return None
    return vault.decrypt(row.relay_url_enc)


def put_relay_url(s: Session, *, url: str | None) -> None:
    """Store (or, with None, remove) the athlete's token relay's address, encrypted."""
    row = _row_for_write(s)
    now = utc_stamp()
    row.relay_url_enc = None if url is None else vault.encrypt(url)
    row.relay_saved_at = None if url is None else now
    row.updated_at = now


def relay_status(s: Session) -> dict | None:
    """What the athlete may see of their relay, nothing decrypted: ``{saved_at}``, or None."""
    row = _row(s)
    if row is None or row.relay_url_enc is None:
        return None
    return {"saved_at": row.relay_saved_at}


def get_token(s: Session, *, now: dt.datetime | None = None) -> str | None:
    """The kept access token, decrypted, while it has :data:`TOKEN_MARGIN` or more left; else None."""
    row = _row(s)
    if row is None or row.api_token_enc is None or row.api_token_expires_at is None:
        return None
    ends = dt.datetime.fromisoformat(row.api_token_expires_at)
    if ends - (now or dt.datetime.now(dt.UTC)) < TOKEN_MARGIN:
        return None
    return vault.decrypt(row.api_token_enc)


def put_token(s: Session, *, key: str, token: str, expires_at: dt.datetime | None) -> None:
    """Keep the access token obtained for ``key`` until ``expires_at`` (UTC). It is not kept, and the
    row is left as it was, when its end is unknown or ``key`` is no longer the stored key (a pull that
    overlapped the athlete replacing it): a token is its key's."""
    row = _row(s)
    if row is None or row.api_key_enc is None or expires_at is None:
        return
    if vault.decrypt(row.api_key_enc) != key.strip():
        return
    row.api_token_enc = vault.encrypt(token)
    row.api_token_expires_at = expires_at.astimezone(dt.UTC).isoformat()


def drop_token(s: Session) -> None:
    """Forget the kept access token (Garmin stopped taking it)."""
    row = _row(s)
    if row is not None:
        row.api_token_enc = None
        row.api_token_expires_at = None
