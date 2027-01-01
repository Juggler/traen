"""A turn of the coach chat, end to end over a fake Anthropic client: the message stored with its clock line, the
request written whole, the reply streamed and stored verbatim, tool calls run and answered, and the turn ending on
the coach's message whatever happened (done, stopped, failed and retried, refused at the cap).
"""

from __future__ import annotations

import asyncio
import json
import uuid

import pytest
from sqlalchemy import select

from tests.traen.chat.fakes import Hold, settle, status_error, text, tool_call
from traen.chat import store
from traen.chat.request import FULL_BETAS, PLAIN, PLAIN_BETAS
from traen.chat.runtime import MAX_TEXT, ChatRefused
from traen.db.coach_chat_models import CoachMessage, CoachTurn
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tool_call_models import ToolCall

pytestmark = [pytest.mark.fail_closed, pytest.mark.anyio]


def _rows(athlete) -> list[tuple[str, str, object]]:
    with use_athlete(athlete), open_session() as s:
        return [(r.role, r.kind, r.content) for r in s.execute(select(CoachMessage).order_by(CoachMessage.seq))
                .scalars()]


def _turns(athlete) -> list[tuple[str, str | None]]:
    with use_athlete(athlete), open_session() as s:
        return [(t.status, t.error) for t in s.execute(select(CoachTurn).order_by(CoachTurn.created_at)).scalars()]


async def test_a_message_is_answered_and_the_request_carries_the_frozen_prefix(athlete, fake, make_runtime):
    fake.add(text("A solid week."))
    runtime = make_runtime()
    sent = await runtime.send(athlete, "How was my week?")
    assert sent["message"]["parts"] == [{"type": "text", "text": "How was my week?"}]
    assert sent["turn"]["status"] == "queued"
    await settle(runtime)

    rows = _rows(athlete)
    assert [(role, kind) for role, kind, _ in rows] == [("user", "athlete"), ("system", "clock"),
                                                       ("assistant", "reply")]
    assert rows[1][2].startswith("Now: ") and "first message" in rows[1][2]
    assert _turns(athlete) == [("done", None)]

    request = fake.requests[0]
    assert request["model"] == "claude-opus-5-6" and tuple(request["betas"]) == FULL_BETAS
    assert request["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    assert request["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    assert request["thinking"]["display"] == "updates" and request["output_config"] == {"effort": "high"}
    assert request["fallbacks"] == "default"
    assert [m["role"] for m in request["messages"]] == ["user", "system"]
    names = [t["name"] for t in request["tools"]]
    assert "plan_brief" in names and names[-8:] == ["search_conversation", "read_conversation",
                                                    "read_training_evidence", "run_subagent", "wake_ups",
                                                    "close_look", "pubmed_search", "pubmed_read"]

    shown = await runtime.read(athlete)
    assert [m["role"] for m in shown["messages"]] == ["athlete", "coach"]
    assert shown["messages"][1]["state"] == "complete"
    assert shown["messages"][1]["parts"] == [{"type": "text", "text": "A solid week."}]
    assert shown["turn"]["status"] == "done"


async def test_the_next_turn_sends_the_last_one_byte_for_byte_and_its_clock_line_names_the_gap(
        athlete, fake, make_runtime):
    fake.add(text("A solid week."), text("Rest tomorrow."))
    runtime = make_runtime()
    await runtime.send(athlete, "How was my week?")
    await settle(runtime)
    await runtime.send(athlete, "And tomorrow?")
    await settle(runtime)

    first, second = fake.requests
    assert first["system"] == second["system"] and first["tools"] == second["tools"]
    kept = first["messages"]
    assert json.dumps(second["messages"][:len(kept)]) == json.dumps(kept)
    assert second["messages"][len(kept)]["role"] == "assistant"
    clock = second["messages"][-1]
    assert clock["role"] == "system" and "Previous message: today" in clock["content"]


async def test_a_tool_call_runs_its_result_is_stored_and_the_screen_shows_the_call(athlete, fake, make_runtime):
    fake.add(tool_call("search_conversation", {"query": "knee"}, lead="Let me look."), text("Nothing earlier."))
    runtime = make_runtime()
    await runtime.send(athlete, "Did I mention my knee?")
    await settle(runtime)

    rows = _rows(athlete)
    assert [kind for _, kind, _ in rows] == ["athlete", "clock", "reply", "results", "reply"]
    result = rows[3][2][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "toolu_1" and "is_error" not in result
    assert json.loads(result["content"])["matched"] >= 1  # the athlete's own message matches "knee"

    second = fake.requests[1]["messages"]
    assert [m["role"] for m in second] == ["user", "system", "assistant", "user"]
    assert second[2]["content"][0] == {"type": "thinking", "thinking": "", "signature": "sig-1"}

    coach = (await runtime.read(athlete))["messages"][1]
    assert coach["parts"] == [
        {"type": "text", "text": "Let me look."},
        {"type": "tool", "id": "toolu_1", "name": "search_conversation", "label": "Searching our conversation",
         "status": "done"},
        {"type": "text", "text": "Nothing earlier."},
    ]
    with use_athlete(athlete), open_session() as s:
        calls = [(c.tool, c.caller, c.outcome) for c in s.execute(select(ToolCall)).scalars()]
    assert calls == [("search_conversation", "coach", "ok")]


async def test_a_traen_tool_runs_as_the_athlete_and_is_recorded_as_the_coachs(athlete, fake, make_runtime):
    fake.add(tool_call("sync_status", {}), text("Garmin is connected."))
    runtime = make_runtime()
    await runtime.send(athlete, "Is my watch syncing?")
    await settle(runtime)
    with use_athlete(athlete), open_session() as s:
        calls = [(c.tool, c.caller) for c in s.execute(select(ToolCall)).scalars()]
    assert calls == [("sync_status", "coach")]
    assert _turns(athlete) == [("done", None)]


async def test_a_stop_keeps_what_the_athlete_saw_and_ends_on_a_note(athlete, fake, make_runtime):
    fake.add(Hold("Half an ans"))
    runtime = make_runtime()
    sent = await runtime.send(athlete, "Plan my week")
    for _ in range(200):
        live = runtime.hub.live.get(athlete)
        if live is not None and live.parts and live.parts[0]["text"]:
            break
        await asyncio.sleep(0.01)
    with pytest.raises(ChatRefused) as refused:
        await runtime.send(athlete, "Hello?")
    assert refused.value.code == "TURN_RUNNING"
    await runtime.stop(athlete, uuid.UUID(sent["turn"]["id"]))
    await settle(runtime)

    rows = _rows(athlete)
    assert [(role, kind) for role, kind, _ in rows][-2:] == [("assistant", "reply"), ("assistant", "note")]
    assert rows[-2][2] == [{"type": "text", "text": "Half an ans"}]
    assert rows[-1][2] == [{"type": "text", "text": store.STOPPED_NOTE}]
    assert _turns(athlete) == [("stopped", None)]
    coach = (await runtime.read(athlete))["messages"][1]
    assert coach["state"] == "stopped" and coach["parts"] == [{"type": "text", "text": "Half an ans"}]


async def test_a_failed_turn_is_retried_from_where_it_stood(athlete, fake, make_runtime):
    fake.add(status_error(429))
    runtime = make_runtime()
    sent = await runtime.send(athlete, "How was my week?")
    await settle(runtime)
    assert _turns(athlete) == [("failed", "rate_limited")]

    fake.add(text("A solid week."))
    await runtime.retry(athlete, uuid.UUID(sent["turn"]["id"]))
    await settle(runtime)
    assert _turns(athlete) == [("done", None)]
    assert [kind for _, kind, _ in _rows(athlete)] == ["athlete", "clock", "reply"]


async def test_a_message_after_a_failed_turn_closes_it_with_a_note_first(athlete, fake, make_runtime):
    fake.add(status_error(429), text("Here it is."))
    runtime = make_runtime()
    await runtime.send(athlete, "How was my week?")
    await settle(runtime)
    await runtime.send(athlete, "Hello again")
    await settle(runtime)
    assert [kind for _, kind, _ in _rows(athlete)] == ["athlete", "clock", "note", "athlete", "clock", "reply"]
    assert [m["role"] for m in fake.requests[-1]["messages"]] == ["user", "system", "assistant", "user", "system"]


async def test_a_refused_full_request_is_sent_again_in_the_plain_form(athlete, fake, make_runtime):
    fake.add(status_error(400), text("Fine."))
    runtime = make_runtime()
    await runtime.send(athlete, "Hi")
    await settle(runtime)
    plain = fake.requests[1]
    assert tuple(plain["betas"]) == PLAIN_BETAS and "fallbacks" not in plain
    assert plain["thinking"] == {"type": "adaptive"}
    assert runtime.form == PLAIN and _turns(athlete) == [("done", None)]


async def test_at_the_cap_a_new_message_is_refused(athlete, fake, make_runtime):
    # 10,000 tokens written to the 1-hour cache cost 0.08 USD at Opus 5.5's 8 USD a million.
    fake.add(text("A solid week.", usage={"input_tokens": 10, "cache_creation_input_tokens": 10_000,
                                          "output_tokens": 10}))
    runtime = make_runtime(coach_monthly_cap_usd=0.05)
    await runtime.send(athlete, "How was my week?")
    await settle(runtime)
    with pytest.raises(ChatRefused) as refused:
        await runtime.send(athlete, "And tomorrow?")
    assert (refused.value.code, refused.value.status) == ("COACH_CAP_REACHED", 429)


async def test_a_message_of_25000_characters_is_taken_and_one_more_is_refused(athlete, fake, make_runtime):
    assert MAX_TEXT == 25_000  # the owner's limit (12-20); the composer's is the same (coachStore.svelte.js)
    fake.add(text("Read it all."))
    runtime = make_runtime()
    sent = await runtime.send(athlete, "x" * MAX_TEXT)
    assert sent["turn"]["status"] == "queued"
    await settle(runtime)


async def test_an_empty_or_too_long_message_is_refused(athlete, make_runtime):
    runtime = make_runtime()
    for body, code in (("  ", "EMPTY_MESSAGE"), ("x" * (MAX_TEXT + 1), "MESSAGE_TOO_LONG")):
        with pytest.raises(ChatRefused) as refused:
            await runtime.send(athlete, body)
        assert refused.value.code == code
