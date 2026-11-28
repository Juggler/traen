"""The brief token: proof that a plan-item write was authored after a current ``plan_brief`` (P2 §4.1).

**What it guards.** The two plan writes (``put_sessions``, ``put_plan_items``: the gate is
``traen.app.tools.plan_gate``) refuse a call that carries no token (``NO_BRIEF``), and one whose
token is not this server's for this athlete or is older than :data:`MAX_AGE_S` (``STALE_BRIEF``).
The token's ``stamp`` (the athlete's item revision count when the brief was built) is compared with
the count at the write (``STALE_BRIEF`` when any item write landed since), so a write is authored
against the plan as it stood, read whole, within a day. It is not an authentication: the caller is
already the athlete its OAuth token names; the token only binds a write to a brief. Nothing is
stored: the token is a signed stamp, as the sign-in's tokens are.

**The key.** Derived from ``SESSION_SECRET`` with HKDF-SHA256 under this module's own salt and info
(:func:`_derived_key`), in the pattern of ``traen.app.mcp.oauth._derived_key`` but a different
label, so a brief token is never valid as an OAuth token or a session cookie, nor the other way
round. The serializer's salt (``traen-mcp-brief``) separates it again. The key, the secret and the
token never reach a log line or a refusal's message: a refusal says only which of the two codes.

**The payload.** ``{"a": <athlete uuid>, "s": <stamp>}``, signed with its issue time
(``itsdangerous``'s timed serializer, HMAC-SHA256; the signature is compared in constant time by
``hmac.compare_digest`` inside ``itsdangerous``). The athlete is compared in constant time too. The
payload is signed, not encrypted: it carries the athlete's internal id and a count, readable by the
athlete's own Claude that holds it, as an OAuth token carries its subject.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
from functools import lru_cache
from typing import Literal
from uuid import UUID

from itsdangerous import BadData, URLSafeTimedSerializer

from traen.config import get_settings

#: A brief token is current for 24 hours from its issue (the design's J).
MAX_AGE_S = 24 * 60 * 60
#: A token issued this far in the future of the server's clock is not this server's.
_FUTURE_SKEW_S = 300
_SALT = "traen-mcp-brief"


@lru_cache(maxsize=4)
def _derived_key(secret: str) -> bytes:
    """The brief token's signing key, derived from ``SESSION_SECRET`` under its own label."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"traen /mcp brief token",
                info=b"signing key v1").derive(secret.encode())


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(_derived_key(get_settings().session_secret), salt=_SALT,
                                  signer_kwargs={"digest_method": hashlib.sha256})


def sign(athlete_id: UUID | str, stamp: int) -> str:
    """A brief token for ``athlete_id`` at ``stamp`` (their item revision count), issued now."""
    return _serializer().dumps({"a": str(athlete_id), "s": int(stamp)})


class BriefTokenRefused(Exception):
    """A brief token that does not let a write through. ``code`` is ``NO_BRIEF`` (none was sent) or
    ``STALE_BRIEF`` (one was sent and is no good: older than a day, not signed here, or another
    athlete's); the message names the repair and never quotes the token."""

    def __init__(self, code: Literal["NO_BRIEF", "STALE_BRIEF"], message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


BRIEF_REPAIR = "Call plan_brief() and write with the brief_token it returns. Nothing was written."
#: ``NO_BRIEF``'s words: a chat opened before the gate has no plan_brief to call.
_NONE_SENT = f"the write carries no brief token. A chat without plan_brief must be restarted. {BRIEF_REPAIR}"
_NOT_CURRENT = f"the brief token is not a current one of this plan. {BRIEF_REPAIR}"


def stamp_of(token: str | None, athlete_id: UUID | str) -> int:
    """The stamp a valid brief token carries for ``athlete_id``; :class:`BriefTokenRefused` otherwise.

    None or blank is ``NO_BRIEF``; every token that is sent and no good is ``STALE_BRIEF`` (P4 A.2).
    The signature is checked first; only a token this server signed is read further. Then the
    athlete, then the age against :data:`MAX_AGE_S`. Another athlete's token answers in a forged
    one's words, whatever its age, so the refusal never says a token is someone's."""
    if not token or not isinstance(token, str) or not token.strip():
        raise BriefTokenRefused("NO_BRIEF", _NONE_SENT)
    try:
        payload, issued = _serializer().loads(token, return_timestamp=True)
    except BadData:
        raise BriefTokenRefused("STALE_BRIEF", _NOT_CURRENT) from None
    athlete = payload.get("a") if isinstance(payload, dict) else None
    stamp = payload.get("s") if isinstance(payload, dict) else None
    if not isinstance(athlete, str) or not isinstance(stamp, int) or isinstance(stamp, bool) or stamp < 0:
        raise BriefTokenRefused("STALE_BRIEF", _NOT_CURRENT)
    if not hmac.compare_digest(athlete.encode(), str(athlete_id).encode()):
        raise BriefTokenRefused("STALE_BRIEF", _NOT_CURRENT)
    age = (dt.datetime.now(dt.UTC) - issued).total_seconds()
    if age > MAX_AGE_S:
        raise BriefTokenRefused("STALE_BRIEF", f"the brief token is older than 24 hours. {BRIEF_REPAIR}")
    if age < -_FUTURE_SKEW_S:
        raise BriefTokenRefused("STALE_BRIEF", _NOT_CURRENT)
    return stamp
