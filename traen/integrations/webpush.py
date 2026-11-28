"""Outbound Web Push transport — the mobile notification send path.

One HTTP POST per device, straight to the push service the browser handed us
(Apple's ``web.push.apple.com`` for an iPhone Home Screen web app, Google's FCM
for Chrome, Mozilla's autopush for Firefox), carrying:

- **RFC 8291 encryption** (``aes128gcm``, via ``http_ece``): the body is encrypted
  to the device's own P-256 key + auth secret, so the push service relays bytes it
  cannot read.
- **RFC 8292 VAPID** (via ``py_vapid``): a JWT signed with the server's private key
  identifies this app to the push service; the matching public key is what the
  browser was handed as ``applicationServerKey`` when it subscribed.
- **RFC 8030 delivery headers**: ``TTL`` (how long the service holds a message for
  an offline device), ``Urgency``, and an optional ``Topic`` (a later message on
  the same topic replaces an undelivered earlier one).

The *payload* is a **Declarative Web Push** message (WebKit; Safari + iOS 18.4
Home Screen web apps): a JSON document the browser displays itself, no service
worker involved —

    {"web_push": 8030, "notification": {"title": "…", "navigate": "https://…", …}}

WebKit recognises the message by the ``web_push`` marker in the decrypted body
(``NotificationJSONParser.cpp``; no special Content-Type is involved), REQUIRES a
non-empty ``title`` and a valid absolute ``navigate`` URL, and reads ``app_badge``
and ``mutable`` off the OUTER object. Browsers without declarative support get the
same JSON through a service worker ``push`` event that shows the ``notification``
member as-is (``web/public/sw.js``): one payload, both delivery models.

Why not ``pywebpush``: it is a thin wrapper over exactly the two libraries used
here, but pulls in ``requests`` AND ``aiohttp`` (plus six transitive packages) for
one HTTP call the app already makes with ``httpx``. The encryption and header
composition below mirror its ``WebPusher.encode`` / ``_prepare_send_data`` step
for step, and ``tests/traen/integrations/test_webpush.py`` proves the ciphertext
decrypts with the receiver's key — the property that matters.

Fail-closed, like every integration here: no VAPID key → ``PushConfigError``,
never a silent no-op. This module knows nothing about athletes — the notification
layer (``traen/notifications/``) owns subscriptions, preferences and what to send.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from typing import Literal
from urllib.parse import urlsplit

import http_ece
import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid02, VapidException
from py_vapid.utils import b64urldecode, b64urlencode
from pydantic import BaseModel, ConfigDict, Field, field_validator

from traen.config import TraenSettings, get_settings
from traen.db.errors import safe_text

#: The declarative-message marker WebKit's parser expects (the RFC 8030 number).
DECLARATIVE_WEB_PUSH = 8030
#: RFC 8292 caps the token at 24 h; twelve is the conventional half.
VAPID_TOKEN_LIFETIME = dt.timedelta(hours=12)
#: "This subscription no longer exists" (RFC 8030 §7.3) — delete it, do not retry.
GONE_STATUSES = frozenset({404, 410})
#: RFC 8030 §5.3 — the only values a push service accepts.
Urgency = Literal["very-low", "low", "normal", "high"]

# A Topic is at most 32 characters of the base64url alphabet (RFC 8030 §5.4).
_TOPIC_ALPHABET = re.compile(r"[^A-Za-z0-9_-]")
_TOPIC_MAX = 32


class PushConfigError(RuntimeError):
    """VAPID is not configured — refuse, fail-closed."""


class PushSubscriptionGone(RuntimeError):
    """The push service says this subscription is dead (404/410): drop it."""

    def __init__(self, endpoint: str, status_code: int):
        super().__init__(f"push subscription gone ({status_code}): {endpoint}")
        self.endpoint = endpoint
        self.status_code = status_code


class PushDeliveryError(RuntimeError):
    """The push service refused or could not be reached; the subscription stands."""


def _absolute_http_url(value: str, *, what: str) -> str:
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError(f"{what} must be an absolute http(s) URL, got {value!r}")
    return value


class PushSubscriptionInfo(BaseModel):
    """One device's subscription as ``PushSubscription.toJSON()`` reports it —
    the endpoint plus the two client keys the encryption needs."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    endpoint: str
    p256dh: str  # base64url, the device's 65-byte uncompressed P-256 point
    auth: str  # base64url, the device's 16-byte authentication secret

    @field_validator("endpoint")
    @classmethod
    def _https_endpoint(cls, v: str) -> str:
        v = v.strip()
        parts = urlsplit(v)
        if parts.scheme != "https" or not parts.netloc:
            raise ValueError("endpoint must be an https URL")
        return v

    @field_validator("p256dh")
    @classmethod
    def _p256dh_point(cls, v: str) -> str:
        v = v.strip()
        raw = _b64url_bytes(v, what="p256dh")
        if len(raw) != 65 or raw[0] != 0x04:
            raise ValueError("p256dh must be a 65-byte uncompressed P-256 point")
        try:  # the right shape is not yet a point on the curve, which the encryption needs
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)
        except ValueError as exc:
            raise ValueError("p256dh is not a point on P-256") from exc
        return v

    @field_validator("auth")
    @classmethod
    def _auth_secret(cls, v: str) -> str:
        v = v.strip()
        if len(_b64url_bytes(v, what="auth")) != 16:
            raise ValueError("auth must be a 16-byte secret")
        return v

    @property
    def origin(self) -> str:
        """The VAPID ``aud``: the push service's scheme + host."""
        parts = urlsplit(self.endpoint)
        return f"{parts.scheme}://{parts.netloc}"

    @property
    def receiver_key(self) -> bytes:
        return _b64url_bytes(self.p256dh, what="p256dh")

    @property
    def auth_secret(self) -> bytes:
        return _b64url_bytes(self.auth, what="auth")


class DeclarativeNotification(BaseModel):
    """The ``notification`` member — what the device shows and where a tap goes.

    ``title`` and ``navigate`` are the two members WebKit refuses the whole message
    without; ``navigate`` must be absolute (the parser runs ``URL{}`` on it with no
    base, so a path is a SyntaxError). ``tag`` collapses same-tag notifications on
    the device; ``data`` rides along for the service-worker path.
    """

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    navigate: str
    body: str | None = None
    tag: str | None = None
    icon: str | None = None
    lang: str = "en"
    silent: bool | None = None
    data: dict | None = None

    @field_validator("navigate")
    @classmethod
    def _navigate_absolute(cls, v: str) -> str:
        return _absolute_http_url(v, what="navigate")

    @field_validator("icon")
    @classmethod
    def _icon_absolute(cls, v: str | None) -> str | None:
        return None if v is None else _absolute_http_url(v, what="icon")


class DeclarativePush(BaseModel):
    """The whole message body. ``app_badge`` is an OUTER member (WebKit reads it
    there, not inside ``notification``); ``mutable`` is deliberately absent — every
    message here is complete, so a service worker never has to rewrite one."""

    model_config = ConfigDict(extra="forbid")

    notification: DeclarativeNotification
    app_badge: int | None = Field(default=None, ge=0)

    def to_dict(self) -> dict:
        out: dict = {
            "web_push": DECLARATIVE_WEB_PUSH,
            "notification": self.notification.model_dump(exclude_none=True),
        }
        if self.app_badge is not None:
            out["app_badge"] = self.app_badge
        return out

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":"))


# ── keys ─────────────────────────────────────────────────────────────────────


def _b64url_bytes(value: str, *, what: str) -> bytes:
    try:
        return b64urldecode(value.encode("ascii"))
    except Exception as exc:  # noqa: BLE001 — any decode failure is the same bad input
        raise ValueError(f"{what} is not base64url") from exc


def is_configured(settings: TraenSettings | None = None) -> bool:
    """Whether a push can be signed at all (the key + its contact are set)."""
    settings = settings or get_settings()
    return bool((settings.vapid_private_key or "").strip() and (settings.vapid_subject or "").strip())


def vapid_from_settings(settings: TraenSettings | None = None) -> Vapid02:
    """The signer, from the configured private key. ``PushConfigError`` when unset."""
    settings = settings or get_settings()
    if not is_configured(settings):
        raise PushConfigError("VAPID_PRIVATE_KEY / VAPID_SUBJECT are unset — cannot sign a push")
    try:
        return Vapid02.from_string((settings.vapid_private_key or "").strip())
    except Exception as exc:  # noqa: BLE001 — settings validation makes this unreachable in practice
        raise PushConfigError(f"VAPID_PRIVATE_KEY does not parse: {type(exc).__name__}: {safe_text(exc)}") from exc


def public_key_of(vapid: Vapid02) -> str:
    """The ``applicationServerKey`` the browser subscribes with: the uncompressed
    P-256 point, base64url, no padding (65 bytes → 87 characters)."""
    raw = vapid.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return b64urlencode(raw)


def vapid_public_key(settings: TraenSettings | None = None) -> str:
    return public_key_of(vapid_from_settings(settings))


def generate_vapid_private_key() -> str:
    """A fresh private key in the form ``VAPID_PRIVATE_KEY`` takes: the raw 32-byte
    P-256 scalar, base64url. (``Vapid02.from_string`` reads exactly this.)"""
    key = ec.generate_private_key(ec.SECP256R1())
    return b64urlencode(key.private_numbers().private_value.to_bytes(32, "big"))


# ── the send ─────────────────────────────────────────────────────────────────


def encrypt_for(subscription: PushSubscriptionInfo, plaintext: bytes) -> bytes:
    """RFC 8291 ``aes128gcm``: an ephemeral sender key per message, the device's
    key and auth secret on the other side. The salt and the sender's public key
    travel in the body's own header, so no extra HTTP headers are needed."""
    sender_key = ec.generate_private_key(ec.SECP256R1())
    return http_ece.encrypt(
        plaintext,
        private_key=sender_key,
        dh=subscription.receiver_key,
        auth_secret=subscription.auth_secret,
        version="aes128gcm",
    )


def vapid_headers(vapid: Vapid02, *, audience: str, subject: str, now: dt.datetime | None = None) -> dict[str, str]:
    """``{"Authorization": "vapid t=<jwt>,k=<public key>"}`` for one push service."""
    now = now or dt.datetime.now(dt.timezone.utc)
    claims = {"aud": audience, "sub": subject, "exp": int((now + VAPID_TOKEN_LIFETIME).timestamp())}
    try:
        return vapid.sign(claims)
    except VapidException as exc:
        raise PushConfigError(str(exc)) from exc


def _topic(value: str) -> str:
    return _TOPIC_ALPHABET.sub("-", value)[:_TOPIC_MAX]


def send_push(
    subscription: PushSubscriptionInfo,
    push: DeclarativePush,
    *,
    settings: TraenSettings | None = None,
    ttl: int | None = None,
    urgency: Urgency = "normal",
    topic: str | None = None,
    timeout: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> None:
    """Encrypt ``push`` for one device and hand it to its push service.

    Raises ``PushConfigError`` (nothing configured), ``PushSubscriptionGone``
    (404/410 — the caller deletes the subscription) or ``PushDeliveryError``
    (anything else, transport failures included). ``transport`` exists for tests.
    """
    settings = settings or get_settings()
    vapid = vapid_from_settings(settings)
    body = encrypt_for(subscription, push.to_json().encode("utf-8"))
    headers = {
        **vapid_headers(vapid, audience=subscription.origin, subject=(settings.vapid_subject or "").strip()),
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": str(settings.push_ttl_seconds if ttl is None else ttl),
        "Urgency": urgency,
    }
    if topic:
        headers["Topic"] = _topic(topic)
    try:
        with httpx.Client(timeout=timeout, transport=transport) as client:
            resp = client.post(subscription.endpoint, content=body, headers=headers)
    except httpx.HTTPError as exc:
        raise PushDeliveryError(f"push service unreachable: {type(exc).__name__}: {exc}") from exc
    if resp.status_code in GONE_STATUSES:
        raise PushSubscriptionGone(subscription.endpoint, resp.status_code)
    if resp.status_code >= 300:
        raise PushDeliveryError(f"push service answered {resp.status_code}: {resp.text[:200]}")
