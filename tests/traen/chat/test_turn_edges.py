"""The edges of a turn: a stop asked in another process, a turn another process settled, a stop while the turn waits
at the ceiling or a data query waits its turn, a plain request refused as well, a request that fails mid-stream, an
empty reply, a retried turn the sweep must not take for a lost one, a failed turn the nightly compaction must leave
retryable, a process that goes down mid-request, and the live stream's queue.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import uuid

import pytest
from sqlalchemy import select, update
from starlette.requests import Request
from structlog.testing import capture_logs

from tests.traen.chat.fakes import Breaks, Hold, Reply, compaction, settle, status_error, text, tool_call
from traen.analytics.training_query import service
from traen.app import coach_api
from traen.chat import runtime as chat_runtime
from traen.chat import store
from traen.chat.request import FULL
from traen.chat.runtime import ChatRuntime
from traen.db.coach_chat_models import CoachMessage, CoachThread, CoachTurn
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tool_call_models import ToolCall
from traen.llm import accounting

pytestmark = [pytest.mark.fail_closed, pytest.mark.anyio]

BIG = {"input_tokens": 10, "cache_read_input_tokens": 500, "cache_creation_input_tokens": 100, "output_tokens": 10}


def _kinds(athlete) -> list[str]:
    with use_athlete(athlete), open_session() as s:
        return [m.kind for m in s.execute(select(CoachMessage).order_by(CoachMessage.seq)).scalars()]


def _turn(athlete) -> CoachTurn:
    with use_athlete(athlete), open_session() as s:
        turn = s.execute(select(CoachTurn).order_by(CoachTurn.created_at.desc()).limit(1)).scalar_one()
        s.expunge(turn)
        return turn


async def _until(predicate, what: str) -> None:
    for _ in range(500):
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"never: {what}")


async def _streaming(runtime, athlete) -> None:
    def seen():
        live = runtime.hub.live.get(athlete)
        return live is not None and bool(live.parts) and bool(live.parts[0].get("text"))

    await _until(seen, "the reply streams")


async def test_a_stop_asked_in_another_process_ends_the_turn_at_its_runners_next_beat(
        athlete, fake, make_runtime, monkeypatch):
    monkeypatch.setattr(chat_runtime, "HEARTBEAT_EVERY", 0.02)
    fake.add(Hold("Half an ans"))
    here = make_runtime()
    sent = await here.send(athlete, "Plan my week")
    turn_id = uuid.UUID(sent["turn"]["id"])
    await _streaming(here, athlete)
    task = here._turns[turn_id]
    here._start(athlete, turn_id)  # the sweep's second start of a turn this process runs starts nothing
    assert here._turns[turn_id] is task

    elsewhere = make_runtime()
    view = await elsewhere.stop(athlete, turn_id)
    assert view["status"] == "running"  # its runner is alive: the stop is asked, not done over its head
    assert _turn(athlete).stop_requested
    await settle(here)
    assert (_turn(athlete).status, _kinds(athlete)) == ("stopped", ["athlete", "clock", "reply", "note"])


async def test_a_process_that_goes_down_leaves_no_request_running(athlete, fake, make_runtime):
    """The task that reads the stream ends with the turn: one left behind reads on, billed, until the process dies."""
    before = asyncio.all_tasks()
    fake.add(Hold())
    runtime = make_runtime()
    await runtime.send(athlete, "Hi")
    await _streaming(runtime, athlete)
    await runtime.close()
    await asyncio.sleep(0)
    assert len(fake.requests) == 1 and asyncio.all_tasks() <= before
    assert _turn(athlete).status == "running"  # the next process takes it over


async def test_a_turn_settled_elsewhere_is_left_as_it_is(athlete, fake, make_runtime):
    fake.add(Hold("Half an ans"))
    runtime = make_runtime()
    sent = await runtime.send(athlete, "Plan my week")
    turn_id = uuid.UUID(sent["turn"]["id"])
    await _streaming(runtime, athlete)
    with use_athlete(athlete), open_session() as s:  # as a process that took the turn for a lost one leaves it
        thread = store.locked_thread(s)
        store.close_open_reply(s, thread, note=store.STOPPED_NOTE, turn_id=turn_id)
        s.execute(update(CoachTurn).values(status="stopped"))
    await runtime.stop(athlete, turn_id)
    await settle(runtime)
    assert _kinds(athlete) == ["athlete", "clock", "note"]  # no second reply and note after the first note


async def test_a_stop_while_the_turn_waits_at_the_ceiling_ends_it_at_once(athlete, fake, make_runtime):
    runtime = make_runtime(coach_compact_at_tokens=10**9, coach_ceiling_tokens=600)
    for i, message in enumerate(("One", "Two")):
        fake.add(text(f"Answer {i + 1}.", usage=BIG))
        await runtime.send(athlete, message)
        await settle(runtime)
    fake.add(Hold("Summary so f"))  # the size compaction the third turn waits for never ends
    sent = await runtime.send(athlete, "Three")
    turn_id = uuid.UUID(sent["turn"]["id"])
    await _until(lambda: len(fake.requests) == 3, "the compaction is asked for")
    assert "compaction" in fake.requests[-1]
    await runtime.stop(athlete, turn_id)
    await _until(lambda: turn_id not in runtime._turns, "the turn ends")
    assert _turn(athlete).status == "stopped"
    assert _kinds(athlete)[-3:] == ["athlete", "clock", "note"]
    await runtime.close()


async def test_a_plain_request_refused_as_well_leaves_the_process_on_the_full_form(athlete, fake, make_runtime):
    fake.add(status_error(400), status_error(400))
    runtime = make_runtime()
    await runtime.send(athlete, "Hi")
    await settle(runtime)
    assert (_turn(athlete).status, _turn(athlete).error) == ("failed", "refused_request")
    assert runtime.form == FULL


async def test_a_request_that_fails_mid_stream_is_billed_for_what_it_read(athlete, fake, make_runtime, monkeypatch):
    written = []
    monkeypatch.setattr(accounting, "record_cost_events", lambda *, subject, events: written.extend(events))
    fake.add(Breaks(status=529, input_tokens=1_000))
    runtime = make_runtime()
    await runtime.send(athlete, "Hi")
    await settle(runtime)
    assert (_turn(athlete).status, _turn(athlete).error) == ("failed", "overloaded")
    assert [(e.consumer, e.input_tokens) for e in written] == [("coach:turn", 1_000)]
    assert written[0].cost_usd and written[0].cost_usd > 0


THINKING = {"type": "thinking", "thinking": "", "signature": "sig-1"}


def _empty(stop_reason: str | None = "end_turn") -> Reply:
    """A reply with nothing to read: only thinking, which the screen never shows as an answer."""
    return Reply([THINKING], stop_reason=stop_reason)


def _empty_lines(logs: list[dict]) -> list[tuple]:
    return [(line["stop_reason"], line["sent_again"]) for line in logs if line["event"] == "coach_reply_empty"]


@pytest.mark.parametrize("blocks, stop_reason", [
    ([THINKING], "end_turn"), ([THINKING, {"type": "text", "text": " \n"}], "end_turn"), ([], None),
], ids=["only thinking", "blank text", "nothing"])
async def test_an_empty_reply_is_kept_out_of_the_history_and_the_same_request_is_sent_once_more(
        athlete, fake, make_runtime, blocks, stop_reason):
    fake.add(Reply(blocks, stop_reason=stop_reason), text("A solid week."))
    runtime = make_runtime()
    with capture_logs() as logs:
        await runtime.send(athlete, "How was my week?")
        await settle(runtime)
    first, second = fake.requests
    assert json.dumps(second) == json.dumps(first)
    assert (_turn(athlete).status, _turn(athlete).error) == ("done", None)
    assert _kinds(athlete) == ["athlete", "clock", "reply"]
    assert (await runtime.read(athlete))["messages"][-1]["parts"] == [{"type": "text", "text": "A solid week."}]
    assert _empty_lines(logs) == [(stop_reason, True)]


async def test_a_reply_empty_twice_fails_the_turn_and_retry_answers_it(athlete, fake, make_runtime, monkeypatch):
    billed = []
    monkeypatch.setattr(accounting, "record_cost_events", lambda *, subject, events: billed.extend(events))
    fake.add(_empty(), _empty())
    runtime = make_runtime()
    with capture_logs() as logs:
        sent = await runtime.send(athlete, "How was my week?")
        await settle(runtime)
    assert (_turn(athlete).status, _turn(athlete).error) == ("failed", "empty")
    assert _kinds(athlete) == ["athlete", "clock"] and len(fake.requests) == len(billed) == 2
    assert _empty_lines(logs) == [("end_turn", True), ("end_turn", False)]
    fake.add(text("A solid week."))
    await runtime.retry(athlete, uuid.UUID(sent["turn"]["id"]))
    await settle(runtime)
    assert _turn(athlete).status == "done" and _kinds(athlete) == ["athlete", "clock", "reply"]


async def test_the_request_sent_again_is_the_same_one_though_a_compaction_landed_between(
        athlete, fake, make_runtime, monkeypatch):
    runtime = make_runtime()
    for i, message in enumerate(("One", "Two")):
        fake.add(text(f"Answer {i + 1}."))
        await runtime.send(athlete, message)
        await settle(runtime)
    asked = runtime._request

    async def compacted_meanwhile(*args):
        result = await asked(*args)
        if len(fake.requests) == 3:  # a size compaction started by an earlier reply starts a new epoch just now
            fake.script.insert(0, compaction())
            assert await runtime._compact_later(athlete, "size")
        return result

    monkeypatch.setattr(runtime, "_request", compacted_meanwhile)
    fake.add(_empty(), text("Answer 3."))
    await runtime.send(athlete, "Three")
    await settle(runtime)
    _, _, first, _, second = fake.requests
    assert json.dumps(second) == json.dumps(first) and _turn(athlete).status == "done"


@pytest.mark.parametrize("stop_reason", ["max_tokens", "refusal", "a_reason_longer_than_the_forty_a_code_may_have"])
async def test_an_empty_reply_that_was_cut_off_or_refused_fails_the_turn_at_once(
        athlete, fake, make_runtime, stop_reason):
    fake.add(_empty(stop_reason))
    runtime = make_runtime()
    with capture_logs() as logs:
        await runtime.send(athlete, "How was my week?")
        await settle(runtime)
    assert (_turn(athlete).status, _turn(athlete).error) == ("failed", stop_reason[:40])
    assert _kinds(athlete) == ["athlete", "clock"] and len(fake.requests) == 1
    assert _empty_lines(logs) == [(stop_reason, False)]


async def test_an_empty_reply_is_sent_again_once_in_a_turn_and_no_tool_runs_twice(athlete, fake, make_runtime):
    fake.add(_empty(), tool_call("search_conversation", {"query": "knee"}), _empty())
    runtime = make_runtime()
    sent = await runtime.send(athlete, "Did I mention my knee?")
    await settle(runtime)
    assert (_turn(athlete).status, _turn(athlete).error) == ("failed", "empty") and len(fake.requests) == 3
    fake.add(text("Nothing earlier."))
    await runtime.retry(athlete, uuid.UUID(sent["turn"]["id"]))  # goes on from the tool's answer
    await settle(runtime)
    assert _turn(athlete).status == "done"
    assert _kinds(athlete) == ["athlete", "clock", "reply", "results", "reply"]
    with use_athlete(athlete), open_session() as s:
        assert s.execute(select(ToolCall.tool)).scalars().all() == ["search_conversation"]


async def test_an_empty_reply_the_athlete_stopped_is_not_sent_again(athlete, fake, make_runtime, monkeypatch):
    fake.add(_empty())
    runtime = make_runtime()
    asked = runtime._request

    async def stopped_as_it_ended(*args):
        result = await asked(*args)
        args[-1].set()  # the stop landed as the reply's last event did
        return result

    monkeypatch.setattr(runtime, "_request", stopped_as_it_ended)
    await runtime.send(athlete, "How was my week?")
    await settle(runtime)
    assert _turn(athlete).status == "stopped" and len(fake.requests) == 1
    assert _kinds(athlete) == ["athlete", "clock", "note"]


async def test_a_reply_that_is_only_a_tool_call_or_was_cut_off_after_some_text_is_no_empty_one(
        athlete, fake, make_runtime):
    fake.add(Reply([{"type": "tool_use", "id": "toolu_1", "name": "sync_status", "input": {}}], stop_reason="tool_use"),
             text("Your watch is conn", stop_reason="max_tokens"))
    runtime = make_runtime()
    with capture_logs() as logs:
        await runtime.send(athlete, "Is my watch syncing?")
        await settle(runtime)
    assert (_turn(athlete).status, _turn(athlete).error) == ("done", None) and len(fake.requests) == 2
    assert _kinds(athlete) == ["athlete", "clock", "reply", "results", "reply"] and _empty_lines(logs) == []


async def test_a_stop_ends_a_data_query_that_waits_its_turn(athlete, fake, make_runtime):
    """It may wait 30 s, and otherwise a stop is only looked at between two calls. It ends as the refusal it is,
    recorded and stored like any call's, and nothing goes on without the turn."""
    fake.add(tool_call("query_training_data", {"sql": "SELECT 1"}))
    runtime = make_runtime()
    with service._LOCK:  # another query runs
        sent = await runtime.send(athlete, "How was my week?")
        async with asyncio.timeout(10):
            while service._PLACES._value == service.WAITING_MAX:
                await asyncio.sleep(0.01)
        await runtime.stop(athlete, uuid.UUID(sent["turn"]["id"]))
        await asyncio.wait_for(settle(runtime), 10)
    assert _turn(athlete).status == "stopped" and service._PLACES._value == service.WAITING_MAX
    with use_athlete(athlete), open_session() as s:
        (result,) = s.execute(select(CoachMessage.content).where(CoachMessage.kind == "results")).scalar_one()
        recorded = s.execute(select(ToolCall.tool, ToolCall.outcome, ToolCall.refusal_code)).all()
    assert result["is_error"] and "BUSY" in result["content"]
    assert recorded == [("query_training_data", "refused", "BUSY")]


async def test_a_retried_turn_is_not_taken_for_a_lost_one(athlete, fake, make_runtime):
    fake.add(status_error(429))
    runtime = make_runtime()
    sent = await runtime.send(athlete, "Hi")
    await settle(runtime)
    with use_athlete(athlete), open_session() as s:  # failed long ago
        s.execute(update(CoachTurn).values(created_at=dt.datetime(2026, 1, 1), heartbeat_at=dt.datetime(2026, 1, 1)))
    fake.add(Hold())
    turn_id = uuid.UUID(sent["turn"]["id"])
    await runtime.retry(athlete, turn_id)
    assert not ChatRuntime._lost(_turn(athlete), dt.datetime.now(dt.timezone.utc))
    await runtime.stop(athlete, turn_id)
    await settle(runtime)


async def test_the_nightly_compaction_leaves_a_failed_turn_retryable(athlete, fake, make_runtime):
    fake.add(status_error(429))
    runtime = make_runtime()
    sent = await runtime.send(athlete, "How was my week?")
    await settle(runtime)
    assert not await runtime._compact(athlete, "nightly")  # nothing the coach said yet: nothing to summarize
    assert _kinds(athlete) == ["athlete", "clock"]
    fake.add(text("A solid week."))
    await runtime.retry(athlete, uuid.UUID(sent["turn"]["id"]))
    await settle(runtime)
    assert _turn(athlete).status == "done"


def test_a_stopped_reply_that_was_whole_still_ends_on_the_note(athlete):
    with use_athlete(athlete), open_session() as s:
        thread = CoachThread()
        s.add(thread)
        s.flush()
        store.append(s, thread, role="user", kind="athlete", content=[{"type": "text", "text": "Hi"}])
        store.append(s, thread, role="assistant", kind="reply", content=[{"type": "text", "text": "Hello."}])
        store.close_open_reply(s, thread, note=store.STOPPED_NOTE, turn_id=None)
        assert store.last_message(s, thread).kind == "reply"  # a whole answer needs no note
        store.close_open_reply(s, thread, note=store.STOPPED_NOTE, turn_id=None, always=True)
        assert store.last_message(s, thread).kind == "note"


async def test_the_live_stream_listens_only_once_its_body_is_read(athlete, make_runtime):
    runtime = make_runtime()

    class App:
        state = type("State", (), {"chat": runtime})()

    request = Request({"type": "http", "method": "GET", "path": "/api/coach/stream", "headers": [],
                       "query_string": b"", "app": App()})
    response = await coach_api.stream(request, last_event_id=None, athlete_id=athlete)
    assert not runtime.hub.listening(athlete)  # a response cancelled before it starts leaves no listener
    await response.body_iterator.aclose()
    assert not runtime.hub.listening(athlete)
