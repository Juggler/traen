"""An item write's push, and what reaches a push, a log or the record (package 4, A.6).

An item put, revert or undo that changed something sends the fixed body "Plan updated", landing on
the Plan screen; never item text, a reason or a value the caller sent. On the real clock: the
coalescing window compares the process clock with the database's.
"""

from __future__ import annotations

import datetime as dt
import json
import logging

import pytest
from sqlalchemy import select, update
from structlog.testing import capture_logs

from tests.traen.app.plan_tool_calls import (
    MARKER,
    NOTE,
    OTHER,
    SUBJECT,
    brief,
    item,
    new_note,
    ok,
    provision_two,
    put_items,
    put_session,
    refused,
    session_item,
)
from tests.traen.notifications.helpers import capture_sends, configure_push, device_keys
from traen.db.context import use_athlete
from traen.db.notification_models import NotificationLog
from traen.db.plan_item_models import PlanItemRevision
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.db.tool_call_models import ToolCall
from traen.integrations.webpush import PushDeliveryError
from traen.notifications import store
from traen.notifications.dispatch import PLAN_CHANGE_COALESCE_WINDOW, wait_for_pushes

PHONE = "https://web.push.apple.com/plan-tool-layer"


@pytest.fixture
def phone(monkeypatch):
    provision_two()
    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    cap.aid = provision_user(SUBJECT)
    with use_athlete(cap.aid), open_session() as s:
        store.upsert_subscription(s, endpoint=PHONE, **device_keys())
    yield cap
    wait_for_pushes()


def _pushed(cap) -> list[dict]:
    wait_for_pushes()
    return [payload["notification"] for payload in cap.payloads]


def _age_the_log(aid) -> None:
    wait_for_pushes()
    with use_athlete(aid), open_session() as s:
        s.execute(update(NotificationLog).values(
            created_at=dt.datetime.now(dt.UTC) - PLAN_CHANGE_COALESCE_WINDOW - dt.timedelta(minutes=1)))


def test_an_item_put_revert_and_undo_each_push_the_fixed_body(phone):
    note, token, _write = new_note()
    (first,) = _pushed(phone)
    assert (first["title"], first["body"]) == ("Training updated", "Plan updated")
    assert first["navigate"].endswith("/#/profile/memory/changes") and first["tag"] == "traen-plan-change"

    _age_the_log(phone.aid)
    closed = put_items(item({**NOTE, "id": note, "status": "closed"}, token))
    assert _pushed(phone)[-1]["data"] == {"kind": "plan_change", "source_id": closed["write_id"]}
    assert len(phone.payloads) == 2
    _age_the_log(phone.aid)
    ok("plan_revert", {"item_id": note, "to_revision": 1, "reason": "reopen"})
    assert len(_pushed(phone)) == 3
    _age_the_log(phone.aid)
    edit = put_items(item({**NOTE, "id": note, "text": "new made-up text"},
                          ok("plan_items", {"ids": [note]})["items"][0]["base_revision"]))
    assert len(_pushed(phone)) == 4
    _age_the_log(phone.aid)
    ok("plan_revert", {"write_id": edit["write_id"], "reason": "not that"})
    sent = _pushed(phone)
    assert len(sent) == 5 and {n["body"] for n in sent} == {"Plan updated"}
    with use_athlete(phone.aid), open_session() as s:
        assert set(s.execute(select(NotificationLog.body)).scalars()) == {"Plan updated"}  # stored as such


def test_an_item_write_that_changed_nothing_sends_nothing(phone):
    note, token, write = new_note()
    _age_the_log(phone.aid)
    before = len(_pushed(phone))
    put_items(item({**NOTE, "id": note}, token))  # unchanged
    put_items(item(NOTE))  # a repeated create: existing
    ok("plan_revert", {"item_id": note, "to_revision": 1, "reason": "already so"})
    confirmed = put_items(confirm=[note])  # kept as it is: a revision, and no change of content
    assert confirmed["write_id"] not in (None, write)
    assert len(_pushed(phone)) == before


def test_a_burst_of_item_writes_is_one_push(phone):
    for title in ("One", "Two", "Three"):
        new_note(title)
    assert len(_pushed(phone)) == 1


def test_the_athletes_switch_holds_for_an_item_write(phone):
    with use_athlete(phone.aid), open_session() as s:
        store.set_preferences(s, {"plan_change": False})
    new_note()
    assert _pushed(phone) == []


def test_a_session_push_still_carries_the_reason(phone):
    put_session(reason="An easy run after the rest day")
    assert [n["body"] for n in _pushed(phone)] == ["An easy run after the rest day"]


def test_another_athletes_item_write_does_not_push_to_this_phone(phone):
    new_note(subject=OTHER)
    assert _pushed(phone) == []


def test_a_failed_push_of_an_item_write_never_fails_the_write(phone):
    phone.failures[PHONE] = PushDeliveryError("push service answered 429")
    assert new_note()[2]
    wait_for_pushes()


def test_no_item_text_reason_or_caller_value_reaches_a_push_a_log_or_the_record(phone, caplog):
    caplog.set_level(logging.INFO)
    secret = {**NOTE, "title": f"title {MARKER}", "text": f"text {MARKER}"}
    with capture_logs() as logs:
        made = put_items(item(secret), reason=f"reason {MARKER}")
        note, token = made["items"][0]["id"], made["items"][0]["base_revision"]
        bad = f"bad {MARKER}"
        refused("put_plan_items", {"items": [item({**secret, MARKER: MARKER})], "brief": brief(), "reason": bad})
        refused("put_plan_items", {"items": [item(secret)], "brief": MARKER, "reason": bad})
        refused("put_plan_items", {"items": [item(secret)], "brief": [MARKER], "reason": bad})
        refused("put_sessions", {"items": [session_item(MARKER)], "brief": MARKER, "reason": bad})
        refused("plan_revert", {"item_id": MARKER, "to_revision": 1, "reason": bad})
        refused("plan_revert", {"write_id": MARKER, "reason": bad})
        refused("plan_history", {"item_id": MARKER})
        refused("plan_items", {"ids": [MARKER], "kind": MARKER})
        _age_the_log(phone.aid)
        put_items(item({**secret, "id": note, "status": "closed"}, token), reason=f"closing {MARKER}")
        _age_the_log(phone.aid)
        ok("plan_revert", {"item_id": note, "to_revision": 1, "reason": f"reopening {MARKER}"})
        _age_the_log(phone.aid)
        ok("plan_revert", {"item_id": note, "to_revision": 2, "reason": f"closing again {MARKER}"})
        wait_for_pushes()

    assert len(phone.payloads) == 4 and MARKER not in json.dumps(phone.payloads)
    with use_athlete(phone.aid), open_session() as s:
        for model in (NotificationLog, ToolCall):
            rows = s.execute(select(model)).scalars().all()
            assert rows, model.__tablename__
            for row in rows:
                values = [str(getattr(row, column.key)) for column in model.__table__.columns]
                assert not any(MARKER in value for value in values), model.__tablename__
        # The store is where it belongs.
        assert any(MARKER in reason for reason in s.execute(select(PlanItemRevision.reason)).scalars())
    assert MARKER not in json.dumps(logs, default=str) and MARKER not in caplog.text
