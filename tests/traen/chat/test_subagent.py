"""The coach's subagent (``traen.chat.subagent``): a fresh model that reads, reports and can change nothing.

It is sent the athlete's clock and the coach's brief, never the conversation; it has the tools that read, under a caller
and a cost line of its own; its report is the coach's tool result and what the athlete can open. Stop, the time, the
requests, the context, the month's cap and the runs of one turn each bound it, and before a limit it is asked for what
it has. Made-up words only.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import uuid

import pytest
import structlog
from sqlalchemy import select, update

from tests.traen.chat.conftest import SUBJECT
from tests.traen.chat.fakes import After, FakeAnthropic, Hold, Reply, settle, status_error, text, tool_call
from traen.app import tools as app_tools
from traen.chat import prompt, pubmed, reading, store, subagent
from traen.chat.tools import RunSubagent
from traen.config import get_settings
from traen.db.coach_chat_models import CoachMessage, CoachTurn
from traen.db.context import use_athlete
from traen.db.cost_models import LLMCostEvent
from traen.db.session import open_session
from traen.db.tool_call_models import ToolCall
from traen.refusal import CodedRefused

pytestmark = [pytest.mark.fail_closed, pytest.mark.anyio]

BRIEF = "BRIEFWORD Does heart rate drift less on the long runs since autumn?"
ASKED = {"title": "Drift on long runs", "brief": BRIEF}
REPORT = "REPORTWORD **Less drift.** Five runs, 2026-10-04 to 2026-12-20."
SEARCH = {"name": "pubmed_search_articles", "description": "Search PubMed.",
          "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}}}


def _asks(**over) -> Reply:
    return tool_call("run_subagent", {**ASKED, **over}, call_id="toolu_sub")


def _results(request: dict) -> list[dict]:
    return [b for m in request["messages"] if m["role"] == "user" and isinstance(m["content"], list)
            for b in m["content"] if b["type"] == "tool_result"]


def _runs(athlete, fake, *, stop: asyncio.Event | None = None, **settings) -> subagent.Subagents:
    return subagent.Subagents(athlete_id=athlete, subject=SUBJECT, client=fake, stop=stop or asyncio.Event(),
                              settings=get_settings().model_copy(update=settings))


def _in_days(days: int) -> str:
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=days)).date().isoformat()


async def _until(met) -> None:
    for _ in range(300):
        if met():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it did not come to that within three seconds")


def _calls(athlete) -> list[tuple[str, str, str]]:
    with use_athlete(athlete), open_session() as s:
        return [(c.tool, c.caller, c.outcome)
                for c in s.execute(select(ToolCall).order_by(ToolCall.called_at)).scalars()]


async def test_the_coach_gets_the_report_and_the_athlete_can_open_it(athlete, fake, make_runtime):
    fake.add(_asks(), tool_call("sync_status", {}), text(REPORT), text("Your drift is down."))
    runtime = make_runtime()
    await runtime.send(athlete, "ATHLETEWORD Is my long run getting better?")
    with structlog.testing.capture_logs() as logs:
        await settle(runtime)

    first, opening, reads, answer = fake.requests
    assert BRIEF in opening["messages"][0]["content"][0]["text"] and "Now: " in json.dumps(opening["messages"])
    assert "ATHLETEWORD" not in json.dumps(opening) and opening["system"] != first["system"]
    assert reads["messages"][:1] == opening["messages"]
    (result,) = _results(answer)
    assert result == {"type": "tool_result", "tool_use_id": "toolu_sub", "content": REPORT}
    assert "sync_status" not in json.dumps(answer["messages"])  # what it read stays out of the conversation

    (part, said) = (await runtime.read(athlete))["messages"][1]["parts"]
    assert part == {"type": "tool", "id": "toolu_sub", "name": "run_subagent", "label": "Research: Drift on long runs",
                    "status": "done", "brief": BRIEF, "report": REPORT}
    assert said["text"] == "Your drift is down."
    assert _calls(athlete) == [("sync_status", "subagent", "ok"), ("run_subagent", "coach", "ok")]
    with use_athlete(athlete), open_session() as s:
        spent = s.execute(select(LLMCostEvent.consumer).order_by(LLMCostEvent.occurred_at)).scalars().all()
    assert sorted(spent) == ["coach:subagent", "coach:subagent", "coach:turn", "coach:turn"]
    assert "WORD" not in json.dumps(logs, default=str)


async def test_the_screen_is_told_what_it_looks_into_once_the_call_is_written(athlete, fake, make_runtime):
    fake.add(_asks(), text(REPORT), text("Down."))
    runtime = make_runtime()
    events = []
    told = runtime.hub.publish
    runtime.hub.publish = lambda who, name, data, **kw: (events.append((name, dict(data))), told(who, name, data, **kw))
    await runtime.send(athlete, "Better?")
    await settle(runtime)
    shown = [{k: e.get(k) for k in ("label", "status", "brief", "report")} for name, e in events if name == "tool"]
    named = {"label": "Research: Drift on long runs", "brief": BRIEF}
    assert shown == [{"label": "Research", "status": "running", "brief": None, "report": None},
                     {**named, "status": "running", "report": None}, {**named, "status": "done", "report": REPORT}]


async def test_it_can_read_and_nothing_else(athlete, monkeypatch):
    async def listed(_url, *, client=None):
        return [SEARCH]

    async def answered(_url, name, arguments, *, client=None):
        return f"{name}: {arguments['query']}", False

    monkeypatch.setattr(pubmed, "definitions", listed)
    monkeypatch.setattr(pubmed, "call", answered)
    fake = FakeAnthropic([
        tool_call("put_sessions", {}), tool_call("run_subagent", ASKED), tool_call("ask_second_opinion", {}),
        tool_call("read_training_evidence", {"theme": "taper-racing"}),
        tool_call("read_training_evidence", {"theme": "no such"}),
        tool_call("pubmed_search_articles", {"query": "drift"}), tool_call("pubmed_search_articles", {}), text(REPORT)])
    assert (await _runs(athlete, fake).run(RunSubagent(**ASKED))).text == REPORT

    given = {t["name"] for t in fake.requests[0]["tools"]}
    reads = {name for name, fn in app_tools.iter_tools() if app_tools.is_read_only(fn)}
    assert given == reads - {"read_authoring_contract"} | {"read_training_evidence", "pubmed_search_articles"}
    assert "format" not in fake.requests[0]["output_config"]
    results = _results(fake.requests[-1])
    assert [b.get("is_error", False) for b in results] == [True, True, True, False, True, False, True]
    assert results[3]["content"] == prompt.evidence_text("taper-racing")
    assert results[5]["content"] == "search_articles: drift"
    assert _calls(athlete) == [
        ("read_training_evidence", "subagent", "ok"), ("read_training_evidence", "subagent", "refused"),
        ("pubmed_search_articles", "subagent", "ok"), ("pubmed_search_articles", "subagent", "error")]


async def test_it_is_told_when_pubmed_does_not_answer(athlete):
    fake = FakeAnthropic([text(REPORT)])
    await _runs(athlete, fake).run(RunSubagent(**ASKED))
    assert fake.requests[0]["messages"][0]["content"][0]["text"].endswith(
        "</brief>\n\nPubMed does not answer now, so there are no pubmed tools in this run.")


async def test_a_run_near_its_last_request_is_asked_for_its_report(athlete, monkeypatch):
    monkeypatch.setattr(subagent, "MAX_REQUESTS", 4)
    fake = FakeAnthropic([tool_call("sync_status", {})] * 3 + [text(REPORT)])
    assert (await _runs(athlete, fake).run(RunSubagent(**ASKED))).text == REPORT
    told = [m["content"][-1].get("text") == subagent.LAST_WORDS for m in fake.requests[-1]["messages"][2::2]]
    assert told == [False, True, True]  # with two requests left, and once more with one
    fake = FakeAnthropic([tool_call("sync_status", {})] * 4)
    assert (await _runs(athlete, fake).run(RunSubagent(**ASKED))).text == (
        "ERROR: the subagent ended without a report (too_many_requests).")


@pytest.mark.parametrize("limit", ["time", "context"])
async def test_a_run_near_its_time_or_its_context_is_asked_and_then_ends(athlete, monkeypatch, limit):
    """Whatever it does then, it has two more requests."""
    if limit == "time":
        monkeypatch.setattr(subagent, "REPORT_AFTER", subagent.dt.timedelta(0))
    else:
        monkeypatch.setattr(subagent, "REPORT_AT_TOKENS", 1_000)
    fake = FakeAnthropic([tool_call("sync_status", {})] * 3)
    ended = await _runs(athlete, fake).run(RunSubagent(**ASKED))
    assert ended.is_error and "too_many_requests" in ended.text and len(fake.requests) == 3
    assert fake.requests[1]["messages"][-1]["content"][-1] == {"type": "text", "text": subagent.LAST_WORDS}


async def test_the_time_limit_ends_a_run(athlete, monkeypatch):
    monkeypatch.setattr(subagent, "TIME_LIMIT", subagent.dt.timedelta(milliseconds=50))
    ended = await _runs(athlete, FakeAnthropic([Hold("Half a rep")])).run(RunSubagent(**ASKED))
    assert ended.is_error and "(time_limit)" in ended.text


@pytest.mark.parametrize(("answers", "code"), [
    ((status_error(529),), "overloaded"), ((text("cut", stop_reason="max_tokens"),), "max_tokens"),
    ((text(""), text("")), "empty_reply"), ((text("", stop_reason="refusal"),), "refusal"),
])
async def test_a_run_that_brings_no_report_answers_its_code(athlete, answers, code):
    ended = await _runs(athlete, FakeAnthropic(list(answers))).run(RunSubagent(**ASKED))
    assert ended.is_error and ended.text == f"ERROR: the subagent ended without a report ({code})."


async def test_the_athletes_stop_ends_the_run_and_the_turn(athlete, fake, make_runtime):
    fake.add(_asks(), Hold("Half a rep"))
    runtime = make_runtime()
    sent = await runtime.send(athlete, "Better?")
    await _until(lambda: len(fake.requests) == 2)
    await runtime.stop(athlete, uuid.UUID(sent["turn"]["id"]))
    await settle(runtime)
    shown = await runtime.read(athlete)
    assert shown["turn"]["status"] == "stopped" and len(fake.requests) == 2
    (part,) = shown["messages"][1]["parts"]
    assert part["status"] == "error" and part["brief"] == BRIEF and "report" not in part
    with use_athlete(athlete), open_session() as s:
        (stored,) = s.execute(select(CoachMessage.content).where(CoachMessage.kind == "results")).scalar_one()
    assert "(stopped)" in stored["content"]


async def test_a_restart_while_it_runs_writes_nothing_twice_and_leaves_the_answer_on_the_screen(
        athlete, fake, make_runtime):
    """A reply's results are stored once all its calls have ended, and a turn taken over runs them all again. So the
    subagent runs before the write that stands ahead of it, and the next process shows what was written meanwhile."""
    wake_up = {"note": "Look at the tempo run", "latest": _in_days(3), "athlete_waits": False}
    asks = tool_call("wake_ups", {"set": wake_up}, lead="One moment.")
    fake.add(Reply([*asks.blocks, *(b for b in _asks().blocks if b["type"] == "tool_use")], stop_reason="tool_use"),
             Hold("Half a rep"))
    first = make_runtime()
    await first.send(athlete, "Better?")
    await _until(lambda: len(fake.requests) == 2)
    await first.close()
    assert _calls(athlete) == []  # nothing written yet

    with use_athlete(athlete), open_session() as s:
        s.execute(update(CoachTurn).values(heartbeat_at=dt.datetime(2026, 1, 1)))
    ready = asyncio.Event()
    fake.add(After(ready, text(REPORT)), text("Down."))
    following = make_runtime()
    await following.sweep_once()
    await _until(lambda: len(fake.requests) == 3)
    parts = following.hub.live[athlete].snapshot()["parts"]
    assert [p.get("text") or p["label"] for p in parts] == [
        "One moment.", "Updating follow-ups", "Research: Drift on long runs"]
    ready.set()
    await settle(following)
    assert _calls(athlete) == [("run_subagent", "coach", "ok"), ("wake_ups", "coach", "ok")]
    assert [r["tool_use_id"] for r in _results(fake.requests[-1])] == ["toolu_1", "toolu_sub"]


async def test_a_turn_starts_three_and_a_refused_one_costs_nothing(athlete):
    fake = FakeAnthropic([text(REPORT)] * 3)
    runs = _runs(athlete, fake)
    for _ in range(3):
        await runs.run(RunSubagent(**ASKED))
    with pytest.raises(CodedRefused) as refused:
        await runs.run(RunSubagent(**ASKED))
    assert refused.value.code == "SUBAGENT_LIMIT"
    with pytest.raises(CodedRefused) as refused:
        await _runs(athlete, fake, coach_subagent=False).run(RunSubagent(**ASKED))
    assert refused.value.code == "SUBAGENT_OFF" and len(fake.requests) == 3


async def test_none_starts_at_the_months_cap(athlete):
    with use_athlete(athlete), open_session() as s:
        store.locked_thread(s, create=True, cap=0)
    fake = FakeAnthropic()
    with pytest.raises(CodedRefused) as refused:
        await _runs(athlete, fake).run(RunSubagent(**ASKED))
    assert refused.value.code == "COACH_CAP_REACHED" and fake.requests == []


async def test_a_call_whose_arguments_do_not_validate_starts_nothing(athlete, fake, make_runtime):
    fake.add(tool_call("run_subagent", {"title": "No brief"}), text("Sorry."))
    runtime = make_runtime()
    await runtime.send(athlete, "Better?")
    await settle(runtime)
    part = (await runtime.read(athlete))["messages"][1]["parts"][0]
    assert part == {"type": "tool", "id": "toolu_1", "name": "run_subagent", "label": "Research", "status": "error"}
    assert _calls(athlete) == [("run_subagent", "coach", "refused")]


async def test_a_tool_that_breaks_is_an_error_it_reads_and_quotes_nothing(athlete):
    async def breaks(_arguments):
        raise RuntimeError("SECRETWORD")

    tool = reading.chat_tool(SEARCH, breaks, subject=SUBJECT, caller=subagent.SUBAGENT_CALLER)
    with structlog.testing.capture_logs() as logs:
        result = await tool.handler({"query": "x"})
    assert result.is_error and result.output == "ERROR: pubmed_search_articles failed (RuntimeError)."
    assert "SECRETWORD" not in json.dumps(logs, default=str)
    assert _calls(athlete) == [("pubmed_search_articles", "subagent", "error")]
