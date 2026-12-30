"""The second opinion's reader (``traen.opinion.reader``): what it is shown at each step, what it can do, and what it is
told a real problem is. The order is the point of it (E-S331): its own view is written before the draft reaches it, and
the points before the reasons do."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import re

import pytest
from sqlalchemy import select

from tests.traen.chat.fakes import FakeAnthropic, status_error, text, tool_call
from tests.traen.opinion.scripted import CHOICE, DRAFT, POINT, REASONS, TOLD, VIEW, answer, asked, three_steps
from traen.app import tools as app_tools
from traen.app.mcp.toolspec import description_for
from traen.chat import prompt
from traen.config import get_settings
from traen.db.context import use_athlete
from traen.db.cost_models import LLMCostEvent
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.db.tool_call_models import ToolCall
from traen.opinion import reader

pytestmark = [pytest.mark.fail_closed, pytest.mark.anyio]

SUBJECT = "second-opinion@example.com"
MARKS = {"draft": "DRAFTWORD", "reasons": "REASONWORD", "told": "TOLDWORD"}


@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


async def _run(fake, question=None, stop=None):
    question = question or asked()
    with use_athlete(provision_user(SUBJECT)):
        opening = reader.first(question, now=dt.datetime.now(dt.timezone.utc))
    return await reader.run(SUBJECT, question, opening, settings=get_settings(), client=fake,
                            stop=stop or asyncio.Event())


def _seen(request: dict) -> dict[str, bool]:
    sent = json.dumps(request["messages"])
    return {name: mark in sent for name, mark in MARKS.items()}


async def test_each_step_shows_one_thing_more_and_every_request_extends_the_last(athlete):
    fake = FakeAnthropic(three_steps(POINT))
    report = await _run(fake)
    first, second, third = fake.requests
    assert _seen(first) == {"draft": False, "reasons": False, "told": True}
    assert _seen(second) == {"draft": True, "reasons": False, "told": True}
    assert _seen(third) == {"draft": True, "reasons": True, "told": True}
    for earlier, later in ((first, second), (second, third)):  # append-only: the cache, and the thinking blocks' check
        assert later["messages"][:len(earlier["messages"])] == earlier["messages"]
        assert {k: earlier[k] for k in earlier if k != "messages"} == {k: later[k] for k in later if k != "messages"}
    assert report.own_view.model_dump() == VIEW and [p.about for p in report.points] == [POINT["about"]]
    assert (report.checked, report.not_verified, report.reasons_read) == (["the load"], ["the pool's hours"], True)


async def test_the_first_step_says_nothing_of_the_draft(athlete):
    fake = FakeAnthropic(three_steps())
    await _run(fake)
    opening = fake.requests[0]["messages"][0]["content"][0]["text"]
    assert "Step 1. The decision is" in opening and "draft" not in opening.lower()


async def test_no_point_ends_it_at_the_second_step(athlete):
    fake = FakeAnthropic([answer(view=VIEW), answer()])
    report = await _run(fake)
    assert report.points == [] and len(fake.requests) == 2 and report.counts() == {
        "material": 0, "choices": 0, "withdrawn": 0}


async def test_the_reasons_settle_a_point_only_with_something_new(athlete):
    settled = {"point": 1, "gives": "fact", "what": "The physio ended the rule"}
    fake = FakeAnthropic(three_steps(POINT, CHOICE, withdrawn=(settled, {"point": 2, "gives": "", "what": ""})))
    report = await _run(fake)
    assert [p.withdrawn_because for p in report.points] == ["fact: The physio ended the rule", None]
    assert report.counts() == {"material": 0, "choices": 1, "withdrawn": 1}


@pytest.mark.parametrize("last", [status_error(400), text("no JSON"), text("cut", stop_reason="max_tokens")])
async def test_a_failure_at_the_reasons_keeps_the_points(athlete, last):
    fake = FakeAnthropic([*three_steps(POINT)[:2], last, last])
    report = await _run(fake)
    assert report.reasons_read is False and [p.stands for p in report.points] == [True]


async def test_the_reader_can_read_and_nothing_else(athlete):
    themes = {"theme": "taper-racing"}
    fake = FakeAnthropic([
        tool_call("put_sessions", {}), tool_call("ask_second_opinion", {}), tool_call("sync_status", {}),
        tool_call("read_training_evidence", themes), tool_call("read_training_evidence", {"theme": "no such"}),
        *three_steps({**POINT, "test": "evidence", "theme": "taper-racing", "grade": "Strong"},
                     {**POINT, "test": "evidence", "theme": "strength", "grade": "Strong"})])
    report = await _run(fake)
    given = {t["name"] for t in fake.requests[0]["tools"]}
    reads = {name for name, fn in app_tools.iter_tools() if app_tools.is_read_only(fn)}
    assert given == reads - {"read_authoring_contract"} | {"read_training_evidence"}
    results = [b for m in fake.requests[5]["messages"] if m["role"] == "user" for b in m["content"]
               if b["type"] == "tool_result"]
    assert [b.get("is_error", False) for b in results] == [True, True, False, False, True]
    assert results[3]["content"] == prompt.evidence_text("taper-racing")
    assert [p.weight for p in report.points] == ["material", "choice"]  # it opened one of the two themes
    with use_athlete(athlete), open_session() as s:
        calls = s.execute(select(ToolCall.tool, ToolCall.caller, ToolCall.outcome).order_by(ToolCall.called_at)).all()
        assert [tuple(c) for c in calls] == [
            ("sync_status", "opinion", "ok"), ("read_training_evidence", "opinion", "ok"),
            ("read_training_evidence", "opinion", "refused")]
        assert set(s.execute(select(LLMCostEvent.consumer)).scalars()) == {"coach:opinion"}


async def test_a_reading_ends_at_its_time_and_at_its_requests(athlete, monkeypatch):
    stop = asyncio.Event()
    stop.set()
    assert await _run(FakeAnthropic(), stop=stop) == "time_limit"
    monkeypatch.setattr(reader, "MAX_REQUESTS", 2)
    assert await _run(FakeAnthropic([tool_call("sync_status", {})] * 3)) == "too_many_requests"


def test_the_rule_grades_findings_as_the_evidence_skill_does():
    """The grades' meanings are read from the skill, so the two cannot come apart; and the one percentage the rule
    names is the one it says is no reason (E-S333: no limit is known)."""
    system = reader.system()
    for grade in ("Strong", "Moderate", "Weak", "Disputed", "Untested"):
        line = next(li for li in prompt.evidence_skill().splitlines() if re.match(rf"\W*{grade}\b", li))
        assert line.strip() in system
    assert re.findall(r"\d+\s*(?:%|percent|per cent)", reader.RULE) == ["10 %"] and "the 10 % rule" in reader.RULE
    assert "is no reason by itself" in reader.RULE


@pytest.mark.parametrize("decision", ["block", "taper", "return"])
def test_every_decision_says_what_to_look_at(decision):
    said = reader.DECISIONS[decision]
    assert said.strip() and said in reader.first(asked(decision=decision), now=dt.datetime.now(dt.timezone.utc))


def test_every_text_says_the_same_of_what_a_return_is():
    """A runner who cycled through three injured weeks lost no training: named as a return in all three texts, or the
    coach asks about a block, where "too little" can be a problem (E-S335, E-S228)."""
    skill = (prompt.EVIDENCE_DIR.parents[1] / "athlete-notes" / "SKILL.md").read_text(encoding="utf-8")
    for said in (reader.DECISIONS["return"], description_for(app_tools.ask_second_opinion), skill):
        words = " ".join(said.split())
        assert "about a week or more" in words and re.search(r"changed by illness or injury|illness or injury that "
                                                             r"changed the plan", words)


def test_the_marks_are_in_the_question():
    assert (MARKS["draft"] in DRAFT, MARKS["reasons"] in REASONS, MARKS["told"] in TOLD) == (True, True, True)
