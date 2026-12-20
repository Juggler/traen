"""Shared fixtures for the notification tests: a device's keys, a configured
server, and a capture of what the dispatcher would have sent."""

from __future__ import annotations

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid.utils import b64urlencode

from traen.integrations.webpush import PushSubscriptionGone, generate_vapid_private_key

VAPID_SUBJECT = "mailto:coach@traen.org"


def device_keys() -> dict[str, str]:
    """``{p256dh, auth}`` as a browser's PushSubscription.toJSON() would carry them."""
    key = ec.generate_private_key(ec.SECP256R1())
    point = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return {"p256dh": b64urlencode(point), "auth": b64urlencode(b"\x02" * 16)}


def configure_push(monkeypatch) -> str:
    """Point settings at a fresh VAPID pair; returns the private key."""
    key = generate_vapid_private_key()
    monkeypatch.setenv("VAPID_PRIVATE_KEY", key)
    monkeypatch.setenv("VAPID_SUBJECT", VAPID_SUBJECT)
    return key


class SendCapture:
    """A stand-in for ``webpush.send_push``: records every (subscription, push)
    and answers per endpoint — accept by default, or raise what ``failures`` says."""

    def __init__(self):
        self.sent: list[tuple] = []
        self.failures: dict[str, Exception] = {}

    def gone(self, endpoint: str) -> None:
        self.failures[endpoint] = PushSubscriptionGone(endpoint, 410)

    # No ``topic`` and no ``**_``: a dispatch that passes a Topic again raises here, and
    # the push counts as failed (Apple refuses every push that carries one, D303).
    def __call__(self, subscription, push, *, settings, urgency="normal"):
        self.sent.append((subscription, push, urgency))
        exc = self.failures.get(subscription.endpoint)
        if exc is not None:
            raise exc

    @property
    def payloads(self) -> list[dict]:
        return [push.to_dict() for _, push, _ in self.sent]


def capture_sends(monkeypatch) -> SendCapture:
    cap = SendCapture()
    monkeypatch.setattr("traen.notifications.dispatch._send", cap)
    return cap
