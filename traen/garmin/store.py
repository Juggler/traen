"""Athlete-scoped Garmin-credential access (step 6) — plaintext in, ciphertext at rest.

Pure functions over a scoped ``Session``: the row's secrets are Fernet-encrypted on
write and decrypted on read (via ``vault``), so callers deal in plaintext and the DB
only ever holds ciphertext. RLS scopes every row to the athlete on the connection —
nothing here names ``athlete_id``; the insert default fills it.

The row holds either Garmin route or both: the unofficial sign-in (email, password, token)
and the official Personal API key (``put_api_key``, WORKLOG D219).
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.garmin_models import GarminCredential
from traen.garmin import vault
from traen.timezone import utc_stamp


def put_credentials(s: Session, *, email: str, password: str) -> dict:
    """Create or replace the athlete's Garmin email + password (encrypted).

    Leaves any existing token untouched — a re-mint replaces the token via
    ``update_token``; a credential edit alone should not drop a live token.
    """
    email = email.strip()
    if not email or not password:
        raise ValueError("both email and password are required")
    row = s.execute(select(GarminCredential)).scalar_one_or_none()
    if row is None:
        s.add(
            GarminCredential(
                email_enc=vault.encrypt(email),
                password_enc=vault.encrypt(password),
                updated_at=utc_stamp(),
            )
        )
    else:
        row.email_enc = vault.encrypt(email)
        row.password_enc = vault.encrypt(password)
        row.updated_at = utc_stamp()
    return {"email": email, "has_token": row is not None and row.token_enc is not None}


def update_token(s: Session, token_blob: str) -> dict:
    """Store a freshly minted/refreshed token blob (encrypted). Requires existing creds.

    Unconditional — for the onboarding mint and the freshener's own grant, where
    the new blob is authoritative by construction. Long-running flows that read
    the token earlier must use :func:`update_token_if_current` instead, so a
    rotation that landed in between (the freshener cron) is never clobbered by
    a stale-lineage write-back.
    """
    row = s.execute(select(GarminCredential)).scalar_one_or_none()
    if row is None:
        raise ValueError("no Garmin credentials on file — onboard the athlete first")
    row.token_enc = vault.encrypt(token_blob)
    row.token_updated_at = utc_stamp()
    row.token_version = (row.token_version or 0) + 1
    return {"token_updated_at": row.token_updated_at, "token_version": row.token_version}


def update_token_if_current(s: Session, token_blob: str, *, expected_version: int) -> dict | None:
    """Compare-and-swap token write: store ``token_blob`` only if the row's
    ``token_version`` still equals ``expected_version`` (the value read when this
    flow started). Returns None — write skipped — when a concurrent rotation
    (freshener, parallel sync) landed first; Garmin rotates refresh tokens per
    grant, so the concurrent lineage is the live one and ours is dead.

    The guard counts writes rather than comparing ``token_updated_at``: a
    timestamp only distinguishes two writes that fall in different clock ticks,
    so back-to-back rotations could both read as "unchanged" and let the stale
    one through. A counter is exact whatever the clock does.
    """
    row = s.execute(select(GarminCredential)).scalar_one_or_none()
    if row is None:
        raise ValueError("no Garmin credentials on file — onboard the athlete first")
    if (row.token_version or 0) != expected_version:
        return None
    row.token_enc = vault.encrypt(token_blob)
    row.token_updated_at = utc_stamp()
    row.token_version = (row.token_version or 0) + 1
    return {"token_updated_at": row.token_updated_at, "token_version": row.token_version}


def get_credentials(s: Session) -> dict | None:
    """The athlete's decrypted credentials + token + Personal API key, or None if neither
    route is on file.

    Returns ``{email, password, token, token_updated_at, token_version, api_key,
    api_key_expires_on}``: ``email`` and ``password`` are None on a row that holds only a
    key, ``token`` is None until a mint has run, ``token_version`` is 0 until then, and
    ``api_key`` is None until the athlete stores one. Pass the ``token_version`` back to
    :func:`update_token_if_current` as the CAS baseline.
    """
    row = s.execute(select(GarminCredential)).scalar_one_or_none()
    if row is None:
        return None
    return {
        "email": _maybe_decrypt(row.email_enc),
        "password": _maybe_decrypt(row.password_enc),
        "token": _maybe_decrypt(row.token_enc),
        "token_updated_at": row.token_updated_at,
        "token_version": row.token_version or 0,
        "api_key": _maybe_decrypt(row.api_key_enc),
        "api_key_expires_on": row.api_key_expires_on,
    }


def _maybe_decrypt(ciphertext: str | None) -> str | None:
    return vault.decrypt(ciphertext) if ciphertext is not None else None


def put_api_key(s: Session, *, key: str, expires_on: dt.date | None) -> None:
    """Store (or replace) the athlete's Personal API key, encrypted, with the expiry they chose.

    Creates the row when the athlete has no Garmin route yet: a key needs no email or password.
    Leaves the unofficial sign-in's columns as they are: while
    ``traen.garmin.personal_api.PERSONAL_API_LIVE`` is on, a stored key is the athlete's route, and
    turning it off sends their pulls back to the sign-in.
    """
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


def key_status(s: Session) -> dict:
    """What the athlete may see of their Garmin routes, nothing decrypted:
    ``{has_sign_in, api_key: None | {saved_at, expires_on}}``."""
    row = s.execute(select(GarminCredential)).scalar_one_or_none()
    if row is None:
        return {"has_sign_in": False, "api_key": None}
    api_key = (
        {"saved_at": row.api_key_saved_at, "expires_on": row.api_key_expires_on}
        if row.api_key_enc is not None
        else None
    )
    return {"has_sign_in": row.token_enc is not None or row.password_enc is not None, "api_key": api_key}


def has_credentials(s: Session) -> bool:
    """Whether the athlete has Garmin credentials on file (token not required)."""
    return s.execute(select(GarminCredential.athlete_id)).scalar_one_or_none() is not None
