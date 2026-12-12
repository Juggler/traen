"""Athlete-scoped access to the athlete's Garmin Personal API key — plaintext in, ciphertext at rest.

Pure functions over a scoped ``Session``: the key is Fernet-encrypted on write and decrypted on
read (via ``vault``), so callers deal in plaintext and the DB only ever holds ciphertext. RLS scopes
every row to the athlete on the connection — nothing here names ``athlete_id``; the insert default
fills it. The row's columns of the retired unofficial sign-in are not mapped
(``traen.db.garmin_models``, WORKLOG D272).
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.garmin_models import GarminCredential
from traen.garmin import vault
from traen.timezone import utc_stamp


def get_api_key(s: Session) -> str | None:
    """The athlete's decrypted Personal API key, or None while they have stored none."""
    row = s.execute(select(GarminCredential)).scalar_one_or_none()
    if row is None or row.api_key_enc is None:
        return None
    return vault.decrypt(row.api_key_enc)


def put_api_key(s: Session, *, key: str, expires_on: dt.date | None) -> None:
    """Store (or replace) the athlete's Personal API key, encrypted, with the expiry they chose.

    Creates the row when the athlete has none yet."""
    key = key.strip()
    if not key:
        raise ValueError("an API key is required")
    row = s.execute(select(GarminCredential)).scalar_one_or_none()
    now = utc_stamp()
    if row is None:
        row = GarminCredential(updated_at=now)
        s.add(row)
    row.api_key_enc = vault.encrypt(key)
    row.api_key_expires_on = expires_on
    row.api_key_saved_at = now
    row.updated_at = now


def key_status(s: Session) -> dict | None:
    """What the athlete may see of their stored key, nothing decrypted: ``{saved_at, expires_on}``,
    or None while they have stored none."""
    row = s.execute(select(GarminCredential)).scalar_one_or_none()
    if row is None or row.api_key_enc is None:
        return None
    return {"saved_at": row.api_key_saved_at, "expires_on": row.api_key_expires_on}
