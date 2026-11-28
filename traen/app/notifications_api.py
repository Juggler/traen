"""Mobile push notifications — the profile card's REST surface.

The athlete manages two things here, both their own: the DEVICES that receive
pushes (the browser's ``PushSubscription``, posted after the "enable
notifications" tap and re-posted on every signed-in open so the record stays
current) and the SWITCHES per notification kind (``SHOWN_KINDS``: check-ins and
plan changes). Plus a test send, so "did it work?" has an
answer on the phone rather than in a log.

What is deliberately NOT here: a way to send an arbitrary notification, or to
manage another athlete's devices. Sends come only from the producers in
``traen/app/tools/`` through ``traen/notifications/dispatch.py``; tenancy is RLS.

Fail-closed like every integration: while VAPID is unconfigured the GET says so
(``configured: false``, no public key) and the subscription + test endpoints
refuse with 409, so a browser can never register a device nothing could sign for.
Athlete-scoped via ``require_athlete``.

A registered endpoint is a URL the athlete's browser supplied, and every push is
the server POSTing encrypted bytes to it. That is Web Push by construction — the
push service is whichever one the browser vendor runs — so it is bounded rather
than removed: only an authenticated, provisioned member of the closed circle can
register one, only ``https`` is accepted, the body is ciphertext only that
device can read, and each POST carries a 10 s timeout.
"""

from __future__ import annotations

import datetime as dt
import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from traen.app.web_auth import require_athlete
from traen.config import get_settings
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.integrations import webpush
from traen.notifications import store
from traen.notifications.dispatch import NotifyOutcome, notify_test
from traen.notifications.kinds import SHOWN_KINDS, kind_copy
from traen.schemas.storable import StorableBody

router = APIRouter(prefix="/api/notifications", tags=["notifications"])

_SUBSCRIPTION_ID_RE = re.compile(r"^ps_[0-9a-f]{6,}$")
_NOT_CONFIGURED = "push notifications are not configured on this server (VAPID_PRIVATE_KEY / VAPID_SUBJECT)"


class SubscriptionKeysIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    p256dh: str = Field(min_length=1)
    auth: str = Field(min_length=1)


class SubscriptionIn(StorableBody):
    """``PushSubscription.toJSON()`` plus the browser's user agent, for the device label."""

    model_config = ConfigDict(extra="ignore")

    endpoint: str = Field(min_length=1)
    keys: SubscriptionKeysIn
    user_agent: str | None = Field(default=None, max_length=400)


class PreferencesIn(StorableBody):
    """The switches to flip — any subset of the shown kinds; omitted kinds keep their state."""

    model_config = ConfigDict(extra="forbid")

    question: bool | None = None
    plan_change: bool | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> "PreferencesIn":
        if not self.changes():
            raise ValueError("name at least one notification kind to change")
        return self

    def changes(self) -> dict[str, bool]:
        return {k: v for k, v in self.model_dump().items() if v is not None}


class KindOut(BaseModel):
    id: str
    label: str
    description: str
    enabled: bool


class DeviceOut(BaseModel):
    id: str
    created_at: dt.datetime
    last_seen_at: dt.datetime
    last_sent_at: dt.datetime | None
    last_error: str | None
    user_agent: str | None


class RecentOut(BaseModel):
    id: str
    kind: str
    title: str
    created_at: dt.datetime
    devices: int
    delivered: int
    failed: int
    error: str | None


class NotificationSettingsOut(BaseModel):
    """Everything the profile card renders, in one read."""

    configured: bool
    # The applicationServerKey the browser subscribes with; None while unconfigured.
    vapid_public_key: str | None
    kinds: list[KindOut]
    devices: list[DeviceOut]
    recent: list[RecentOut]


def _settings_out(s) -> NotificationSettingsOut:
    settings = get_settings()
    configured = webpush.is_configured(settings)
    prefs = store.get_preferences(s)
    return NotificationSettingsOut(
        configured=configured,
        vapid_public_key=webpush.vapid_public_key(settings) if configured else None,
        kinds=[
            KindOut(
                id=kind.value, label=kind_copy(kind).label, description=kind_copy(kind).description,
                enabled=store.enabled(prefs, kind),
            )
            for kind in SHOWN_KINDS
        ],
        devices=[DeviceOut(**store.subscription_view(row)) for row in store.list_subscriptions(s)],
        recent=[RecentOut(**row) for row in store.recent_logs(s)],
    )


def _require_configured() -> None:
    if not webpush.is_configured(get_settings()):
        raise HTTPException(status_code=409, detail=_NOT_CONFIGURED)


@router.get("")
def notification_settings(athlete_id: uuid.UUID = Depends(require_athlete)) -> NotificationSettingsOut:
    """The card's one read: configured?, the public key, the switches, the devices, recent sends."""
    with use_athlete(athlete_id), open_session() as s:
        return _settings_out(s)


@router.post("/subscriptions", status_code=201)
def register_device(payload: SubscriptionIn, athlete_id: uuid.UUID = Depends(require_athlete)) -> DeviceOut:
    """Register this browser's push subscription (idempotent per endpoint — a
    re-post refreshes the keys and ``last_seen_at``)."""
    _require_configured()
    try:
        info = webpush.PushSubscriptionInfo(
            endpoint=payload.endpoint, p256dh=payload.keys.p256dh, auth=payload.keys.auth
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"invalid push subscription: {exc}") from exc
    with use_athlete(athlete_id), open_session() as s:
        row = store.upsert_subscription(
            s, endpoint=info.endpoint, p256dh=info.p256dh, auth=info.auth, user_agent=payload.user_agent
        )
        return DeviceOut(**store.subscription_view(row))


@router.delete("/subscriptions/{subscription_id}", status_code=204)
def forget_device(subscription_id: str, athlete_id: uuid.UUID = Depends(require_athlete)) -> Response:
    """Forget a device (this one, after the browser unsubscribed, or an old phone)."""
    if not _SUBSCRIPTION_ID_RE.match(subscription_id):
        raise HTTPException(status_code=400, detail="invalid subscription id")
    with use_athlete(athlete_id), open_session() as s:
        if not store.remove_subscription(s, subscription_id):
            raise HTTPException(status_code=404, detail="unknown device")
    return Response(status_code=204)


@router.put("/preferences")
def set_preferences(
    payload: PreferencesIn, athlete_id: uuid.UUID = Depends(require_athlete)
) -> NotificationSettingsOut:
    """Flip one or more switches; returns the whole card state."""
    with use_athlete(athlete_id), open_session() as s:
        store.set_preferences(s, payload.changes())
        return _settings_out(s)


@router.post("/test")
def send_test(athlete_id: uuid.UUID = Depends(require_athlete)) -> NotifyOutcome:
    """Push a test message to every device this athlete enabled."""
    _require_configured()
    with use_athlete(athlete_id):
        outcome = notify_test()
    if outcome.skipped == "no_devices":
        raise HTTPException(status_code=404, detail="no device is enabled for notifications yet")
    return outcome
