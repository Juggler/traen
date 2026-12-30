"""The check of the weekly review (``traen.chat.check``): once a review is answered, the sweep has one fresh reader hold
it to what traen stores, before the compaction that follows it.

A clean check leaves its record alone. What a check finds goes to the coach as one message, answered like the review
itself, and is not checked again. A check that fails leaves the review and the night as they were, with its code. The
reader is sent the review and the ids of what the coach wrote, never the conversation; it has the read tools only, and
its calls are its own in the call record. One check runs however many processes sweep, one whose process went away is
given up, and nothing of the review or a finding reaches a log or the record. Made-up words and numbers only.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
import structlog
from sqlalchemy import func, select, update

from tests.traen.app import plan_tool_calls as plan
from tests.traen.chat.fakes import After, FakeAnthropic, Hold, Reply, settle, status_error, text, tool_call
from tests.traen.chat.fakes import compaction as compaction_reply
from tests.traen.chat.night import epochs, next_monday_night, rows, stamp, switch_on
from tests.traen.plan_items.examples import MINIMAL
from traen.app import tools as app_tools
from traen.chat import check, store
from traen.chat.request import CACHE
from traen.chat.tools import ReadConversation, SearchConversation, read_conversation, search_conversation
from traen.db.coach_chat_models import CoachMessage, CoachThread, CoachTurn
from traen.db.coach_models import PlanRevision
from traen.db.context import use_athlete
from traen.db.cost_models import LLMCostEvent
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.db.tool_call_models import ToolCall
from traen.timezone import athlete_zone, use_athlete_zone, zone_label

pytestmark = [pytest.mark.fail_closed, pytest.mark.anyio]

REVIEW = "Verdict: the week stands. You ran 62 km, and I moved the long run to Saturday."
WRONG_KM = {"kind": "number", "claim": "You ran 62 km", "stored": "58.4 km (week_review, 2026-W51)"}
NOT_MOVED = {"kind": "promise", "claim": "I moved the long run to Saturday",
             "stored": "the long run is on Sunday (plan_week, s_made0up0id)"}
#: The review, its clock line and its answer: how the thread ends when a night leaves the review as it was.
AS_IT_WAS = [("user", "review"), ("system", "clock"), ("assistant", "reply")]
FIVE_MINUTES = dt.timedelta(minutes=5)


def report(checked: int, *findings: dict) -> Reply:
    return text(json.dumps({"checked": checked, "findings": list(findings)}))


def ask(*calls: tuple[str, dict]) -> Reply:
    """A reply that calls these tools at once."""
    return Reply([{"type": "thinking", "thinking": "", "signature": "sig-1"}, *(
        {"type": "tool_use", "id": f"toolu_{i}", "name": name, "input": arguments}
        for i, (name, arguments) in enumerate(calls, 1))], stop_reason="tool_use")


async def _reviewed(athlete, fake, runtime, clock, *answers) -> None:
    """The night up to the review's answer: an earlier message, tonight's compaction, the review, ``answers`` to it."""
    fake.add(text("Answer 1."))
    await runtime.send(athlete, "How was my week?")
    await settle(runtime)
    switch_on(athlete)
    clock["now"] = next_monday_night(clock["now"])
    fake.add(compaction_reply(), *(answers or (text(REVIEW),)))
    await runtime.sweep_once()
    await settle(runtime)
    assert rows(athlete)[-1] == ("assistant", "reply") and epochs(athlete) == ["start", "nightly"]
    await _later(athlete, clock)


async def _later(athlete, clock) -> None:
    stamp(athlete, clock["now"])
    clock["now"] += FIVE_MINUTES


async def _sweep(athlete, runtime, clock) -> None:
    await runtime.sweep_once()
    await settle(runtime)
    await _later(athlete, clock)


def _record(athlete) -> tuple:
    """The review's record: status, code, points, findings."""
    with use_athlete(athlete), open_session() as s:
        return tuple(s.execute(select(CoachTurn.check_status, CoachTurn.check_error, CoachTurn.check_points,
                                      CoachTurn.check_findings)
                               .join(CoachMessage, CoachMessage.turn_id == CoachTurn.id)
                               .where(CoachMessage.kind == "review")).one())


def _set(athlete, model, **values) -> None:
    with use_athlete(athlete), open_session() as s:
        s.execute(update(model).values(**values))


def _calls(athlete) -> list[tuple[str, str, str]]:
    with use_athlete(athlete), open_session() as s:
        return [(c.tool, c.caller, c.outcome)
                for c in s.execute(select(ToolCall).order_by(ToolCall.called_at)).scalars()]


async def _until(met) -> None:
    for _ in range(500):
        if met():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it never came")


# ── the night ─────────────────────────────────────────────────────────────────────────────────────────────────
async def test_a_clean_check_is_recorded_and_the_compaction_follows_it(athlete, fake, make_runtime, clock, pushes):
    runtime = make_runtime()
    await _reviewed(athlete, fake, runtime, clock)
    fake.add(tool_call("sync_status", {}), report(7))
    await _sweep(athlete, runtime, clock)
    assert _record(athlete) == ("clean", None, 7, 0)
    assert rows(athlete)[-3:] == AS_IT_WAS
    assert epochs(athlete) == ["start", "nightly"]  # it waited for the check

    fake.add(compaction_reply("The week was reviewed; it stands."))
    await _sweep(athlete, runtime, clock)
    assert epochs(athlete) == ["start", "nightly", "nightly"]
    asked = len(fake.requests)
    await _sweep(athlete, runtime, clock)
    assert len(fake.requests) == asked  # one check, one compaction, nothing more tonight
    assert len(pushes) == 1  # the athlete's own answer, before the night
    with use_athlete(athlete), open_session() as s:  # the reader's requests are in the ledger the cap counts
        assert s.execute(select(func.count()).where(LLMCostEvent.consumer == "coach:check")).scalar_one() == 2


async def test_findings_go_to_the_coach_once_unpushed_and_the_answer_is_compacted_not_checked(
        athlete, fake, make_runtime, clock, pushes):
    runtime = make_runtime()
    await _reviewed(athlete, fake, runtime, clock)
    fake.add(report(9, WRONG_KM, NOT_MOVED), text("Corrected: 58 km, and the long run is on Saturday now."))
    await _sweep(athlete, runtime, clock)
    assert _record(athlete) == ("found", None, 9, 2)
    assert rows(athlete)[-6:] == [*AS_IT_WAS, ("user", "check"), ("system", "clock"), ("assistant", "reply")]
    *_, told, now = fake.requests[-1]["messages"]
    assert told["content"] == [{"type": "text", "text": check.message(
        [check.Finding(**WRONG_KM), check.Finding(**NOT_MOVED)])}]
    assert now["content"].startswith("Now: Monday ")
    assert len(pushes) == 1  # no push in the night

    page = await runtime.read(athlete)
    assert [(m["role"], bool(m["parts"])) for m in page["messages"]][-4:] == [
        ("review", False), ("coach", True), ("check", False), ("coach", True)]
    with use_athlete(athlete), open_session() as s:
        thread_id = store.thread_of(s).id
        at = s.execute(select(CoachMessage.seq).where(CoachMessage.kind == "check")).scalar_one()
    with use_athlete(athlete):
        shown = read_conversation(thread_id, ReadConversation(message=at, before=0, after=1))["messages"]
        found = search_conversation(thread_id, SearchConversation(query="data and stored plan"))
    assert [m["who"] for m in shown] == ["traen (the check of the weekly review)", "coach"]
    assert found["matched"] == 0  # traen's words, not the athlete's: not searched

    fake.add(compaction_reply())
    await _sweep(athlete, runtime, clock)
    assert epochs(athlete) == ["start", "nightly", "nightly"]
    asked = len(fake.requests)
    await _sweep(athlete, runtime, clock)
    assert len(fake.requests) == asked
    with use_athlete(athlete), open_session() as s:
        assert s.execute(select(func.count()).where(CoachTurn.check_status.is_not(None))).scalar_one() == 1


async def test_what_the_coach_writes_to_answer_the_findings_pushes_nothing(athlete, fake, make_runtime, clock, handed):
    runtime = make_runtime()
    await _reviewed(athlete, fake, runtime, clock)
    assert handed == ["notify_coach_reply"]  # the athlete's own answer, before the night
    fake.add(report(9, NOT_MOVED), tool_call("put_sessions", {}), text("It is on Saturday now."))
    await _sweep(athlete, runtime, clock)
    assert _record(athlete) == ("found", None, 9, 1) and rows(athlete)[-1] == ("assistant", "reply")
    assert handed == ["notify_coach_reply"]


USE = {"type": "tool_use", "id": "toolu_1", "name": "sync_status", "input": {}}
#: Each way a check fails: its code, and what the reader's requests met. A reply with no report is asked for twice.
FAILURES = {
    "overloaded": [status_error(529)],
    "rate_limited": [status_error(429)],
    "refused_request": [status_error(400)],
    "refusal": [Reply([], stop_reason="refusal")],
    "max_tokens": [text('{"checked": 3, "find', stop_reason="max_tokens")],
    "schema_enforcement_failed": [Reply([USE], stop_reason="schema_enforcement_failed")] * 2,
    "empty_reply": [Reply([{"type": "thinking", "thinking": "", "signature": "s"}]), Reply([])],
    "invalid_reply": [text("All of it holds."), report(-1)],
    "internal": [ValueError("made-up tool JSON the SDK could not read")],
    "too_many_requests": [tool_call("sync_status", {})] * 3,
    "time_limit": [Hold()],
    "cap": [],
}


@pytest.mark.parametrize("code", FAILURES)
async def test_a_failed_check_leaves_the_review_as_it_was_and_the_night_goes_on(
        athlete, fake, make_runtime, clock, pushes, monkeypatch, code):
    runtime = make_runtime()
    await _reviewed(athlete, fake, runtime, clock)
    if code == "too_many_requests":
        monkeypatch.setattr(check, "MAX_REQUESTS", 3)
    if code == "time_limit":
        monkeypatch.setattr(check, "TIME_LIMIT", dt.timedelta(seconds=0.2))
    if code == "cap":
        _set(athlete, CoachThread, monthly_cap_usd=0)
    asked = len(fake.requests)
    fake.add(*FAILURES[code])
    await _sweep(athlete, runtime, clock)
    assert _record(athlete) == ("failed", code, None, None)
    assert len(fake.requests) - asked == len(FAILURES[code])
    assert rows(athlete)[-3:] == AS_IT_WAS
    if code == "schema_enforcement_failed":
        assert not _calls(athlete)  # a call in a discarded reply never runs

    fake.add(compaction_reply())
    await _sweep(athlete, runtime, clock)
    assert epochs(athlete) == ["start", "nightly", "nightly"]
    assert _record(athlete) == ("failed", code, None, None)  # no second attempt


async def test_a_reply_without_a_report_is_asked_for_again_word_for_word(athlete, fake, make_runtime, clock):
    runtime = make_runtime()
    await _reviewed(athlete, fake, runtime, clock)
    fake.add(tool_call("sync_status", {}), Reply([], stop_reason="schema_enforcement_failed"), report(3))
    await _sweep(athlete, runtime, clock)
    assert _record(athlete) == ("clean", None, 3, 0)
    assert fake.requests[-1] == fake.requests[-2] != fake.requests[-3]


# ── what the reader is given ──────────────────────────────────────────────────────────────────────────────────
async def test_the_reader_is_sent_the_review_and_nothing_of_the_conversation(athlete, fake, make_runtime, clock):
    runtime = make_runtime()
    await _reviewed(athlete, fake, runtime, clock)
    fake.add(tool_call("sync_status", {}), report(1))
    await _sweep(athlete, runtime, clock)
    first, second = fake.requests[-2:]
    settings = runtime.settings
    tools = first["tools"]
    assert first == {
        "model": settings.coach_model.removeprefix("anthropic:"),
        "max_tokens": settings.coach_max_tokens,
        "system": [{"type": "text", "text": check.SYSTEM, "cache_control": CACHE}],
        "messages": first["messages"],
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": settings.coach_effort, "format": {"type": "json_schema", "schema": check.SCHEMA}},
        "cache_control": CACHE,
        "tools": tools,
    }  # no beta, and no field a beta adds
    (asked,) = first["messages"]
    said = asked["content"][0]["text"]
    now, was = clock["now"] - FIVE_MINUTES, clock["now"] - 2 * FIVE_MINUTES
    assert said == (f"Now: {check._clock(now)} ({zone_label(athlete_zone())}). The review was written "
                    f"{check._clock(was)}.\n\n<review>\n{REVIEW}\n</review>\n\n"
                    "The coach wrote nothing to the plan in the same turn.")
    assert re.match(r"Now: Monday \d{4}-\d\d-\d\d, 03:35 ", said)
    # The athlete's message, the coach's answer to it, the summary, traen's review message: none of it.
    everything = json.dumps([first, second])
    for of_the_chat in ("How was my week?", "Answer 1.", "spring marathon", "Scheduled weekly review"):
        assert of_the_chat not in everything
    # The rounds only append, the reader's reply verbatim, its thinking included.
    assert second["messages"][0] == asked and second["messages"][1] == {
        "role": "assistant", "content": tool_call("sync_status", {}).blocks}
    assert {k: v for k, v in second.items() if k != "messages"} == {k: v for k, v in first.items() if k != "messages"}

    published = dict(app_tools.iter_tools())
    assert [t["name"] for t in tools] == [name for name, fn in published.items()
                                          if app_tools.is_read_only(fn) and name != "read_authoring_contract"]


async def test_a_write_the_reader_names_changes_nothing_and_its_reads_are_its_own(athlete, fake, make_runtime, clock):
    """The coach's last ``plan_brief`` stays the coach's: the brief counts what is new from it."""
    runtime = make_runtime()
    await _reviewed(athlete, fake, runtime, clock, tool_call("plan_brief", {}), text(REVIEW))
    writes = [("put_sessions", {"items": [plan.session_item()], "reason": "made-up"}),
              ("create_check_in", {"prompt": "made-up"}), ("sync_now", {}), ("read_authoring_contract", {}),
              ("search_conversation", {"query": "week"})]
    fake.add(ask(*writes, ("plan_brief", {}), ("sync_status", {}), ("plan_week", {"week": "never"})), report(2))
    await _sweep(athlete, runtime, clock)
    *_, answers = fake.requests[-1]["messages"]
    refused, (brief, sync, week) = answers["content"][:len(writes)], answers["content"][len(writes):]
    assert [(r["tool_use_id"], r["is_error"], r["content"]) for r in refused] == [
        (f"toolu_{i}", True, f"ERROR: there is no tool {name!r} here: you can only read here.")
        for i, (name, _) in enumerate(writes, 1)]
    assert "is_error" not in brief and "is_error" not in sync and week["is_error"]
    assert _calls(athlete) == [("plan_brief", "coach", "ok"), ("plan_brief", "check", "ok"),
                               ("sync_status", "check", "ok"), ("plan_week", "check", "refused")]
    with use_athlete(athlete), open_session() as s:
        assert s.execute(select(func.count()).select_from(PlanRevision)).scalar_one() == 0
    assert _record(athlete) == ("clean", None, 2, 0)


def test_what_a_turn_wrote_is_read_from_its_tools_own_answers():
    """Real writes through the published tools: each id once, as its last write left it, and nothing for a write that
    changed nothing or was refused."""
    plan.provision_two()
    turn: list[CoachMessage] = []

    def write(name: str, arguments: dict) -> dict:
        result = plan.call(name, {"reason": "made-up reason", **arguments})
        call_id = f"toolu_{len(turn)}"
        answer = {"type": "tool_result", "tool_use_id": call_id, "content": result.output}
        turn.append(CoachMessage(kind="reply", content=[
            {"type": "text", "text": "Writing."}, {"type": "tool_use", "id": call_id, "name": name, "input": {}}]))
        turn.append(CoachMessage(kind="results", content=[answer | ({"is_error": True} if result.is_error else {})]))
        return {} if result.is_error else json.loads(result.output)

    def items(*contents: tuple[dict, str]) -> dict:
        return write("put_plan_items", {"items": [plan.item(*c) for c in contents], "brief": plan.brief()})

    first = items((MINIMAL["review"], "new"), (plan.NOTE, "new"), (MINIMAL["fact"], "new"))
    reviewed, note, fact = first["items"]
    items(({**plan.NOTE, "id": note["id"]}, note["base_revision"]))  # unchanged
    closed = items(({**plan.NOTE, "id": note["id"], "status": "closed"}, note["base_revision"]))
    assert [i["status"] for i in closed["items"]] == ["updated"]
    kept, removed = (write("put_sessions", {"items": [plan.session_item(title)], "brief": plan.brief()})["sessions"][0]
                     for title in ("Easy run", "Hills"))
    write("put_sessions", {"remove": [{"session_id": removed["session_id"],
                                       "base_revision": removed["base_revision"]}], "brief": plan.brief()})
    write("put_sessions", {"items": [plan.session_item("Never")], "brief": "stale"})  # refused
    write("plan_history", {"item_id": note["id"]})  # not a write
    assert check.written(turn) == {
        reviewed["id"]: ("review", "created"), note["id"]: ("note", "updated"), fact["id"]: ("fact", "created"),
        kept["session_id"]: (None, "created"), removed["session_id"]: (None, "removed"),
    }
    write("plan_revert", {"item_id": note["id"], "to_revision": 1})
    assert check.written(turn)[note["id"]] == (None, "restored")
    lone = items((plan.NOTE | {"title": "Bottles"}, "new"))
    write("plan_revert", {"write_id": lone["write_id"]})
    write("plan_revert", {"write_id": lone["write_id"]})  # undone already: nothing more
    wrote = check.written(turn)
    assert wrote[lone["items"][0]["id"]] == (None, "withdrawn") and len(wrote) == 6

    at = dt.datetime(2026, 12, 21, 2, 36)
    with use_athlete_zone("Europe/Copenhagen"):
        asked = check.question(REVIEW, {k: wrote[k] for k in (reviewed["id"], note["id"], removed["session_id"])},
                               at=at, now=at.replace(minute=41, tzinfo=dt.timezone.utc))
    assert asked == (
        "Now: Monday 2026-12-21, 03:41 (Europe/Copenhagen). The review was written Monday 2026-12-21, 03:36.\n\n"
        f"<review>\n{REVIEW}\n</review>\n\n"
        "What the coach wrote to the plan in the same turn:\n"
        f"- plan item {reviewed['id']} (review, created)\n- plan item {note['id']} (restored)\n"
        f"- session {removed['session_id']} (removed)\n\n"
        "The plan item of kind review is this review's own record: check it too.")


def test_the_answers_schema_states_what_the_report_holds_it_to():
    def closed(node: dict) -> None:
        assert not {"minimum", "maximum", "minLength", "maxLength", "maxItems", "minItems"} & set(node)
        if node["type"] == "object":
            assert node["additionalProperties"] is False and node["required"] == list(node["properties"])
        for child in [*node.get("properties", {}).values(), *([node["items"]] if "items" in node else [])]:
            closed(child)

    closed(check.SCHEMA)
    finding = check.SCHEMA["properties"]["findings"]["items"]
    assert list(check.SCHEMA["properties"]) == list(check.Report.model_fields)
    assert list(finding["properties"]) == list(check.Finding.model_fields)
    assert finding["properties"]["kind"]["enum"] == ["number", "promise"]
    assert isinstance(check.read_report(_reply({"checked": 0, "findings": [WRONG_KM, NOT_MOVED]})), check.Report)
    for broken in ({"checked": 1}, {"checked": 10_000, "findings": []}, {"checked": 1, "findings": [], "more": 1},
                   {"checked": 1, "findings": [{**WRONG_KM, "kind": "tone"}]},
                   {"checked": 1, "findings": [{**WRONG_KM, "stored": " "}]},
                   {"checked": 1, "findings": [{**WRONG_KM, "stored": "38\x00 km"}]}):  # Postgres can't store a NUL
        assert check.read_report(_reply(broken)) == "invalid_reply"


def _reply(answer: dict):
    """The driver's result for a reply whose last text block is ``answer``."""
    return SimpleNamespace(stop_reason="end_turn", content=[
        {"type": "text", "text": "Let me see."}, {"type": "text", "text": json.dumps(answer)}])


def test_the_coach_is_told_at_most_ten_points_each_on_a_line_of_its_own():
    def lines(n: int, claim: str = "You ran 62 km") -> list[str]:
        return check.message([check.Finding(kind="number", claim=claim, stored="58.4 km")] * n).split("\n")

    one = lines(1)
    assert "1 point did not match what it read, and it can be wrong itself:" in one[0]
    assert one[2:4] == ['1. You wrote: "You ran 62 km"', "   It read: 58.4 km"]
    ten, twelve = lines(10), lines(12)
    assert "10 points did not match" in ten[0] and not any("not listed" in line for line in ten)
    assert "12 points did not match" in twelve[0] and "11. " not in "\n".join(twelve)
    assert twelve[-3:-1] == ["And 2 more, not listed here.", ""] and twelve[-1].startswith("Look each one up. ")
    long = lines(1, "7" * 900)[2]
    assert long.endswith('…"') and len(long) == len('1. You wrote: ""') + check.MAX_CHARS


# ── one check, once ───────────────────────────────────────────────────────────────────────────────────────────
async def test_two_processes_make_one_check(athlete, fake, make_runtime, clock):
    one, two = make_runtime(), make_runtime()
    await _reviewed(athlete, fake, one, clock)
    ready = asyncio.Event()
    fake.add(After(ready, report(4)))
    asked = len(fake.requests)
    await asyncio.gather(one.sweep_once(), two.sweep_once())
    await _until(lambda: len(fake.requests) > asked and len(one._checks) + len(two._checks) == 1)
    await two.sweep_once()  # it is running: neither starts another, nor compacts
    await one.sweep_once()
    assert len(fake.requests) == asked + 1 and epochs(athlete) == ["start", "nightly"]
    ready.set()
    await settle(one)
    await settle(two)
    assert _record(athlete) == ("clean", None, 4, 0)
    with use_athlete(athlete), open_session() as s:
        turn_id = s.execute(select(CoachTurn.id).where(CoachTurn.check_status.is_not(None))).scalar_one()
        assert not check.claim(s, turn_id, now=clock["now"])
        assert not check.settle(s, turn_id, check.Outcome("failed", "internal"))  # nothing left to settle


async def test_a_check_whose_process_went_away_is_given_up_after_its_time(athlete, fake, make_runtime, clock):
    gone, runtime = make_runtime(), make_runtime()
    await _reviewed(athlete, fake, gone, clock)
    asked = len(fake.requests)
    fake.add(After(asyncio.Event(), report(4)))
    await gone.sweep_once()
    await _until(lambda: len(fake.requests) > asked)
    await gone.close()
    started = clock["now"]
    for minutes in (5, 20):  # it may still be running: the compaction waits
        clock["now"] = started + dt.timedelta(minutes=minutes)
        await runtime.sweep_once()
        await settle(runtime)
        assert _record(athlete) == ("running", None, None, None) and len(fake.requests) == asked + 1
    clock["now"] = started + dt.timedelta(minutes=21)
    fake.add(compaction_reply())
    await runtime.sweep_once()
    await settle(runtime)
    assert _record(athlete) == ("failed", "interrupted", None, None)
    assert epochs(athlete) == ["start", "nightly", "nightly"]


async def test_switched_off_the_night_sends_what_it_sent_before(athlete, make_runtime, clock, pushes):
    """The same night on and off: off, every request is the same but the check's own, and no record is kept."""
    sent = {}
    start = clock["now"]
    for on, who in ((True, athlete), (False, provision_user("coach-chat-off@example.com"))):
        clock["now"] = start
        fake = FakeAnthropic()
        runtime = make_runtime(coach_review_check=on)
        runtime.client = fake
        fake.add(text("Answer 1."))
        await runtime.send(who, "How was my week?")
        await settle(runtime)
        _set(who, CoachMessage, created_at=start.replace(tzinfo=None))
        switch_on(who)
        clock["now"] = next_monday_night(start)
        fake.add(compaction_reply(), text(REVIEW), *([report(4)] if on else []), compaction_reply("It stands."))
        for _ in range(4):
            await _sweep(who, runtime, clock)
        assert epochs(who) == ["start", "nightly", "nightly"]
        assert _record(who) == (("clean", None, 4, 0) if on else (None, None, None, None))
        sent[on] = fake.requests
    checks = [r for r in sent[True] if r["system"][0]["text"] == check.SYSTEM]
    assert len(checks) == 1 and [r for r in sent[True] if r not in checks] == sent[False]


# ── what the coach answers, and the athlete who is up ─────────────────────────────────────────────────────────
async def test_an_answer_to_the_check_that_failed_waits_for_retry_and_the_compaction_for_it(
        athlete, fake, make_runtime, clock, pushes):
    """As any failed reply: nothing is summarized over it, and Retry answers what was found with the review at hand."""
    runtime = make_runtime()
    await _reviewed(athlete, fake, runtime, clock)
    fake.add(report(5, WRONG_KM), status_error(529))
    await _sweep(athlete, runtime, clock)
    asked = len(fake.requests)
    await _sweep(athlete, runtime, clock)
    turn = (await runtime.read(athlete))["turn"]
    assert (turn["status"], turn["error"]) == ("failed", "overloaded") and _record(athlete) == ("found", None, 5, 1)
    assert len(fake.requests) == asked and epochs(athlete) == ["start", "nightly"]

    fake.add(text("Corrected."), compaction_reply())
    await runtime.retry(athlete, uuid.UUID(turn["id"]))
    await settle(runtime)
    await _later(athlete, clock)
    await _sweep(athlete, runtime, clock)
    assert rows(athlete)[-3:] == [("user", "check"), ("system", "clock"), ("assistant", "reply")]
    assert epochs(athlete) == ["start", "nightly", "nightly"]


@pytest.mark.parametrize("their_turn", ["running", "done"])
async def test_findings_are_not_sent_once_the_athlete_has_written(
        athlete, fake, make_runtime, clock, pushes, their_turn):
    """Their conversation goes on: a message of traen's would stop it, and the plan a finding quotes may have changed
    on their word since."""
    runtime = make_runtime()
    await _reviewed(athlete, fake, runtime, clock)
    read, answered, asked = asyncio.Event(), asyncio.Event(), len(fake.requests)
    fake.add(After(read, report(5, WRONG_KM)), After(answered, text("Morning.")))
    await runtime.sweep_once()
    await _until(lambda: len(fake.requests) == asked + 1)
    await runtime.send(athlete, "Up early")
    if their_turn == "done":
        answered.set()
        await _until(lambda: not runtime._turns)
    read.set()
    await _until(lambda: not runtime._checks)
    assert _record(athlete) == ("found", "athlete_wrote", 5, 1)
    answered.set()
    await settle(runtime)
    assert rows(athlete)[-3:] == [("user", "athlete"), ("system", "clock"), ("assistant", "reply")]

    asked = len(fake.requests)
    await _later(athlete, clock)
    await _sweep(athlete, runtime, clock)
    assert len(fake.requests) == asked  # they are talking: no compaction after this review, as before


async def test_findings_past_the_cap_keep_their_counts(athlete, fake, make_runtime, clock):
    runtime = make_runtime()
    await _reviewed(athlete, fake, runtime, clock)
    read, asked = asyncio.Event(), len(fake.requests)
    fake.add(After(read, report(5, WRONG_KM, NOT_MOVED)))
    await runtime.sweep_once()
    await _until(lambda: len(fake.requests) == asked + 1)
    _set(athlete, CoachThread, monthly_cap_usd=0)
    read.set()
    await settle(runtime)
    await _later(athlete, clock)
    assert _record(athlete) == ("found", "cap", 5, 2) and rows(athlete)[-3:] == AS_IT_WAS
    fake.add(compaction_reply())
    await _sweep(athlete, runtime, clock)
    assert epochs(athlete) == ["start", "nightly", "nightly"]


# ── what is kept of it ────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(("ends", "answers"), [
    ("found", [report(9, WRONG_KM), text("Corrected.")]),
    ("failed", [text(f"I checked it. {REVIEW}")] * 2),
    ("failed", [ValueError(f"could not read: {REVIEW}")]),
])
async def test_no_word_of_the_review_or_a_finding_is_logged_or_recorded(
        athlete, fake, make_runtime, clock, pushes, ends, answers):
    runtime = make_runtime()
    await _reviewed(athlete, fake, runtime, clock)
    fake.add(*answers)
    with structlog.testing.capture_logs() as logs:
        await _sweep(athlete, runtime, clock)
    (line,) = [entry for entry in logs if entry["event"] == "coach_review_checked"]
    assert line["status"] == ends and set(line) == {"event", "log_level", "status", "code", "points", "findings"}
    with use_athlete(athlete), open_session() as s:
        kept = [tuple(row) for row in s.execute(sa.text("SELECT * FROM coach_turns"))]
        calls = [tuple(row) for row in s.execute(sa.text("SELECT * FROM tool_calls"))]
    for word in ("62 km", "58.4", "long run", "Verdict"):
        assert word not in f"{logs} {kept} {calls}"
