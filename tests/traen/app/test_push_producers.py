"""The published writes tell the athlete's phone: ``create_check_in`` a new check-in and
``update_check_in`` a moved one,
``put_sessions`` and ``plan_revert`` a plan change — only when the write changed
something, after the commit, off the call's thread, per the athlete's switches.

Every call here is the athlete's own Claude's (``mcp``), on the real clock: the
plan-change coalescing window compares the process clock with the database's, and a
travelled clock would coalesce everything and prove nothing. Sessions are dated well
ahead of today, where every writer may change them. The transport is stubbed at the
dispatcher's send seam (nothing leaves the machine); the switches, devices and log are
the real RLS-scoped rows. A push runs on the push worker, so every assertion waits for
it first (``wait_for_pushes``) and so does every fixture's teardown, before the stub
is undone.
"""

from __future__ import annotations

import datetime as dt
import threading

import pytest
import yaml
from sqlalchemy import select, update
from structlog.testing import capture_logs

from tests.traen.mcp_calls import mcp_call
from tests.traen.notifications.helpers import capture_sends, configure_push, device_keys
from tests.traen.plan_brief_token import current_brief
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.db.context import use_athlete
from traen.db.notification_models import NotificationLog, PushSubscription
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.integrations.webpush import PushDeliveryError
from traen.notifications import dispatch, store
from traen.notifications.dispatch import PLAN_CHANGE_COALESCE_WINDOW, wait_for_pushes

EMAIL = "pusher@example.com"
OTHER = "someone-else@example.com"
PHONE = "https://web.push.apple.com/phone"
LAPTOP = "https://fcm.googleapis.com/fcm/send/laptop"
OTHER_PHONE = "https://web.push.apple.com/other-phone"


@pytest.fixture(autouse=True)
def _the_athletes_own_claude():
    """A tool call names its surface: these are the athlete's own Claude's, on /mcp."""
    with use_tool_caller("mcp"):
        yield


def _with_devices(subject: str, *endpoints: str):
    aid = provision_user(subject, email=subject)
    with use_athlete(aid), open_session() as s:
        for endpoint in endpoints:
            store.upsert_subscription(s, endpoint=endpoint, **device_keys())
    return aid


@pytest.fixture
def phone(monkeypatch):
    """A configured server, an athlete with two enabled devices, and a capture of every
    send. Waits for the push worker before the capture is undone."""
    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    cap.aid = _with_devices(EMAIL, PHONE, LAPTOP)
    yield cap
    wait_for_pushes()


def _sent(cap) -> list[dict]:
    """Every notification sent so far, once per device, after the worker caught up."""
    wait_for_pushes()
    return [p["notification"] for p in cap.payloads]


def _logs(aid) -> list[NotificationLog]:
    wait_for_pushes()
    with use_athlete(aid), open_session() as s:
        return list(s.execute(select(NotificationLog).order_by(NotificationLog.created_at)).scalars())


def _age_the_log(aid) -> None:
    """Move every push this athlete was sent to before the coalescing window, so a later
    write's push could not have been coalesced away: if none arrives, none was sent."""
    wait_for_pushes()
    with use_athlete(aid), open_session() as s:
        s.execute(update(NotificationLog).values(
            created_at=dt.datetime.now(dt.UTC) - PLAN_CHANGE_COALESCE_WINDOW - dt.timedelta(minutes=1),
        ))


def _ahead(days: int) -> dt.date:
    return dt.date.today() + dt.timedelta(days=days)


def _session_yaml(day: dt.date, *, minutes: float = 32.0, sid: str | None = None) -> str:
    return yaml.safe_dump({
        **({"id": sid} if sid else {}),
        "day": day.isoformat(), "sport": "run", "title": "Easy Run", "purpose": "easy aerobic run",
        "prescription": {
            "description": "easy",
            "general_info": {"title": "Easy Run", "purpose": "easy aerobic run", "workout_type": "easy",
                             "estimated_duration_minutes": 40.0, "difficulty": 3},
            "session_structure": [{
                "type": "segment", "name": "Easy", "intent": "work", "activity": "run",
                "prescription": {"mode": "time", "time_minutes": minutes},
            }],
        },
    }, sort_keys=False)


def _create(day: dt.date, *, subject: str = EMAIL, reason: str = "Added an easy run after the rest day") -> dict:
    with use_subject(subject):
        out = tools.put_sessions(items=[{"session_yaml": _session_yaml(day), "base_revision": "new"}],
            brief=current_brief(), reason=reason)
    assert out["changed"] is True
    return out["sessions"][0]


def _monday(day: dt.date) -> str:
    return (day - dt.timedelta(days=day.weekday())).isoformat()


# ── create_check_in ──────────────────────────────────────────────────────────


def test_a_new_check_in_pushes_once_to_every_device_and_a_repeat_does_not(phone):
    with use_subject(EMAIL):
        made = tools.create_check_in(prompt="Left knee pain 0-10?", kind="scale_0_10",
                                     active_to=_ahead(5).isoformat())
        again = tools.create_check_in(prompt="Left knee pain 0-10?", kind="scale_0_10",
                                      active_to=_ahead(5).isoformat())
    assert made["existing"] is False and again["existing"] is True and again["id"] == made["id"]

    sent = _sent(phone)
    assert len(sent) == 2  # one push, to each of the two devices
    assert sorted(sub.endpoint for sub, *_ in phone.sent) == sorted([PHONE, LAPTOP])
    n = sent[0]
    assert n["title"] == "New check-in" and n["body"] == "Left knee pain 0-10?"
    assert n["navigate"].endswith("/#/today") and n["tag"] == f"traen-question-{made['id']}"
    assert n["data"] == {"kind": "question", "source_id": made["id"]}
    [log] = _logs(phone.aid)
    assert (log.kind, log.devices, log.delivered, log.source_id) == ("question", 2, 2, made["id"])


def test_a_check_in_that_starts_on_a_later_day_is_not_pushed(phone):
    """A push points at the dashboard, and Today shows a check-in only inside its window:
    one that starts later is not there yet, so the phone is not sent to look for it."""
    with use_subject(EMAIL):
        later = tools.create_check_in(prompt="Sleep quality yesterday?", kind="text",
                                      active_from=_ahead(3).isoformat(), active_to=_ahead(6).isoformat())
        now = tools.create_check_in(prompt="Legs heavy today?", kind="bool", active_to=_ahead(2).isoformat())
    assert (later["status"], later["existing"]) == ("pending", False)
    assert now["status"] == "active"
    assert {n["body"] for n in _sent(phone)} == {"Legs heavy today?"}
    assert [log.source_id for log in _logs(phone.aid)] == [now["id"]]


def test_a_check_in_moved_onto_today_pushes_and_an_end_move_repeat_or_later_start_does_not(phone):
    """update_check_in pushes by create_check_in's rule, only for a check-in its move brings
    onto Today. Moving the end of one already on Today, a repeat of a move, a move to a
    still-later start and an end each send nothing."""
    with use_subject(EMAIL):
        shown = tools.create_check_in(prompt="Achilles 0-10?", kind="scale_0_10", active_to=_ahead(3).isoformat())
        later = tools.create_check_in(prompt="Sleep quality?", kind="text",
                                      active_from=_ahead(2).isoformat(), active_to=_ahead(4).isoformat())
    wait_for_pushes()
    phone.sent.clear()
    with use_subject(EMAIL):
        tools.update_check_in(shown["id"], active_to=_ahead(6).isoformat())  # already on Today
        tools.update_check_in(later["id"], active_to=_ahead(5).isoformat())  # still starts later
        moved = tools.update_check_in(later["id"], active_from=_ahead(0).isoformat())  # onto Today
        tools.update_check_in(later["id"], active_from=_ahead(0).isoformat())  # changes nothing
        tools.update_check_in(shown["id"], end=True)  # off Today
    assert moved["status"] == "active"
    sent = _sent(phone)
    assert len(sent) == 2  # one push, to each of the two devices
    n = sent[0]
    assert n["title"] == "Check-in changed" and n["body"] == "Sleep quality?"
    assert n["navigate"].endswith("/#/today") and n["tag"] == f"traen-question-{later['id']}"
    assert n["data"] == {"kind": "question", "source_id": later["id"]}


# ── put_sessions ─────────────────────────────────────────────────────────────


def test_a_put_sessions_that_changes_the_plan_pushes_once_and_lands_on_its_week(phone):
    day = _ahead(9)
    created = _create(day)
    sent = _sent(phone)
    assert len(sent) == 2
    n = sent[0]
    assert n["title"] == "Training updated"
    assert n["body"] == "Added an easy run after the rest day"  # the athlete's Claude's own reason
    assert n["navigate"].endswith(f"/#/calendar/{_monday(day)}") and n["tag"] == "traen-plan-change"
    assert n["data"] == {"kind": "plan_change", "source_id": created["session_id"]}
    assert "coach" not in (n["title"] + n["body"]).lower()
    [log] = _logs(phone.aid)
    assert (log.kind, log.devices, log.delivered) == ("plan_change", 2, 2)


def test_a_put_sessions_that_changes_nothing_sends_nothing(phone):
    day = _ahead(9)
    created = _create(day)
    assert len(_sent(phone)) == 2
    _age_the_log(phone.aid)
    with use_subject(EMAIL):
        # The same session, resubmitted against its own token: every item matches the store.
        same = tools.put_sessions(items=[{"session_yaml": _session_yaml(day, sid=created["session_id"]),
                                          "base_revision": created["base_revision"]}],
                                              brief=current_brief(), reason="same again")
        # A retried id-less create of it: the live session is the answer, nothing is created.
        retried = tools.put_sessions(items=[{"session_yaml": _session_yaml(day), "base_revision": "new"}],
                                     brief=current_brief(), reason="retried")
    assert same["changed"] is False and same["sessions"][0]["status"] == "unchanged"
    assert retried["changed"] is False and retried["sessions"][0]["status"] == "existing"
    assert len(_sent(phone)) == 2 and len(_logs(phone.aid)) == 1


def test_a_removal_is_a_plan_change(phone):
    created = _create(_ahead(9))
    _age_the_log(phone.aid)
    with use_subject(EMAIL):
        out = tools.put_sessions(remove=[{"session_id": created["session_id"],
                                          "base_revision": created["base_revision"]}],
                                 brief=current_brief(), reason="Dropped the run: travelling that day")
    assert out["changed"] is True
    assert [n["body"] for n in _sent(phone)][-1] == "Dropped the run: travelling that day"
    assert len(_logs(phone.aid)) == 2


# ── plan_revert ──────────────────────────────────────────────────────────────


def test_plan_revert_pushes_when_it_changed_the_session_and_not_when_it_did_not(phone):
    day = _ahead(10)
    created = _create(day)
    with use_subject(EMAIL):
        tools.put_sessions(items=[{"session_yaml": _session_yaml(day, minutes=45.0, sid=created["session_id"]),
                                   "base_revision": created["base_revision"]}],
                                       brief=current_brief(), reason="Longer easy run")
    _age_the_log(phone.aid)
    before = len(_sent(phone))

    with use_subject(EMAIL):
        back = tools.plan_revert(created["session_id"], 1, reason="Back to the shorter run: the knee")
    assert back["changed"] is True
    sent = _sent(phone)
    assert len(sent) == before + 2  # one push, to each device
    n = sent[-1]
    assert n["title"] == "Training updated" and n["body"] == "Back to the shorter run: the knee"
    assert n["navigate"].endswith(f"/#/calendar/{_monday(day)}")
    assert n["data"] == {"kind": "plan_change", "source_id": created["session_id"]}

    _age_the_log(phone.aid)
    with use_subject(EMAIL):
        again = tools.plan_revert(created["session_id"], 1, reason="the same revert again")
    assert again["changed"] is False
    assert len(_sent(phone)) == before + 2


def test_an_undo_of_a_whole_write_pushes_once_and_a_repeat_does_not(phone):
    """One push for the whole undo, not one per session, landing on its earliest session's week."""
    early, late = _ahead(10), _ahead(17)
    with use_subject(EMAIL):
        write = tools.put_sessions(items=[{"session_yaml": _session_yaml(early), "base_revision": "new"},
                                          {"session_yaml": _session_yaml(late), "base_revision": "new"}],
                                   brief=current_brief(), reason="Two easy runs")
    _age_the_log(phone.aid)
    before = len(_sent(phone))

    with use_subject(EMAIL):
        undone = tools.plan_revert(write_id=write["write_id"], reason="Not those two after all")
    assert undone["changed"] is True and len(undone["sessions"]) == 2
    sent = _sent(phone)
    assert len(sent) == before + 2  # one push, to each device
    n = sent[-1]
    assert n["body"] == "Not those two after all" and n["navigate"].endswith(f"/#/calendar/{_monday(early)}")

    _age_the_log(phone.aid)
    with use_subject(EMAIL):
        again = tools.plan_revert(write_id=write["write_id"], reason="Not those two after all")
    assert again["changed"] is False
    assert len(_sent(phone)) == before + 2


# ── the switches, failures, timing and tenancy ───────────────────────────────


def test_a_switched_off_kind_stays_quiet_and_the_write_still_lands(phone):
    with use_athlete(phone.aid), open_session() as s:
        store.set_preferences(s, {"plan_change": False, "question": False})
    created = _create(_ahead(9))
    with use_subject(EMAIL):
        made = tools.create_check_in(prompt="Calf tightness 0-10?", kind="scale_0_10",
                                     active_to=_ahead(4).isoformat())
        assert tools.plan_session(created["session_id"])["session_yaml"]
    assert made["existing"] is False
    assert _sent(phone) == [] and _logs(phone.aid) == []


def test_a_delivery_error_never_fails_the_tool(phone, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("push service on fire")

    monkeypatch.setattr("traen.notifications.dispatch._send", boom)
    with capture_logs() as logs:
        created = _create(_ahead(9))
        with use_subject(EMAIL):
            made = tools.create_check_in(prompt="Energy today 0-10?", kind="scale_0_10",
                                         active_to=_ahead(3).isoformat())
        wait_for_pushes()
    assert created["status"] == "created" and made["existing"] is False
    failed = [e for e in logs if e["event"] == "push notification partly failed"]
    assert [e["kind"] for e in failed] == ["plan_change", "question"]
    assert all(e["error"] == "RuntimeError: push service on fire" and e["delivered"] == 0 for e in failed)
    assert [(log.devices, log.failed) for log in _logs(phone.aid)] == [(2, 2), (2, 2)]
    with use_athlete(phone.aid), open_session() as s:  # the devices stand: the next push tries them again
        assert len(s.execute(select(PushSubscription)).scalars().all()) == 2


def test_a_refusing_push_service_is_recorded_and_the_write_lands(phone):
    phone.failures[PHONE] = PushDeliveryError("push service answered 429: slow down")
    created = _create(_ahead(9))
    assert created["status"] == "created"
    [log] = _logs(phone.aid)
    assert (log.devices, log.delivered, log.failed) == (2, 1, 1)


def test_a_push_that_cannot_even_be_queued_never_fails_the_tool(phone, monkeypatch):
    def no_worker():
        raise RuntimeError("cannot schedule new futures after interpreter shutdown")

    monkeypatch.setattr(dispatch, "_push_worker", no_worker)
    with capture_logs() as logs:
        created = _create(_ahead(9))
    assert created["status"] == "created"
    assert [e["event"] for e in logs if e["log_level"] == "warning"] == ["push notification not queued"]


def test_a_slow_push_service_never_holds_up_the_write(phone, monkeypatch):
    caller = threading.current_thread()
    started, release, finished = threading.Event(), threading.Event(), threading.Event()
    threads: list[threading.Thread] = []

    def slow(subscription, push, **_):
        threads.append(threading.current_thread())
        started.set()
        release.wait(5)
        finished.set()

    monkeypatch.setattr("traen.notifications.dispatch._send", slow)
    try:
        created = _create(_ahead(9))
        assert created["status"] == "created"
        # The write has answered while the push service is still holding the first send.
        assert started.wait(5) and not finished.is_set()
    finally:
        release.set()
    wait_for_pushes()
    assert finished.is_set() and threads and all(t is not caller for t in threads)


def test_no_push_reaches_another_athlete_and_each_athletes_window_is_their_own(phone):
    other = _with_devices(OTHER, OTHER_PHONE)
    _create(_ahead(9))
    # Straight after: the other athlete's first plan change is news to THEM — the
    # coalescing window reads only their own log.
    _create(_ahead(9), subject=OTHER, reason="Their own change")
    with use_subject(OTHER):
        tools.create_check_in(prompt="Their check-in?", kind="bool", active_to=_ahead(2).isoformat())

    wait_for_pushes()
    to = {}
    for sub, push, *_ in phone.sent:
        to.setdefault(sub.endpoint, []).append(push.to_dict()["notification"]["body"])
    assert to == {
        PHONE: ["Added an easy run after the rest day"],
        LAPTOP: ["Added an easy run after the rest day"],
        OTHER_PHONE: ["Their own change", "Their check-in?"],
    }
    assert [log.kind for log in _logs(phone.aid)] == ["plan_change"]
    assert [log.kind for log in _logs(other)] == ["plan_change", "question"]


def test_a_tool_call_through_the_mcp_handler_pushes_as_the_tokens_athlete(phone):
    """The path /mcp runs: the handler validates, runs the tool on a worker thread as the
    access token's subject, and the push follows on the push worker."""
    other = _with_devices(OTHER, OTHER_PHONE)
    mcp_call(EMAIL, "put_sessions", {
        "items": [{"session_yaml": _session_yaml(_ahead(9)), "base_revision": "new"}],
        "brief": current_brief(EMAIL), "reason": "Through the handler",
    })
    wait_for_pushes()
    assert sorted(sub.endpoint for sub, *_ in phone.sent) == sorted([PHONE, LAPTOP])
    assert _logs(other) == []
