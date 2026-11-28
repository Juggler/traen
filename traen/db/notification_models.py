"""Mobile push notifications — the tables behind ``traen/notifications/``.

Three athlete-scoped tables (RLS, like the rest of the interactive layer),
written from the dashboard's profile card and the notification dispatcher, read
by nothing that coaches: a notification is a pointer back to the dashboard, never
a store the coach reasons over.

- ``push_subscriptions`` — one row per DEVICE the athlete enabled: the push
  service endpoint the browser handed out plus the two client keys the payload is
  encrypted to (``traen/integrations/webpush.py``). ``(athlete_id, endpoint)`` is
  UNIQUE, so the dashboard's "re-post my subscription on every open" is an
  idempotent upsert that refreshes ``last_seen_at``, never a duplicate device. A
  push service answering 404/410 means the device unsubscribed (or the browser
  rotated the endpoint) and the row is deleted by the dispatcher.
- ``notification_preferences`` — the per-kind switches, ONE row per athlete
  (``athlete_id`` is the primary key), created on first read with every kind on.
  One Boolean column per ``NotificationKind`` that has a switch; the lockstep between
  the enum and the columns is asserted in ``tests/traen/notifications/test_kinds.py``
  so a new kind cannot ship silently un-switchable.
- ``notification_log`` — one row per dispatched notification: what was sent, to
  how many devices, how many accepted. The audit trail AND the coalescing source:
  a ``plan_change`` is sent at most once per window, judged from this table rather
  than from process memory, so a burst of ``put_sessions`` writes buzzes the phone
  once, whichever process handles each write.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, Index, Integer, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base, UTCDateTime
from traen.db.identity import AthleteScopedMixin, athlete_id_column


class PushSubscription(AthleteScopedMixin, Base):
    """One device's Web Push subscription — ``PushSubscription.toJSON()`` as rows."""

    __tablename__ = "push_subscriptions"

    id: Mapped[str] = mapped_column(Text, primary_key=True)  # ps_<hex>, server-assigned
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)  # the push service URL for this device
    p256dh: Mapped[str] = mapped_column(Text, nullable=False)  # base64url, the device's P-256 public point
    auth: Mapped[str] = mapped_column(Text, nullable=False)  # base64url, the device's 16-byte auth secret
    # The browser's User-Agent at subscribe time — only so the profile card can
    # label the device ("iPhone · Safari"); never read by anything else.
    user_agent: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    # Refreshed by every re-post from the dashboard (each signed-in open), so a
    # device that stopped opening the app is visible as such on the card.
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    # The last push this device's service ACCEPTED, and the last refusal it gave
    # (cleared on the next success). A 404/410 deletes the row instead.
    last_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (UniqueConstraint("athlete_id", "endpoint", name="uq_push_subscriptions_endpoint"),)


class NotificationPreference(Base):
    """The athlete's per-kind switches — one row per athlete, every kind on by default."""

    __tablename__ = "notification_preferences"

    athlete_id: Mapped[uuid.UUID] = athlete_id_column(primary_key=True)
    # One column per switchable NotificationKind (traen/notifications/kinds.py).
    question: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    plan_change: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )


class NotificationLog(AthleteScopedMixin, Base):
    """One dispatched notification: the audit row and the coalescing key."""

    __tablename__ = "notification_log"

    id: Mapped[str] = mapped_column(Text, primary_key=True)  # pn_<hex>, server-assigned
    kind: Mapped[str] = mapped_column(Text, nullable=False)  # NotificationKind value
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    navigate: Mapped[str] = mapped_column(Text, nullable=False)  # the absolute URL a tap opens
    tag: Mapped[str | None] = mapped_column(Text)  # the device-side collapse key
    # What produced it: a question id, an ISO week —
    # opaque here, for tracing back from a phone screen to a row.
    source_id: Mapped[str | None] = mapped_column(Text)
    devices: Mapped[int] = mapped_column(Integer, nullable=False)  # subscriptions targeted
    delivered: Mapped[int] = mapped_column(Integer, nullable=False)  # accepted by their push service
    failed: Mapped[int] = mapped_column(Integer, nullable=False)  # refused or unreachable (gone rows count here too)
    error: Mapped[str | None] = mapped_column(Text)  # the first failure's message, when any
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)

    __table_args__ = (
        # The coalescing read: "the latest <kind> this athlete was sent".
        Index("ix_notification_log_kind_created", "athlete_id", "kind", "created_at"),
    )
