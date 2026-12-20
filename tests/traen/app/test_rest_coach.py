"""The Coach screen's routes (``traen.app.coach_api``): read, send, stop, retry and the live stream, under the
dashboard's own login, over a fake Anthropic client. A refusal is ``{"detail", "code"}``; another athlete's
reply is not found.
"""

from __future__ import annotations

import time

import pytest

from tests.traen.chat.fakes import FakeAnthropic, status_error, text
from traen.chat import pubmed
from traen.db.tenancy import provision_user


@pytest.fixture
def coach(client, monkeypatch):
    async def none(_url, *, client=None):
        return []

    monkeypatch.setattr(pubmed, "definitions", none)
    provision_user("coach-rest@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "coach-rest@example.com")
    fake = FakeAnthropic()
    client.app.state.chat.client = fake
    return fake


def _until_done(client) -> dict:
    for _ in range(300):
        thread = client.get("/api/coach").json()
        if thread["turn"] and thread["turn"]["status"] not in ("queued", "running"):
            return thread
        time.sleep(0.01)
    raise AssertionError("the turn never ended")


def test_an_empty_thread_reads_as_no_messages(client, coach):
    assert client.get("/api/coach").json() == {"messages": [], "has_more": False, "turn": None}


def test_a_message_is_answered_and_read_back(client, coach):
    coach.add(text("A solid week."))
    r = client.post("/api/coach/messages", json={"text": "How was my week?"})
    assert r.status_code == 200, r.text
    assert r.json()["message"]["role"] == "athlete" and r.json()["turn"]["status"] == "queued"
    thread = _until_done(client)
    assert [m["role"] for m in thread["messages"]] == ["athlete", "coach"]
    assert thread["messages"][1]["parts"] == [{"type": "text", "text": "A solid week."}]
    assert thread["turn"]["status"] == "done"


def test_refusals_carry_a_code(client, coach):
    r = client.post("/api/coach/messages", json={"text": "   "})
    assert (r.status_code, r.json()["code"]) == (422, "EMPTY_MESSAGE")
    r = client.post("/api/coach/turns/00000000-0000-0000-0000-000000000001/retry")
    assert (r.status_code, r.json()["code"]) == (404, "NO_TURN")


def test_a_failed_reply_is_retried_through_its_route(client, coach):
    coach.add(status_error(529))
    turn = client.post("/api/coach/messages", json={"text": "Hi"}).json()["turn"]
    assert _until_done(client)["turn"] == {"id": turn["id"], "status": "failed", "error": "overloaded"}
    coach.add(text("Hello."))
    assert client.post(f"/api/coach/turns/{turn['id']}/retry").status_code == 200
    assert _until_done(client)["turn"]["status"] == "done"


def test_another_athletes_reply_is_not_found(client, coach, monkeypatch):
    coach.add(status_error(529))
    turn = client.post("/api/coach/messages", json={"text": "Hi"}).json()["turn"]
    _until_done(client)
    provision_user("someone-else@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "someone-else@example.com")
    r = client.post(f"/api/coach/turns/{turn['id']}/retry")
    assert (r.status_code, r.json()["code"]) == (404, "NO_TURN")
    assert client.get("/api/coach").json()["messages"] == []


def test_the_stream_opens_with_what_the_screen_lacks(client, coach):
    coach.add(text("A solid week."))
    client.post("/api/coach/messages", json={"text": "How was my week?"})
    _until_done(client)
    with client.stream("GET", "/api/coach/stream?last_event_id=1") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        lines = []
        for line in r.iter_lines():
            lines.append(line)
            if line.startswith("event: turn"):
                break
    assert lines[0] == "retry: 3000"
    assert "event: message" in lines and "id: 3" in lines  # the answer (seq 3), past the athlete's message (1)
    assert not any('"role":"athlete"' in line for line in lines)


def test_a_resume_point_that_is_no_number_is_ignored(client, coach):
    # "²" is a digit to str.isdigit() but not to int(): it once answered 500.
    with client.stream("GET", "/api/coach/stream?last_event_id=%C2%B2") as r:
        assert r.status_code == 200
        assert next(r.iter_lines()) == "retry: 3000"
