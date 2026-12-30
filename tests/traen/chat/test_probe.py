"""``traen chat probe`` sends a check of a weekly review, and a second opinion's first step, as real ones start, so a
shape the API refuses shows before a Monday night does: the same system prompt, tools, schema and settings, over words
of its own. It prints how each request ended and whether the answer was one its reader could use, and stores nothing,
for its own login either."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import func, select

from tests.traen.chat.fakes import FakeAnthropic, compaction, status_error, text, tool_call
from tests.traen.opinion import scripted as opinion
from traen.chat import check, probe
from traen.config import get_settings
from traen.db.context import use_athlete
from traen.db.cost_models import LLMCostEvent
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.db.tool_call_models import ToolCall
from traen.llm.drivers import ChatCallFailed
from traen.opinion import reader

pytestmark = [pytest.mark.fail_closed, pytest.mark.anyio, pytest.mark.usefixtures("no_pubmed")]

EMPTY = '{"checked": 0, "findings": []}'


async def _probe(*answer) -> tuple[list[str], FakeAnthropic]:
    fake = FakeAnthropic([text("Fine."), compaction(), *answer, opinion.answer()])
    return await probe.run(get_settings(), client=fake), fake


async def test_the_probe_sends_the_check_a_real_one_sends_and_stores_nothing():
    athlete = provision_user(probe.PROBE_SUBJECT)
    lines, fake = await _probe(text(EMPTY))
    probed, probed_opinion = fake.requests[-2:]
    fake.add(text(EMPTY))
    await check._read(probe.PROBE_SUBJECT, "A made-up review", settings=get_settings(), client=fake,
                      stop=asyncio.Event())
    real = fake.requests[-1]
    assert probed.keys() == real.keys()  # a beta or any other field either one alone sent would show
    assert {field for field in real if probed[field] != real[field]} == {"messages", "max_tokens"}
    assert probed["max_tokens"] < real["max_tokens"]
    (asked,) = probed["messages"]
    assert asked == {"role": "user", "content": [{"type": "text", "text": probe.PROBE_REVIEW}]}
    fake.add(status_error(400))
    with pytest.raises(ChatCallFailed):
        await reader.run(probe.PROBE_SUBJECT, opinion.asked(), "A made-up decision", settings=get_settings(),
                         client=fake, stop=asyncio.Event())
    real = fake.requests[-1]
    assert probed_opinion.keys() == real.keys()
    assert {field for field in real if probed_opinion[field] != real[field]} == {"messages", "max_tokens"}
    ended = "end_turn; the JSON validated; input 50, cache read 0, cache write 1,000, output 20"
    assert lines[-3:-1] == [f"review check: {ended}", f"second opinion: {ended}"]
    assert "4 priced requests" in lines[-1]
    with use_athlete(athlete), open_session() as s:  # the real check's request alone reached the ledger
        assert s.execute(select(LLMCostEvent.consumer)).scalars().all() == ["coach:check"]
        assert s.execute(select(func.count()).select_from(ToolCall)).scalar_one() == 0


@pytest.mark.parametrize(("answer", "line"), [
    (status_error(400), "review check: failed (refused_request, HTTP 400)"),
    (status_error(529), "review check: failed (overloaded, HTTP 529)"),
    (text("Nothing to check."), "review check: end_turn; no valid JSON; "),
    (tool_call("sync_status", {}), "review check: tool_use; no valid JSON; "),  # it runs no tool
])
async def test_the_probe_says_how_the_checks_request_ended(answer, line):
    lines, fake = await _probe(answer)
    assert lines[-3].startswith(line) and len(fake.requests) == 4
