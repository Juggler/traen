"""The brief token: proof that a plan write was authored after a current ``plan_brief`` (P2 §4.1).

**What it guards.** The two plan writes (``put_sessions``, ``put_plan_items``: the gate is
``traen.app.tools.plan_gate``) refuse a call that carries no token (``NO_BRIEF``), and one whose
token is not this server's for this athlete or is older than :data:`MAX_AGE_S` (``STALE_BRIEF``).
The token carries two marks read when the brief was built, each compared with its count at the write
(``STALE_BRIEF`` when it moved): the ``stamp``, the athlete's item revision count, which any item
write moves; and the ``inputs`` mark, the athlete's input in the app
(``traen.interactions.input_log.input_mark``), which a check-in answer, a session comment or report
or a ticked activity moves, and nothing Claude records through a tool. So a write is authored
against the plan as it stood and the athlete's word as it stood, read whole, within a day. It is
not an authentication: the caller is already the athlete its OAuth token names; the token only
binds a write to a brief. Nothing is stored: the token is a signed stamp, as the sign-in's tokens
are.

**The key.** Derived from ``SESSION_SECRET`` with HKDF-SHA256 under this module's own salt and info
(:func:`_derived_key`), in the pattern of ``traen.app.mcp.oauth._derived_key`` but a different
label, so a brief token is never valid as an OAuth token or a session cookie, nor the other way
round. The serializer's salt (``traen-mcp-brief``) separates it again. The key and the secret never
reach a log line or a refusal's message, nor does a token sent: a refusal says only which of the two
codes (a fresh token, signed for the retry, is the one a refusal may carry).

**The payload.** ``{"a": <athlete uuid>, "s": <stamp>, "i": <inputs>}``, signed with its issue time
(``itsdangerous``'s timed serializer, HMAC-SHA256; the signature is compared in constant time by
``hmac.compare_digest`` inside ``itsdangerous``). The athlete is compared in constant time too. A
payload without both marks, each a whole number from 0 (one signed before the input mark), is not a
current token. The payload is signed, not encrypted: it carries the athlete's internal id and two
counts, readable by the athlete's own Claude that holds it, as an OAuth token carries its subject.

**A refusal that hands one out.** When only the input mark moved, the write's refusal lists the new
input and carries a fresh token signed here (:func:`sign`) with the marks the write read under the
item lock, so one informed retry replaces a brief re-read (``traen.app.tools.plan_gate``, "When only
the athlete's input moved"). A moved item stamp hands out none: the plan itself must be read again.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
from functools import lru_cache
from typing import Literal, NamedTuple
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


class BriefMarks(NamedTuple):
    """What a brief token signs beside its athlete: the item revision count and the input mark, and
    when it was issued (the signature's own timestamp, to the second), from which a refusal for new
    input lists that input (``traen.app.tools.plan_gate``)."""

    stamp: int
    inputs: int
    issued: dt.datetime


def sign(athlete_id: UUID | str, stamp: int, inputs: int) -> str:
    """A brief token for ``athlete_id`` at ``stamp`` (their item revision count) and ``inputs`` (their
    input mark), issued now."""
    return _serializer().dumps({"a": str(athlete_id), "s": int(stamp), "i": int(inputs)})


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


def _mark(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def marks_of(token: str | None, athlete_id: UUID | str) -> BriefMarks:
    """The marks a valid brief token carries for ``athlete_id``; :class:`BriefTokenRefused` otherwise.

    None or blank is ``NO_BRIEF``; every token that is sent and no good is ``STALE_BRIEF`` (P4 A.2).
    The signature is checked first; only a token this server signed is read further. Then the
    marks, the athlete, then the age against :data:`MAX_AGE_S`. Another athlete's token answers in a
    forged one's words, whatever its age, so the refusal never says a token is someone's."""
    if not token or not isinstance(token, str) or not token.strip():
        raise BriefTokenRefused("NO_BRIEF", _NONE_SENT)
    try:
        payload, issued = _serializer().loads(token, return_timestamp=True)
    except BadData:
        raise BriefTokenRefused("STALE_BRIEF", _NOT_CURRENT) from None
    athlete = payload.get("a") if isinstance(payload, dict) else None
    stamp = payload.get("s") if isinstance(payload, dict) else None
    inputs = payload.get("i") if isinstance(payload, dict) else None
    if not isinstance(athlete, str) or not _mark(stamp) or not _mark(inputs):
        raise BriefTokenRefused("STALE_BRIEF", _NOT_CURRENT)
    if not hmac.compare_digest(athlete.encode(), str(athlete_id).encode()):
        raise BriefTokenRefused("STALE_BRIEF", _NOT_CURRENT)
    age = (dt.datetime.now(dt.UTC) - issued).total_seconds()
    if age > MAX_AGE_S:
        raise BriefTokenRefused("STALE_BRIEF", f"the brief token is older than 24 hours. {BRIEF_REPAIR}")
    if age < -_FUTURE_SKEW_S:
        raise BriefTokenRefused("STALE_BRIEF", _NOT_CURRENT)
    return BriefMarks(stamp, inputs, issued)
