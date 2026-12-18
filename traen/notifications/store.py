"""Session-taking reads and writes over the three notification tables.

Every function takes an open ``Session`` scoped to the athlete (RLS does the
tenancy — nothing here filters on ``athlete_id``). No HTTP, no settings: the
dispatcher composes these with the transport.
"""

from __future__ import annotations

import datetime as dt
import secrets

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from traen.db.notification_models import NotificationLog, NotificationPreference, PushSubscription
from traen.notifications.kinds import SWITCHABLE_KINDS, NotificationKind, switch_for
from traen.refusal import Refused


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


# ── devices ──────────────────────────────────────────────────────────────────


def upsert_subscription(
    s: Session, *, endpoint: str, p256dh: str, auth: str, user_agent: str | None = None
) -> PushSubscription:
    """Register a device, or refresh it: ONE atomic ``INSERT … ON CONFLICT``.

    The dashboard re-posts the browser's subscription on every signed-in open, so
    this is called far more often than a device is actually added. The conflict
    target is the unique ``(athlete_id, endpoint)``; a re-post refreshes the keys
    (a browser may rotate them), the user agent when one is given, and
    ``last_seen_at``. Two simultaneous posts cannot create two rows.
    """
    stmt = (
        pg_insert(PushSubscription)
        .values(
            id="ps_" + secrets.token_hex(6),
            endpoint=endpoint,
            p256dh=p256dh,
            auth=auth,
            user_agent=user_agent,
        )
        .on_conflict_do_update(
            constraint="uq_push_subscriptions_endpoint",
            set_={
                "p256dh": p256dh,
                "auth": auth,
                "user_agent": func.coalesce(user_agent, PushSubscription.user_agent),
                "last_seen_at": func.now(),
                # A device that comes back is a live device: the last refusal no
                # longer describes it.
                "last_error": None,
            },
        )
        .returning(PushSubscription.id)
    )
    sub_id = s.execute(stmt).scalar_one()
    s.flush()
    return s.execute(select(PushSubscription).where(PushSubscription.id == sub_id)).scalar_one()


def list_subscriptions(s: Session) -> list[PushSubscription]:
    return list(s.execute(select(PushSubscription).order_by(PushSubscription.created_at)).scalars())


def remove_subscription(s: Session, subscription_id: str) -> bool:
    """Forget a device. True when a row went; False when none matched."""
    result = s.execute(delete(PushSubscription).where(PushSubscription.id == subscription_id))
    return bool(result.rowcount)


def mark_sent(s: Session, subscription_id: str, at: dt.datetime | None = None) -> None:
    s.execute(
        update(PushSubscription)
        .where(PushSubscription.id == subscription_id)
        .values(last_sent_at=at or _now(), last_error=None)
    )


def mark_failed(s: Session, subscription_id: str, error: str) -> None:
    s.execute(
        update(PushSubscription).where(PushSubscription.id == subscription_id).values(last_error=error[:500])
    )


def subscription_view(row: PushSubscription) -> dict:
    return {
        "id": row.id,
        "created_at": row.created_at,
        "last_seen_at": row.last_seen_at,
        "last_sent_at": row.last_sent_at,
        "last_error": row.last_error,
        "user_agent": row.user_agent,
    }


# ── the switches ─────────────────────────────────────────────────────────────


def get_preferences(s: Session, *, create: bool = False) -> NotificationPreference | None:
    """The athlete's switch row. ``create=True`` makes one (every kind on) when
    none exists yet — atomically, so two first writes cannot both insert."""
    row = s.execute(select(NotificationPreference)).scalar_one_or_none()
    if row is not None or not create:
        return row
    s.execute(pg_insert(NotificationPreference).values().on_conflict_do_nothing())
    s.flush()
    return s.execute(select(NotificationPreference)).scalar_one()


def set_preferences(s: Session, changes: dict[str, bool]) -> NotificationPreference:
    """Flip the named switches. Keys must be switchable kind values."""
    allowed = {k.value for k in SWITCHABLE_KINDS}
    unknown = sorted(set(changes) - allowed)
    if unknown:
        raise Refused(f"unknown notification kinds: {unknown}; expected any of {sorted(allowed)}")
    row = get_preferences(s, create=True)
    assert row is not None
    for kind, enabled in changes.items():
        setattr(row, kind, bool(enabled))
    row.updated_at = _now()
    s.flush()
    return row


def enabled(row: NotificationPreference | None, kind: NotificationKind) -> bool:
    """Whether ``kind`` may be sent, by the switch that governs it (``kinds.switch_for``). No row
    yet = the defaults = every kind on; a kind no switch governs (``TEST``) is always on."""
    switch = switch_for(kind)
    if switch is None or row is None:
        return True
    return bool(getattr(row, switch.value))


# ── the log ──────────────────────────────────────────────────────────────────


def record_log(
    s: Session,
    *,
    kind: NotificationKind,
    title: str,
    body: str | None,
    navigate: str,
    tag: str | None,
    source_id: str | None,
    devices: int,
    delivered: int,
    failed: int,
    error: str | None,
) -> str:
    log_id = "pn_" + secrets.token_hex(6)
    s.add(
        NotificationLog(
            id=log_id, kind=kind.value, title=title, body=body, navigate=navigate, tag=tag,
            source_id=source_id, devices=devices, delivered=delivered, failed=failed,
            error=(error or None) and error[:500],
        )
    )
    s.flush()
    return log_id


def last_log_at(s: Session, kind: NotificationKind, *, delivered: bool) -> dt.datetime | None:
    """When a ``kind`` was last logged as reaching one of this athlete's devices (``delivered``),
    or as reaching none (``delivered=False``: every device refused it) — the coalescing keys
    (``dispatch._notify``). Naive UTC (the ``UTCDateTime`` read convention)."""
    reached = NotificationLog.delivered > 0 if delivered else NotificationLog.delivered == 0
    return s.execute(select(func.max(NotificationLog.created_at)).where(
        NotificationLog.kind == kind.value, reached)).scalar()


def delivered_for(s: Session, kind: NotificationKind, source_id: str) -> bool:
    """Whether a ``kind`` push for ``source_id`` already reached one of this athlete's devices: the
    evening reminder's once-a-day key, its ``source_id`` being the athlete's day."""
    return s.execute(select(NotificationLog.id).where(
        NotificationLog.kind == kind.value, NotificationLog.source_id == source_id, NotificationLog.delivered > 0,
    ).limit(1)).first() is not None


def recent_logs(s: Session, limit: int = 5) -> list[dict]:
    rows = s.execute(
        select(NotificationLog).order_by(NotificationLog.created_at.desc(), NotificationLog.id.desc()).limit(limit)
    ).scalars()
    return [
        {
            "id": r.id, "kind": r.kind, "title": r.title, "created_at": r.created_at,
            "devices": r.devices, "delivered": r.delivered, "failed": r.failed, "error": r.error,
        }
        for r in rows
    ]
