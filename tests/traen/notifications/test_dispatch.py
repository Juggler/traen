"""The dispatcher: honours the switches, prunes gone devices, coalesces, never raises."""

from __future__ import annotations

import datetime as dt

from py_vapid.utils import b64urlencode
from sqlalchemy import select, update
from structlog.testing import capture_logs

from tests.traen.notifications.helpers import capture_sends, configure_push, device_keys
from traen.db.context import use_athlete
from traen.db.notification_models import NotificationLog, PushSubscription
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.notifications import store
from traen.notifications.dispatch import (
    PLAN_CHANGE_COALESCE_WINDOW,
    clip,
    navigate_week,
    notify,
    notify_check_in,
    notify_later,
    notify_plan_change,
    notify_test,
    wait_for_pushes,
)
from traen.notifications.kinds import NotificationKind

EMAIL = "a@example.com"
PHONE = "https://web.push.apple.com/phone"
LAPTOP = "https://fcm.googleapis.com/fcm/send/laptop"


def _seed(*endpoints: str):
    aid = provision_user(EMAIL)
    with use_athlete(aid), open_session() as s:
        for e in endpoints:
            store.upsert_subscription(s, endpoint=e, **device_keys())
    return aid


def _ping(**over):
    return notify(NotificationKind.QUESTION, **{"title": "Your coach has a question", "body": "How is the knee?",
                                                 "tag": "traen-question-q_1", "source_id": "q_1", **over})


def _logs(aid):
    with use_athlete(aid), open_session() as s:
        return s.execute(select(NotificationLog).order_by(NotificationLog.created_at)).scalars().all()


def test_unconfigured_is_a_named_skip_with_no_log_and_no_send(monkeypatch):
    cap = capture_sends(monkeypatch)
    aid = _seed(PHONE)
    with use_athlete(aid):
        out = _ping()
    assert out.skipped == "unconfigured" and out.sent is False
    assert cap.sent == [] and _logs(aid) == []


def test_no_devices_is_a_named_skip(monkeypatch):
    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    aid = provision_user(EMAIL)
    with use_athlete(aid):
        assert _ping().skipped == "no_devices"
    assert cap.sent == [] and _logs(aid) == []


def test_a_switched_off_kind_is_not_sent(monkeypatch):
    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    aid = _seed(PHONE)
    with use_athlete(aid), open_session() as s:
        store.set_preferences(s, {"question": False})
    with use_athlete(aid):
        assert _ping().skipped == "disabled"
        # The test send has no switch and still goes.
        assert notify_test().delivered == 1
    assert [p["notification"]["title"] for p in cap.payloads] == ["Notifications are on"]


def test_sends_a_declarative_payload_to_every_device_and_records_it(monkeypatch):
    configure_push(monkeypatch)
    monkeypatch.setenv("APP_BASE_URL", "https://app.traen.org")
    cap = capture_sends(monkeypatch)
    aid = _seed(PHONE, LAPTOP)

    with use_athlete(aid):
        out = _ping(body="  How is the   knee\ntoday? ")

    assert (out.devices, out.delivered, out.failed, out.removed) == (2, 2, 0, 0)
    assert out.sent is True and out.log_id.startswith("pn_")
    assert sorted(sub.endpoint for sub, *_ in cap.sent) == sorted([PHONE, LAPTOP])
    payload = cap.payloads[0]
    assert payload["web_push"] == 8030
    n = payload["notification"]
    assert n["title"] == "Your coach has a question"
    assert n["body"] == "How is the knee today?"  # whitespace collapsed to one lock-screen line
    assert n["navigate"] == "https://app.traen.org/#/today"  # absolute: WebKit refuses a path
    assert n["icon"] == "https://app.traen.org/icon-192.png"
    assert n["tag"] == "traen-question-q_1"
    assert n["data"] == {"kind": "question", "source_id": "q_1"}
    # The tag doubles as the push-service Topic, so an undelivered duplicate is replaced.
    assert {topic for *_, topic in cap.sent} == {"traen-question-q_1"}

    [log] = _logs(aid)
    assert (log.kind, log.devices, log.delivered, log.failed, log.error) == ("question", 2, 2, 0, None)
    assert log.navigate == "https://app.traen.org/#/today" and log.source_id == "q_1"
    with use_athlete(aid), open_session() as s:
        assert all(r.last_sent_at is not None and r.last_error is None for r in store.list_subscriptions(s))


def test_a_gone_device_is_deleted_and_a_refusal_is_recorded_on_the_device(monkeypatch):
    from traen.integrations.webpush import PushDeliveryError

    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    aid = _seed(PHONE, LAPTOP)
    cap.gone(PHONE)
    cap.failures[LAPTOP] = PushDeliveryError("push service answered 429: slow down")

    with use_athlete(aid):
        out = _ping()

    assert (out.devices, out.delivered, out.failed, out.removed) == (2, 0, 2, 1)
    with use_athlete(aid), open_session() as s:
        [laptop] = store.list_subscriptions(s)  # the phone's 410 deleted its row
        assert laptop.endpoint == LAPTOP
        assert "429" in laptop.last_error and laptop.last_sent_at is None
    [log] = _logs(aid)
    assert log.failed == 2 and log.error  # the first failure's message is kept


def test_one_bad_device_never_stops_the_others_or_the_record(monkeypatch):
    """A device whose stored key no longer validates, and one whose push raises what the transport
    does not wrap (``http_ece``'s ``ValueError`` on a bad key), each count failed on their own row;
    the device after them is still sent to, and the log row is still written."""
    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    off_curve = "https://web.push.apple.com/off-curve"
    aid = provision_user(EMAIL)
    with use_athlete(aid), open_session() as s:
        keys = {**device_keys(), "p256dh": b64urlencode(b"\x04" + b"\x01" * 64)}  # stored before the curve check
        store.upsert_subscription(s, endpoint=off_curve, **keys)
        store.upsert_subscription(s, endpoint=LAPTOP, **device_keys())
        store.upsert_subscription(s, endpoint=PHONE, **device_keys())
    cap.failures[LAPTOP] = ValueError("Invalid EC key.")

    with use_athlete(aid):
        out = _ping()

    assert (out.devices, out.delivered, out.failed, out.skipped) == (3, 1, 2, None)
    assert [sub.endpoint for sub, *_ in cap.sent][-1] == PHONE
    with use_athlete(aid), open_session() as s:
        by_endpoint = {row.endpoint: row for row in store.list_subscriptions(s)}
    assert by_endpoint[off_curve].last_error.startswith("ValidationError: ")
    assert by_endpoint[LAPTOP].last_error == "ValueError: Invalid EC key."
    assert by_endpoint[PHONE].last_sent_at is not None and by_endpoint[PHONE].last_error is None
    [log] = _logs(aid)
    assert (log.devices, log.delivered, log.failed) == (3, 1, 2)


def test_plan_changes_are_coalesced_across_calls(monkeypatch):
    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    aid = _seed(PHONE)

    with use_athlete(aid):
        first = notify_plan_change("Week 2026-W38", "Swapped Thursday's run for an easy spin", source_id="2026-W38")
        second = notify_plan_change("A session in week 2026-W38", "Shortened the long ride", source_id="s_1")
    assert first.delivered == 1 and second.skipped == "coalesced"
    assert len(cap.sent) == 1
    assert cap.payloads[0]["notification"]["body"] == "Swapped Thursday's run for an easy spin"
    assert cap.payloads[0]["notification"]["navigate"].endswith("/#/calendar")

    # Once the window has passed, the next change is news again.
    with use_athlete(aid), open_session() as s:
        s.execute(update(NotificationLog).values(
            created_at=dt.datetime.now(dt.timezone.utc) - PLAN_CHANGE_COALESCE_WINDOW - dt.timedelta(seconds=1)
        ))
    with use_athlete(aid):
        third = notify_plan_change("Week 2026-W39", None, source_id="2026-W39")
    assert third.delivered == 1
    assert cap.payloads[1]["notification"]["body"] == "Week 2026-W39 changed."


def test_a_plan_change_that_reached_no_device_holds_back_the_next_briefly_not_for_the_window(monkeypatch):
    """The window coalesces buzzes the athlete got: a push every device refused (delivered 0) was
    never seen, so it holds the next change back only ``UNDELIVERED_HOLD`` (a push service that
    answers 503 is not asked again on every write), never the 10-minute window."""
    from traen.integrations.webpush import PushDeliveryError
    from traen.notifications.dispatch import UNDELIVERED_HOLD

    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    aid = _seed(PHONE)
    cap.failures[PHONE] = PushDeliveryError("push service answered 503: try later")

    with use_athlete(aid):
        first = notify_plan_change("Week 2026-W38", "Swapped Thursday's run", source_id="2026-W38")
        held = notify_plan_change("A session in week 2026-W38", "Shortened the long ride", source_id="s_1")
    assert (first.delivered, first.failed) == (0, 1)
    assert held.skipped == "held" and len(cap.sent) == 1  # the dead service is not asked again at once

    cap.failures.clear()
    with use_athlete(aid), open_session() as s:
        s.execute(update(NotificationLog).values(
            created_at=dt.datetime.now(dt.timezone.utc) - UNDELIVERED_HOLD - dt.timedelta(seconds=1)
        ))
    assert UNDELIVERED_HOLD < PLAN_CHANGE_COALESCE_WINDOW
    with use_athlete(aid):
        second = notify_plan_change("A session in week 2026-W38", "Shortened the long ride", source_id="s_1")
        third = notify_plan_change("A session in week 2026-W38", "Moved the swim", source_id="s_2")
    assert second.delivered == 1 and second.skipped is None
    assert third.skipped == "coalesced"  # a delivered push still opens the window
    assert len(cap.sent) == 2


def test_a_check_in_is_never_held_by_a_push_that_reached_no_device(monkeypatch):
    """The hold is the coalescing window's: a kind sent without one (each check-in is its own news)
    is asked for every time."""
    from traen.integrations.webpush import PushDeliveryError

    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    aid = _seed(PHONE)
    cap.failures[PHONE] = PushDeliveryError("push service answered 503: try later")
    with use_athlete(aid):
        assert _ping().failed == 1
        assert _ping(source_id="q_2", tag="traen-question-q_2").failed == 1
    assert len(cap.sent) == 2


def test_an_unexpected_failure_never_raises(monkeypatch):
    configure_push(monkeypatch)
    aid = _seed(PHONE)

    def boom(*a, **k):
        raise RuntimeError("the socket exploded")

    monkeypatch.setattr("traen.notifications.dispatch._send", boom)
    with use_athlete(aid):
        out = _ping()
    assert (out.skipped, out.delivered, out.failed) == (None, 0, 1)
    # It is recorded, on the log and the device, and the device stands: the next
    # notification will try it again.
    [log] = _logs(aid)
    assert (log.delivered, log.failed, log.error) == (0, 1, "RuntimeError: the socket exploded")
    with use_athlete(aid), open_session() as s:
        device = s.execute(select(PushSubscription)).scalars().one()
    assert device.endpoint == PHONE and device.last_error == "RuntimeError: the socket exploded"


def test_clip_makes_one_short_line():
    assert clip(None) is None and clip("   ") is None
    assert clip("a  b\n\nc") == "a b c"
    long = "x" * 500
    assert len(clip(long)) == 180 and clip(long).endswith("…")


# ── notify_later: the published tools' way in ────────────────────────────────


def test_a_later_push_goes_to_the_athlete_it_was_handed_whatever_scope_queued_it(monkeypatch):
    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    aid = _seed(PHONE)
    other = provision_user("b@example.com")
    with use_athlete(other):  # an ambient athlete with no device: never the one the push serves
        notify_later(aid, notify_check_in, "q_1", "How is the knee?")
    wait_for_pushes()
    assert [sub.endpoint for sub, *_ in cap.sent] == [PHONE]
    assert cap.payloads[0]["notification"]["title"] == "New check-in"
    assert [log.kind for log in _logs(aid)] == ["question"] and _logs(other) == []


def test_an_unconfigured_server_hands_nothing_to_the_worker(monkeypatch):
    asked: list[str] = []

    def worker():  # notify_later swallows any error, so the call itself is the evidence
        asked.append("worker")
        raise RuntimeError("asked for the push worker")

    monkeypatch.setattr("traen.notifications.dispatch._push_worker", worker)
    aid = _seed(PHONE)
    with capture_logs() as logs:
        notify_later(aid, notify_check_in, "q_1", "How is the knee?")
    assert asked == [] and logs == []


def test_a_plan_change_lands_on_the_monday_of_its_week():
    assert navigate_week(dt.date(2026, 11, 5)) == "/#/calendar/2026-11-02"  # a Thursday's Monday
    assert navigate_week(dt.date(2026, 11, 2)) == "/#/calendar/2026-11-02"
    assert navigate_week(dt.date(2026, 11, 8)) == "/#/calendar/2026-11-02"  # Sunday ends the ISO week


def test_a_failed_push_stores_and_logs_no_database_or_connection_string_text(monkeypatch):
    """A device's ``last_error`` and the log row's ``error`` are what the profile card reads, and a
    failed push's outcome goes to a log line: a database error says its type and SQLSTATE (libpq quotes
    the connection string into a connection failure), and any other message quoting a connection
    string says its type alone (``traen.db.errors.failure_text``)."""
    from sqlalchemy.exc import OperationalError

    class _Driver(Exception):
        sqlstate = "08006"

    def database_down() -> OperationalError:
        return OperationalError("SELECT 1", {}, _Driver("connection to db.internal failed: password=hunter2"))

    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    aid = _seed(PHONE, LAPTOP)
    cap.failures[PHONE] = database_down()
    cap.failures[LAPTOP] = RuntimeError("proxy refused https://user:hunter2@proxy.internal:3128")
    with use_athlete(aid):
        out = _ping()
    assert (out.delivered, out.failed) == (0, 2)
    with use_athlete(aid), open_session() as s:
        stored = {row.endpoint: row.last_error for row in store.list_subscriptions(s)}
    assert stored == {
        PHONE: "database error (_Driver, SQLSTATE 08006)",
        LAPTOP: "RuntimeError (message withheld: it quotes a connection string)",
    }
    [log] = _logs(aid)
    assert "hunter2" not in log.error

    def broken_scope(*_a, **_k):
        raise database_down()

    monkeypatch.setattr("traen.notifications.dispatch._notify", broken_scope)
    with capture_logs() as logs, use_athlete(aid):
        skipped = _ping()
    assert skipped.skipped == "error: database error (_Driver, SQLSTATE 08006)"
    assert "hunter2" not in repr(logs)
