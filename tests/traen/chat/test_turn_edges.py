"""The edges of a turn: a stop asked in another process, a turn another process settled, a stop while the turn waits
at the ceiling, a plain request refused as well, a request that fails mid-stream, a retried turn the sweep must
not take for a lost one, a failed turn the nightly compaction must leave retryable, and the live stream's queue.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid

import pytest
from sqlalchemy import select, update
from starlette.requests import Request

from tests.traen.chat.fakes import Breaks, Hold, settle, status_error, text
from traen.app import coach_api
from traen.chat import runtime as chat_runtime
from traen.chat import store
from traen.chat.request import FULL
from traen.chat.runtime import ChatRuntime
from traen.db.coach_chat_models import CoachMessage, CoachThread, CoachTurn
from traen.db.context import use_athlete
from traen.db.session import open_session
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
