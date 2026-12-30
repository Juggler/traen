"""The dispatcher — what a producer calls when the athlete should hear about something.

READ → SEND → RECORD, in two short transactions with the network call between
them (issue #207): a push service is a 10-second network call and a transaction is not
the place for one. Concretely:

1. **Read** (transaction 1): is push configured at all, is this kind switched on
   for the athlete, did this kind reach a device inside its coalescing window (or reach none
   just before, ``UNDELIVERED_HOLD``), and which devices are registered. Any "no" returns a
   ``NotifyOutcome`` naming why.
2. **Send** (no transaction): one encrypted POST per device. A 404/410 marks the
   device gone; any other refusal, or any other failure for that device (a stored key
   that does not validate or encrypt), is recorded on the device and the message is
   counted failed for it, and the next device is still sent to.
3. **Record** (transaction 2): device stamps (``last_sent_at`` / ``last_error`` /
   deletion) and one ``notification_log`` row.

``notify`` NEVER raises. A push is a pointer to the dashboard, and the dashboard
is the guaranteed surface: a failed push costs the nudge and nothing else, so a
transport error, a bad key, a database hiccup in the record step — every one is a
logged warning and an outcome the caller may inspect, never an exception that
turns a landed plan write into a failed tool call.

Must be called inside the athlete scope (``use_athlete`` / ``athlete_context``):
the switches and the devices are RLS-scoped rows.

The per-kind helpers at the bottom carry the copy — title, body, where a tap
lands — so a producer states only the fact ("question q_… was minted").

``notify_later`` runs one of those helpers on the push worker instead of the
caller's thread, for a caller that must not wait on a push service at all: the
published tools (``create_check_in``, ``update_check_in``, ``put_sessions``, ``put_plan_items``,
``plan_revert``), whose
write has landed by then and whose answer the athlete's Claude is waiting for.
"""

from __future__ import annotations

import contextvars
import datetime as dt
import re
import threading
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any

import structlog
from pydantic import BaseModel

from traen.config import TraenSettings, get_settings
from traen.db.context import use_athlete
from traen.db.errors import failure_text
from traen.db.session import open_session
from traen.integrations import webpush
from traen.integrations.webpush import (
    DeclarativeNotification,
    DeclarativePush,
    PushSubscriptionGone,
    PushSubscriptionInfo,
    Urgency,
)
from traen.notifications import store
from traen.notifications.kinds import NotificationKind
from traen.plan.dates import monday_of

logger = structlog.get_logger(__name__)

#: A burst of plan writes — the athlete's Claude writing a week as several
#: put_sessions calls, an item write beside them, or a revert straight after — is ONE change to the athlete;
#: this window makes it one buzz.
#: Judged from the log table, so it holds across processes.
PLAN_CHANGE_COALESCE_WINDOW = dt.timedelta(minutes=10)

#: How long a push that reached no device (every push service refused it or timed out) holds back
#: the next of its kind, for a kind sent with a coalescing window: a push service that is down is
#: not asked again on every write (each ask can take 10 s a device on the one push worker), and a
#: change the athlete never saw is not held for the whole window.
UNDELIVERED_HOLD = dt.timedelta(minutes=2)

#: Where a tap lands, per kind. Check-ins live on Today; a changed session is best read on the calendar, on the
#: week it changed (:func:`navigate_week`), a changed plan item among Memory's changes; the test send returns
#: the athlete to the card they pressed it on.
NAVIGATE_TODAY = "/#/today"
NAVIGATE_CALENDAR = "/#/calendar"
NAVIGATE_MEMORY_CHANGES = "/#/profile/memory/changes"
NAVIGATE_SETTINGS = "/#/profile/settings"
NAVIGATE_COACH = "/#/coach"

#: The device icon (the SW path shows it; iOS uses the Home Screen icon regardless).
_ICON_PATH = "/icon-192.png"
_BODY_LIMIT = 180

# Indirection so tests can capture sends without a transport; production leaves it.
_send = webpush.send_push


class NotifyOutcome(BaseModel):
    """What one ``notify`` call did — for the caller's log line and the test send's card."""

    kind: NotificationKind
    devices: int = 0  # subscriptions targeted
    delivered: int = 0  # accepted by their push service
    failed: int = 0  # refused / unreachable (gone devices are counted here AND removed)
    removed: int = 0  # 404/410: the device is gone and its row deleted
    # None when a send was attempted; otherwise why nothing was sent:
    # unconfigured | disabled | coalesced | held (a push that reached no device, just before:
    # UNDELIVERED_HOLD) | no_devices | error: <what>
    skipped: str | None = None
    log_id: str | None = None

    @property
    def sent(self) -> bool:
        return self.delivered > 0


def _absolute(settings: TraenSettings, path_or_url: str) -> str:
    if path_or_url.startswith(("http://", "https://")):
        return path_or_url
    return settings.app_base_url.rstrip("/") + path_or_url


def navigate_week(day: dt.date) -> str:
    """The calendar on the week holding ``day`` (the dashboard's ``#/calendar/<monday>``)."""
    return f"{NAVIGATE_CALENDAR}/{monday_of(day).isoformat()}"


def clip(text: str | None, limit: int = _BODY_LIMIT) -> str | None:
    """One line, at most ``limit`` characters — a lock-screen has no room for a
    paragraph, and the full text is one tap away on the dashboard."""
    if text is None:
        return None
    flat = re.sub(r"\s+", " ", text).strip()
    if not flat:
        return None
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def notify(
    kind: NotificationKind,
    *,
    title: str,
    body: str | None = None,
    navigate: str = NAVIGATE_TODAY,
    tag: str | None = None,
    source_id: str | None = None,
    urgency: Urgency = "normal",
    coalesce_within: dt.timedelta | None = None,
    settings: TraenSettings | None = None,
) -> NotifyOutcome:
    """Send ``kind`` to every device this athlete enabled, honouring their switches.

    Best-effort by contract: never raises. See the module docstring for the
    order of operations and why.
    """
    try:
        return _notify(
            kind, title=title, body=body, navigate=navigate, tag=tag, source_id=source_id,
            urgency=urgency, coalesce_within=coalesce_within, settings=settings or get_settings(),
        )
    except Exception as exc:  # noqa: BLE001 — the push is the bonus surface; the caller's write already landed
        logger.warning("push notification skipped", kind=kind.value, error=failure_text(exc))
        return NotifyOutcome(kind=kind, skipped=f"error: {failure_text(exc)}")


def _notify(
    kind: NotificationKind,
    *,
    title: str,
    body: str | None,
    navigate: str,
    tag: str | None,
    source_id: str | None,
    urgency: Urgency,
    coalesce_within: dt.timedelta | None,
    settings: TraenSettings,
) -> NotifyOutcome:
    if not webpush.is_configured(settings):
        return NotifyOutcome(kind=kind, skipped="unconfigured")

    # 1. READ — one short transaction; nothing slow has happened yet.
    now = dt.datetime.now(dt.timezone.utc)
    with open_session() as s:
        if not store.enabled(store.get_preferences(s), kind):
            return NotifyOutcome(kind=kind, skipped="disabled")
        if coalesce_within is not None:
            naive_now = now.replace(tzinfo=None)
            last = store.last_log_at(s, kind, delivered=True)
            if last is not None and naive_now - last < coalesce_within:
                return NotifyOutcome(kind=kind, skipped="coalesced")
            last = store.last_log_at(s, kind, delivered=False)
            if last is not None and naive_now - last < min(coalesce_within, UNDELIVERED_HOLD):
                return NotifyOutcome(kind=kind, skipped="held")
        targets = [(row.id, row.endpoint, row.p256dh, row.auth) for row in store.list_subscriptions(s)]
    if not targets:
        return NotifyOutcome(kind=kind, skipped="no_devices")

    absolute_navigate = _absolute(settings, navigate)
    data = {"kind": kind.value}
    if source_id is not None:
        data["source_id"] = source_id
    push = DeclarativePush(
        notification=DeclarativeNotification(
            title=title, body=clip(body), navigate=absolute_navigate, tag=tag,
            icon=_absolute(settings, _ICON_PATH), data=data,
        )
    )

    # 2. SEND — no transaction open.
    results: list[tuple[str, str, str | None]] = []  # (subscription id, ok|gone|failed, error)
    for sub_id, endpoint, p256dh, auth in targets:
        try:
            info = PushSubscriptionInfo(endpoint=endpoint, p256dh=p256dh, auth=auth)
            _send(info, push, settings=settings, urgency=urgency)
            results.append((sub_id, "ok", None))
        except PushSubscriptionGone as exc:
            results.append((sub_id, "gone", str(exc)))
        except Exception as exc:  # noqa: BLE001 — one bad device never stops the others or the record
            # A refusal, an unreachable service, a stored key that does not validate or encrypt. The text
            # is stored on the device and the log row, which the profile card reads: ``failure_text``.
            results.append((sub_id, "failed", failure_text(exc)))

    delivered = sum(1 for _, state, _ in results if state == "ok")
    removed = sum(1 for _, state, _ in results if state == "gone")
    failed = len(results) - delivered
    first_error = next((err for _, state, err in results if state != "ok"), None)

    # 3. RECORD — the device stamps and the log row.
    with open_session() as s:
        for sub_id, state, err in results:
            if state == "ok":
                store.mark_sent(s, sub_id, now)
            elif state == "gone":
                store.remove_subscription(s, sub_id)
            else:
                store.mark_failed(s, sub_id, err or "failed")
        log_id = store.record_log(
            s, kind=kind, title=title, body=clip(body), navigate=absolute_navigate, tag=tag,
            source_id=source_id, devices=len(targets), delivered=delivered, failed=failed, error=first_error,
        )
    if failed:
        logger.warning(
            "push notification partly failed", kind=kind.value, devices=len(targets),
            delivered=delivered, failed=failed, removed=removed, error=first_error,
        )
    return NotifyOutcome(
        kind=kind, devices=len(targets), delivered=delivered, failed=failed, removed=removed, log_id=log_id
    )


# ── off the caller's thread ──────────────────────────────────────────────────

#: The push worker: ONE thread, so pushes go out in the order they were asked
#: for and a plan change's coalescing check always sees the one before it. Made on
#: first use, so a process that never pushes never starts it. Accepted on purpose,
#: for a closed circle's handful of pushes: a device whose push service times out
#: holds the queue for its 10 s, and at exit the interpreter lets the worker finish
#: what is queued (the server is one process; a hard kill loses those pushes, and
#: the dashboard still shows what they pointed at).
_worker: ThreadPoolExecutor | None = None
_worker_lock = threading.Lock()


def _push_worker() -> ThreadPoolExecutor:
    global _worker
    with _worker_lock:
        if _worker is None:
            _worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="traen-push")
        return _worker


def _deliver(athlete_id: uuid.UUID, producer: Callable[..., NotifyOutcome], args: tuple, kwargs: dict) -> None:
    try:
        with use_athlete(athlete_id):
            producer(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001 — notify never raises; this is the scope itself failing
        logger.warning("push notification skipped", producer=getattr(producer, "__name__", "?"),
                       error=failure_text(exc))


#: Set while every push would only wake the athlete: the weekly review and the answer to its check, which run in
#: the night and whose writes the athlete reads there in the morning (``traen.chat.review``).
_held: contextvars.ContextVar[bool] = contextvars.ContextVar("pushes_held", default=False)


@contextmanager
def pushes_held() -> Iterator[None]:
    """Inside it, :func:`notify_later` hands nothing over (in this context and the threads it starts)."""
    token = _held.set(True)
    try:
        yield
    finally:
        _held.reset(token)


def notify_later(athlete_id: uuid.UUID, producer: Callable[..., NotifyOutcome], /, *args: Any, **kwargs: Any) -> None:
    """Run ``producer(*args, **kwargs)`` — one of the one-liners below — on the push
    worker, as ``athlete_id``, and return at once.

    For a caller whose answer must not wait on a push service: a published tool, after
    its write committed (a push points at rows that must already be there). Each POST
    has a 10 s timeout per device, and the athlete's Claude is waiting on the tool's
    answer, not on the phone. Never raises, like :func:`notify`.

    The worker runs each push in a fresh context with only the athlete's scope entered:
    nothing of the calling request travels with it (its telemetry counter, its memo —
    the case ``traen/detach.py`` describes), and the athlete is the one it was handed,
    never an ambient one. A server with push unconfigured hands nothing over, and so does a caller inside
    :func:`pushes_held`.
    """
    if _held.get():
        logger.info("push held", producer=getattr(producer, "__name__", "?"))
        return
    try:
        if not webpush.is_configured(get_settings()):
            return
        _push_worker().submit(contextvars.Context().run, _deliver, athlete_id, producer, args, kwargs)
    except Exception as exc:  # noqa: BLE001 — the caller's write already landed
        logger.warning("push notification not queued", producer=getattr(producer, "__name__", "?"),
                       error=failure_text(exc))


def wait_for_pushes(timeout: float = 30.0) -> None:
    """Return once every push handed to :func:`notify_later` so far has run; raise
    ``TimeoutError`` after ``timeout`` seconds. The worker is one thread taking its
    queue in order, so a no-op queued behind them finishes last. For tests: nothing
    in the app waits on a push."""
    with _worker_lock:
        worker = _worker
    if worker is not None:
        worker.submit(lambda: None).result(timeout=timeout)


# ── the producers' one-liners ────────────────────────────────────────────────


def notify_check_in(question_id: str, prompt: str) -> NotifyOutcome:
    """A check-in was scheduled on the athlete's dashboard and is asked today
    (``create_check_in``; one that starts later is not on Today yet, and is not pushed)."""
    return notify(
        NotificationKind.QUESTION,
        title="New check-in",
        body=prompt,
        navigate=NAVIGATE_TODAY,
        tag=f"traen-question-{question_id}",
        source_id=question_id,
    )


def notify_check_in_changed(question_id: str, prompt: str) -> NotifyOutcome:
    """A check-in's window moved and it is asked today (``update_check_in``; one moved to
    start later, or ended, is not on Today, and is not pushed). Its tag is the new
    check-in's, so the device folds the two into one notification."""
    return notify(
        NotificationKind.QUESTION,
        title="Check-in changed",
        body=prompt,
        navigate=NAVIGATE_TODAY,
        tag=f"traen-question-{question_id}",
        source_id=question_id,
    )


def notify_plan_change(
    what: str, reason: str | None, *, source_id: str | None = None, navigate: str = NAVIGATE_CALENDAR,
) -> NotifyOutcome:
    """A plan write CHANGED something (the caller checks ``changed`` first).

    Coalesced: a burst of writes inside minutes (:data:`PLAN_CHANGE_COALESCE_WINDOW`)
    is one buzz, not five. The device-side ``tag`` folds whatever does arrive into one
    notification too. ``navigate`` is where the tap lands: the bare calendar, or the
    week that changed (:func:`navigate_week`).
    """
    return notify(
        NotificationKind.PLAN_CHANGE,
        title="Training updated",
        body=reason or f"{what} changed.",
        navigate=navigate,
        tag="traen-plan-change",
        source_id=source_id,
        coalesce_within=PLAN_CHANGE_COALESCE_WINDOW,
    )


#: The body of every plan-item push, and of its stored log row.
PLAN_ITEMS_BODY = "Plan updated"


def notify_plan_items_change(write_id: str) -> NotifyOutcome:
    """A plan-item write (a put, a revert, an undo) CHANGED something (the caller checks first).

    It takes no text, by construction: an item holds what the athlete and a clinician said about
    health, the store is fenced from the read-only role, and ``notification_log.body`` is not, so
    the body is fixed and stored as such (P4 A.6). ``write_id`` is the id traen minted. It shares
    the session push's switch, tag and coalescing window: a burst of both is one buzz."""
    return notify(
        NotificationKind.PLAN_CHANGE,
        title="Training updated",
        body=PLAN_ITEMS_BODY,
        navigate=NAVIGATE_MEMORY_CHANGES,
        tag="traen-plan-change",
        source_id=write_id,
        coalesce_within=PLAN_CHANGE_COALESCE_WINDOW,
    )


def notify_check_in_reminder(prompts: list[str], day: dt.date) -> NotifyOutcome:
    """Check-ins Today asks on ``day`` are still unanswered in the evening (``traen.notifications.evening``,
    which sends it once a day): ONE push however many, titled by how many, its text their questions,
    its ``source_id`` the day; a tap opens Today. Under the check-ins switch."""
    count = len(prompts)
    return notify(
        NotificationKind.CHECK_IN_REMINDER,
        title="Check-in still unanswered" if count == 1 else f"{count} check-ins still unanswered",
        body=" · ".join(prompts),
        navigate=NAVIGATE_TODAY,
        tag="traen-check-in-reminder",
        source_id=day.isoformat(),
    )


def notify_coach_reply(turn_id: str) -> NotifyOutcome:
    """The in-app coach answered a message while the athlete was not on the Coach screen
    (``traen.chat.turns``). The body names no words of the reply: a lock screen is not the chat."""
    return notify(
        NotificationKind.COACH_REPLY,
        title="Your coach replied",
        body="Open the chat to read it.",
        navigate=NAVIGATE_COACH,
        tag="traen-coach-reply",
        source_id=turn_id,
    )


def notify_coach_look(turn_id: str, *, changed: bool, asks: bool) -> NotifyOutcome:
    """The in-app coach looked at something between two weekly reviews (``traen.chat.looks``) and changed the plan or
    asks the athlete something, or, with neither, had told them that it would look: one push for the whole look,
    whatever it wrote, on the plan changes' switch, on the check-ins' where it only asks, and on none, as a reply is,
    where it does neither. Its words are fixed: a lock screen is not the chat."""
    kind = NotificationKind.QUESTION if asks else NotificationKind.COACH_REPLY
    return notify(
        NotificationKind.PLAN_CHANGE if changed else kind,
        title="Training updated" if changed else "Your coach has a question" if asks else "Your coach got back to you",
        body="Your coach changed the days ahead and has a question. Open the chat to read why." if changed and asks
        else "Your coach changed the days ahead. Open the chat to read why." if changed
        else "Open the chat to answer it." if asks
        else "It looked at what it said it would. Open the chat to read it.",
        navigate=NAVIGATE_COACH,
        tag="traen-coach-look",
        source_id=turn_id,
    )


def notify_test() -> NotifyOutcome:
    """The athlete pressed "send a test" on the profile card."""
    return notify(
        NotificationKind.TEST,
        title="Notifications are on",
        body="This phone will be told about your check-ins and changes to your training plan.",
        navigate=NAVIGATE_SETTINGS,
        tag="traen-test",
    )
