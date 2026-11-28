"""Web Push transport unit tests — no real network.

Proves the three things a push service will check: the body decrypts with the
receiver's own key (RFC 8291), the VAPID token verifies against the public key it
carries (RFC 8292), and the delivery headers are the RFC 8030 ones. Then the
payload contract WebKit's declarative parser enforces, and every failure mode's
mapping (gone vs. retryable vs. unconfigured).
"""

from __future__ import annotations

import json

import http_ece
import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid02
from py_vapid.utils import b64urlencode

from traen.config import TraenSettings
from traen.integrations.webpush import (
    DECLARATIVE_WEB_PUSH,
    DeclarativeNotification,
    DeclarativePush,
    PushConfigError,
    PushDeliveryError,
    PushSubscriptionGone,
    PushSubscriptionInfo,
    encrypt_for,
    generate_vapid_private_key,
    send_push,
    vapid_public_key,
)


def _device():
    """A browser-side key pair + auth secret, as PushSubscription.toJSON() carries them."""
    key = ec.generate_private_key(ec.SECP256R1())
    point = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    auth = b"\x01" * 16
    sub = PushSubscriptionInfo(
        endpoint="https://web.push.apple.com/QGxyz123",
        p256dh=b64urlencode(point),
        auth=b64urlencode(auth),
    )
    return key, auth, sub


def _settings(**over) -> TraenSettings:
    kwargs = {"vapid_private_key": generate_vapid_private_key(), "vapid_subject": "mailto:coach@traen.org"}
    kwargs.update(over)
    return TraenSettings(_env_file=None, **kwargs)


def _push(**over) -> DeclarativePush:
    return DeclarativePush(
        notification=DeclarativeNotification(
            title="Your coach has a question",
            navigate="https://app.traen.org/#/today",
            body="What do you weigh at the moment?",
            tag="traen-question-q_1",
            **over,
        )
    )


# ── the payload contract (what WebKit's NotificationJSONParser requires) ─────


def test_declarative_payload_has_the_marker_and_the_two_required_members():
    doc = _push().to_dict()
    assert doc["web_push"] == DECLARATIVE_WEB_PUSH == 8030
    n = doc["notification"]
    assert n["title"] and n["navigate"].startswith("https://")
    # Optional members that are unset are ABSENT, not null — WebKit type-checks
    # every present member and a JSON null is "not a string".
    assert "icon" not in n and "silent" not in n and "data" not in n
    assert "app_badge" not in doc


def test_app_badge_sits_on_the_outer_object():
    doc = DeclarativePush(notification=_push().notification, app_badge=3).to_dict()
    assert doc["app_badge"] == 3
    assert "app_badge" not in doc["notification"]


def test_navigate_must_be_an_absolute_url():
    with pytest.raises(ValueError, match="navigate"):
        DeclarativeNotification(title="x", navigate="/#/today")
    with pytest.raises(ValueError, match="icon"):
        DeclarativeNotification(title="x", navigate="https://app.traen.org/", icon="/icon-192.png")


def test_title_must_not_be_empty():
    with pytest.raises(ValueError):
        DeclarativeNotification(title="", navigate="https://app.traen.org/")


def test_subscription_info_validates_the_client_keys():
    _, _, sub = _device()
    with pytest.raises(ValueError, match="https"):
        PushSubscriptionInfo(endpoint="http://insecure.example/x", p256dh=sub.p256dh, auth=sub.auth)
    with pytest.raises(ValueError, match="p256dh"):
        PushSubscriptionInfo(endpoint=sub.endpoint, p256dh=b64urlencode(b"\x04" + b"\x00" * 10), auth=sub.auth)
    # The right length and prefix, but not a point on the curve: encrypting to it would raise.
    with pytest.raises(ValueError, match="p256dh is not a point on P-256"):
        PushSubscriptionInfo(endpoint=sub.endpoint, p256dh=b64urlencode(b"\x04" + b"\x01" * 64), auth=sub.auth)
    with pytest.raises(ValueError, match="auth"):
        PushSubscriptionInfo(endpoint=sub.endpoint, p256dh=sub.p256dh, auth=b64urlencode(b"\x00" * 8))
    assert sub.origin == "https://web.push.apple.com"


# ── the crypto: encrypt here, decrypt as the device would ────────────────────


def test_encryption_round_trips_to_the_receiver_key():
    key, auth, sub = _device()
    plaintext = _push().to_json().encode("utf-8")

    body = encrypt_for(sub, plaintext)

    assert body != plaintext
    decrypted = http_ece.decrypt(body, private_key=key, auth_secret=auth, version="aes128gcm")
    assert json.loads(decrypted)["web_push"] == 8030


def test_each_send_uses_a_fresh_ephemeral_sender_key():
    _, _, sub = _device()
    a = encrypt_for(sub, b"same")
    b = encrypt_for(sub, b"same")
    assert a != b  # a different salt and sender key every time (RFC 8291 §3.1)


# ── the wire: headers a push service checks ──────────────────────────────────


def _mock(status=201, capture=None, raise_exc=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if raise_exc is not None:
            raise raise_exc
        if capture is not None:
            capture.append(request)
        return httpx.Response(status, text="" if status < 300 else "nope")

    return httpx.MockTransport(handler)


def test_send_posts_encrypted_body_with_vapid_and_delivery_headers():
    key, auth, sub = _device()
    settings = _settings()
    seen: list[httpx.Request] = []

    send_push(sub, _push(), settings=settings, ttl=3600, urgency="high", topic="traen question/1",
              transport=_mock(201, seen))

    [req] = seen
    assert str(req.url) == sub.endpoint
    assert req.headers["content-encoding"] == "aes128gcm"
    assert req.headers["content-type"] == "application/octet-stream"
    assert req.headers["ttl"] == "3600"
    assert req.headers["urgency"] == "high"
    # Topic is sanitised to the base64url alphabet (RFC 8030 §5.4).
    assert req.headers["topic"] == "traen-question-1"
    # The VAPID token verifies against the key it carries, and that key is the one
    # the browser was handed as applicationServerKey.
    authz = req.headers["authorization"]
    assert authz.startswith("vapid t=")
    assert Vapid02.verify(authz) is True
    assert authz.split(",k=")[1] == vapid_public_key(settings)
    # And the body is the encrypted declarative message.
    decrypted = http_ece.decrypt(req.content, private_key=key, auth_secret=auth, version="aes128gcm")
    assert json.loads(decrypted)["notification"]["title"] == "Your coach has a question"


def test_ttl_defaults_to_the_configured_day():
    _, _, sub = _device()
    seen: list[httpx.Request] = []
    send_push(sub, _push(), settings=_settings(), transport=_mock(201, seen))
    assert seen[0].headers["ttl"] == "86400"
    assert "topic" not in seen[0].headers


@pytest.mark.parametrize("status", [404, 410])
def test_gone_statuses_mean_delete_the_subscription(status):
    _, _, sub = _device()
    with pytest.raises(PushSubscriptionGone) as exc:
        send_push(sub, _push(), settings=_settings(), transport=_mock(status))
    assert exc.value.status_code == status and exc.value.endpoint == sub.endpoint


def test_other_refusals_are_delivery_errors_that_keep_the_subscription():
    _, _, sub = _device()
    with pytest.raises(PushDeliveryError) as exc:
        send_push(sub, _push(), settings=_settings(), transport=_mock(429))
    assert str(exc.value) == "push service answered 429: nope"


def test_transport_failures_are_delivery_errors():
    _, _, sub = _device()
    boom = httpx.ConnectError("connection refused")
    with pytest.raises(PushDeliveryError, match="unreachable"):
        send_push(sub, _push(), settings=_settings(), transport=_mock(raise_exc=boom))


def test_unconfigured_fails_closed():
    _, _, sub = _device()
    with pytest.raises(PushConfigError):
        send_push(sub, _push(), settings=TraenSettings(_env_file=None), transport=_mock(201))
    with pytest.raises(PushConfigError):
        vapid_public_key(TraenSettings(_env_file=None))


# ── the key pair ─────────────────────────────────────────────────────────────


def test_generated_key_parses_and_derives_an_uncompressed_public_point():
    private = generate_vapid_private_key()
    assert len(private) == 43  # 32 raw bytes, base64url, unpadded
    public = vapid_public_key(_settings(vapid_private_key=private))
    assert len(public) == 87  # 65 bytes: 0x04 + x + y
    assert public.startswith("B")  # base64url of a leading 0x04 byte
    assert public == vapid_public_key(_settings(vapid_private_key=private))  # derived, stable
