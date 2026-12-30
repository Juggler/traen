"""A second opinion from the coach's side: asking, waiting, reading and answering through the two published tools, the
limits, and the runner that reads the queued row to an end whatever happens to its process.

Nothing the coach, the athlete or the reader wrote reaches a log or the call record. Invented words only.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import threading
import time

import pytest
import structlog
from sqlalchemy import func, select, update

from tests.traen.chat.fakes import After, FakeAnthropic, Hold, status_error
from tests.traen.opinion.scripted import CHOICE, DRAFT, POINT, REASONS, TOLD, answer, asked, three_steps
from traen.app import tools as app_tools
from traen.app.mcp.toolspec import build_specs
from traen.app.surface import given_up, use_given_up, use_tool_caller
from traen.chat import store as chat_store
from traen.coach.items import brief as brief_module
from traen.config import get_settings
from traen.db.coach_chat_models import CoachThread
from traen.db.context import use_athlete
from traen.db.cost_models import LLMCostEvent
from traen.db.second_opinion_models import SecondOpinion
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.db.tool_call_models import ToolCall
from traen.opinion import runner as runner_module
from traen.opinion import store
from traen.opinion.runner import OpinionRunner
from traen.plan import opinions
from traen.refusal import CodedRefused
from traen.timezone import athlete_today

pytestmark = [pytest.mark.fail_closed, pytest.mark.anyio]

SUBJECT = "second-opinion@example.com"
WORDS = ("DRAFTWORD", "REASONWORD", "TOLDWORD", "VIEWWORD", "POINTWORD", "WATCHWORD", "WHYWORD")


@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


@pytest.fixture(autouse=True)
def _open(monkeypatch):
    """No test waits two seconds for a look, and none leaves the process closing or a runner told."""
    monkeypatch.setattr(store, "LOOK_EVERY_S", 0.02)
    store.CLOSING.clear()
    yield
    store.CLOSING.clear()
    store.tell(None)


def _runner(*script) -> tuple[OpinionRunner, FakeAnthropic]:
    fake = FakeAnthropic(list(script))
    return OpinionRunner(settings=get_settings().model_copy(update={"coach_sweep": True}), client=fake), fake


async def _swept(*script) -> FakeAnthropic:
    """One sweep of a process with no other work, to the end of what it started."""
    runner, fake = _runner(*script)
    await runner.sweep_once()
    await asyncio.gather(*runner._tasks.values(), return_exceptions=True)
    return fake


def _question(**over) -> dict:
    return asked(**over).model_dump()


def _call(fn, /, *args, caller: str = "coach", **kw):
    with use_subject(SUBJECT), use_tool_caller(caller):
        return fn(*args, **kw)


def _ask(caller: str = "coach", **over) -> dict:
    return _call(app_tools.ask_second_opinion, caller=caller, **_question(**over))


def _read(opinion_id: str | None = None, *, caller: str = "none", **kw) -> dict:
    """The opinion as it stands: a caller with no wait of its own does not wait."""
    return _call(app_tools.second_opinion, opinion_id, caller=caller, **kw)


def _row(athlete, opinion_id: str) -> SecondOpinion:
    with use_athlete(athlete), open_session() as s:
        row = s.get(SecondOpinion, opinion_id)
        s.expunge(row)
        return row


def _set(athlete, opinion_id: str, **values) -> None:
    with use_athlete(athlete), open_session() as s:
        s.execute(update(SecondOpinion).where(SecondOpinion.id == opinion_id).values(**values))


def _age(athlete, opinion_id: str, days: float) -> None:
    _set(athlete, opinion_id, created_at=func.now() - dt.timedelta(days=days))


# ── Asked, read, answered ────────────────────────────────────────────────────


async def test_a_coach_asks_reads_and_answers(athlete):
    held = _ask()
    assert held["status"] == "queued" and _row(athlete, held["id"]).caller == "coach"
    await _swept(*three_steps({**POINT, "watch_by": "2031-01-01"}, CHOICE))
    said = _read()
    assert (said["id"], said["status"]) == (held["id"], "done")
    assert [(p["n"], p["weight"], p["about"]) for p in said["points"]] == [
        (1, "material", POINT["about"]), (2, "choice", CHOICE["about"])]
    assert said["own_view_before_the_draft"]["aim"] == "Build the bike." and "withdrawn" not in said
    answered = _read(held["id"], answers=[
        {"point": 1, "did": "kept", "why": "WHYWORD It ended."}, {"point": 2, "did": "changed", "why": "Better."}])
    assert [p["answer"]["did"] for p in answered["points"]] == ["kept", "changed"]
    row = _row(athlete, held["id"])
    assert (row.material, row.choices, row.withdrawn, row.changed, row.partly, row.kept) == (1, 1, 0, 1, 0, 1)
    assert row.model == get_settings().coach_model and row.finished_at is not None


async def test_a_later_answer_counts_and_the_earlier_one_stays(athlete):
    held = _ask()
    await _swept(*three_steps(POINT))
    first = {"point": 1, "did": "kept", "why": "It stands."}
    for one in (first, first, {"point": 1, "did": "partly", "why": "Moved one run."}):
        _read(held["id"], answers=[one])
    row = _row(athlete, held["id"])
    assert [(a["did"], a["by"]) for a in row.answers] == [("kept", "none"), ("partly", "none")]
    assert (row.changed, row.partly, row.kept) == (0, 1, 0)


@pytest.mark.parametrize(("steps", "code"), [(None, "OPINION_NOT_READ"), (three_steps(POINT), "UNKNOWN_POINT")])
async def test_an_answer_to_nothing_is_refused_and_records_nothing(athlete, steps, code):
    held = _ask()
    if steps:
        await _swept(*steps)
    with pytest.raises(CodedRefused) as refused:
        _read(held["id"], answers=[{"point": 1, "did": "kept", "why": "x"}, {"point": 4, "did": "kept", "why": "x"}])
    assert refused.value.code == code and _row(athlete, held["id"]).answers == []


async def test_a_point_the_reasons_settled_is_shown_apart_and_takes_no_answer(athlete):
    held = _ask()
    await _swept(*three_steps(POINT, withdrawn=({"point": 1, "gives": "fact", "what": "The rule ended"},)))
    said = _read()
    assert said["points"] == [] and said["withdrawn"] == [
        {"n": 1, "about": POINT["about"], "because": "fact: The rule ended"}]
    with pytest.raises(CodedRefused, match="no open point 1"):
        _read(held["id"], answers=[{"point": 1, "did": "kept", "why": "x"}])


def test_none_asked_for_and_an_unknown_id_say_so(athlete):
    for opinion_id in (None, "o_0"):
        with pytest.raises(CodedRefused) as refused:
            _read(opinion_id)
        assert refused.value.code == "UNKNOWN_OPINION"


# ── What it may cost ─────────────────────────────────────────────────────────


async def test_the_same_question_gets_the_opinion_it_has_and_one_that_failed_is_asked_anew(athlete):
    held = _ask()
    assert _ask()["id"] == held["id"]
    await _swept(*three_steps())
    assert _ask() == {"id": held["id"], "status": "done"}
    _set(athlete, held["id"], status="failed", report=None, error="overloaded")
    assert _ask()["id"] != held["id"]


def _code(**over) -> str:
    with pytest.raises(CodedRefused) as refused:
        _ask(**over)
    return refused.value.code


async def test_one_at_a_time_and_three_in_seven_days(athlete):
    first = _ask()
    assert _code(draft="Another") == "OPINION_RUNNING"
    ids = [first["id"]]
    for n in (2, 3):
        _set(athlete, ids[-1], status="failed", error="internal")  # a failed one was paid for too
        ids.append(_ask(draft=f"Draft {n}")["id"])
    _set(athlete, ids[-1], status="failed", error="internal")
    assert _code(draft="Draft 4") == "OPINION_LIMIT"
    _age(athlete, ids[0], 7.01)
    assert _ask(draft="Draft 4")["status"] == "queued"


async def test_two_asked_at_once_make_one(athlete):
    barrier, out = threading.Barrier(2), []

    def one(n: int) -> None:
        barrier.wait()
        try:
            out.append(_ask(draft=f"Draft {n}")["status"])
        except CodedRefused as exc:
            out.append(exc.code)

    threads = [threading.Thread(target=one, args=(n,)) for n in (1, 2)]
    [t.start() for t in threads]
    await asyncio.to_thread(lambda: [t.join() for t in threads])
    assert sorted(out) == ["OPINION_RUNNING", "queued"]


@pytest.mark.parametrize("thread_cap", ["no thread", 1.0, None])
def test_the_months_budget_is_the_coachs(athlete, thread_cap):
    """The chat's cap for a thread; an athlete who only uses their own Claude has a new thread's."""
    default = get_settings().coach_monthly_cap_usd
    spent = 2.0 if thread_cap == 1.0 else default + 1
    with use_athlete(athlete), open_session() as s:
        if thread_cap != "no thread":
            chat_store.locked_thread(s, create=True, cap=thread_cap)
            s.execute(update(CoachThread).values(monthly_cap_usd=thread_cap))
        s.add(LLMCostEvent(id="made-up", occurred_at=dt.datetime.now(dt.timezone.utc).isoformat(), model="m",
                           consumer="coach:opinion", provider="anthropic", cost_usd=spent, cost_source="computed"))
    if thread_cap is None:
        assert _ask()["status"] == "queued"
    else:
        assert _code() == "COACH_CAP_REACHED"


def test_it_can_be_switched_off(athlete, monkeypatch):
    monkeypatch.setattr(store, "get_settings", lambda: get_settings().model_copy(update={"coach_opinion": False}))
    assert _code() == "OPINION_OFF"


def test_dates_that_cannot_be_are_refused(athlete):
    today = dt.date.today()
    assert _code(starts_on=today, ends_on=today - dt.timedelta(days=9)) == "OPINION_DATES"


# ── Read to an end ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(("script", "code"), [
    ([status_error(400)], "refused_request"),
    ([answer(view=None), *[status_error(400)]], "refused_request"),
])
async def test_a_reading_that_fails_says_how_and_is_not_tried_again(athlete, script, code):
    held = _ask()
    fake = await _swept(*script)
    sent = len(fake.requests)
    said = _read()
    assert (said["status"], said["error"]) == ("failed", code) and "points" not in said
    await _swept()
    assert len(fake.requests) == sent and _row(athlete, held["id"]).attempts == 1


async def test_a_crash_is_an_internal_error_with_no_words_in_the_log(athlete, monkeypatch):
    _ask()

    async def crash(*_args, **_kw):
        raise ValueError(DRAFT)

    monkeypatch.setattr(runner_module.reader, "run", crash)
    with structlog.testing.capture_logs() as logs:
        await _swept()
    assert _read()["error"] == "internal"
    assert "ValueError" in str(logs) and "DRAFTWORD" not in str(logs)


async def test_a_reading_ends_at_its_time(athlete, monkeypatch):
    monkeypatch.setattr(runner_module, "TIME_LIMIT", dt.timedelta(seconds=0.2))
    _ask()
    await _swept(Hold())
    assert _read()["error"] == "time_limit"


async def test_a_process_that_goes_down_hands_it_back_and_the_next_starts_it_over(athlete):
    held = _ask()
    runner, fake = _runner(After(asyncio.Event(), answer()))
    await runner.sweep_once()
    while not fake.requests:
        await asyncio.sleep(0.01)
    assert _row(athlete, held["id"]).status == "running"
    await runner.shutdown(timeout=5)
    assert _row(athlete, held["id"]).status == "queued"
    await _swept(*three_steps(POINT))
    assert _read()["status"] == "done"


async def test_a_process_that_died_is_taken_over_when_stale_and_given_up_after_three(athlete):
    held = _ask()
    gone = {"status": "running", "attempts": 1, "claim_token": 1}
    _set(athlete, held["id"], **gone, heartbeat_at=func.now())
    assert (await _swept()).requests == []  # its process still beats
    _set(athlete, held["id"], **{**gone, "attempts": 3}, heartbeat_at=func.now() - dt.timedelta(minutes=5))
    assert (await _swept()).requests == [] and _read()["error"] == "gave_up"


async def test_the_app_starts_a_question_the_moment_it_is_stored(athlete, monkeypatch):
    """And reads on when the coach's turn that asked is stopped: a tool that sees its caller gone gives up a wait."""
    seen: list[bool] = []
    run = runner_module.reader.run

    async def noting(*args, **kw):
        seen.append(given_up())
        return await run(*args, **kw)

    monkeypatch.setattr(runner_module.reader, "run", noting)
    runner, _ = _runner(*three_steps(POINT))
    runner.start()

    def stopped_after_asking() -> dict:
        with use_given_up(lambda: True):
            return _ask()

    try:
        held = await asyncio.to_thread(stopped_after_asking)
        for _ in range(500):
            if _row(athlete, held["id"]).status == "done":
                break
            await asyncio.sleep(0.01)
        assert _row(athlete, held["id"]).status == "done" and seen == [False]
    finally:
        await runner.shutdown(timeout=5)


# ── Waiting ──────────────────────────────────────────────────────────────────


async def test_a_waiting_read_returns_once_it_is_done(athlete):
    held = _ask()
    waiting = asyncio.create_task(asyncio.to_thread(_read, held["id"], caller="coach"))
    await asyncio.sleep(0.1)
    assert not waiting.done()
    await _swept(*three_steps(POINT))
    assert (await asyncio.wait_for(waiting, 5))["status"] == "done"


@pytest.mark.parametrize("ends", ["time", "stop", "shutdown"])
async def test_a_wait_ends_without_the_opinion(athlete, monkeypatch, ends):
    """At ``/mcp``'s limit, at the athlete's Stop in the chat, and when the process goes down."""
    held = _ask()
    monkeypatch.setitem(app_tools.opinions.WAIT_S, "mcp", 0.1 if ends == "time" else 30)
    stopped = threading.Event()

    def read() -> dict:
        with use_given_up(stopped.is_set):
            return _read(held["id"], caller="mcp")

    began = time.monotonic()
    waiting = asyncio.create_task(asyncio.to_thread(read))
    await asyncio.sleep(0.05)
    if ends == "stop":
        stopped.set()
    elif ends == "shutdown":
        OpinionRunner().stop_waiting()
    assert (await asyncio.wait_for(waiting, 5))["status"] == "queued" and time.monotonic() - began < 5


# ── What is kept of it, and who reads it ─────────────────────────────────────


async def test_no_word_reaches_the_call_record_or_a_log(athlete):
    specs = {s.name: s for s in build_specs(SUBJECT, caller="coach", allow={"ask_second_opinion", "second_opinion"})}
    with structlog.testing.capture_logs() as logs:
        asking = await specs["ask_second_opinion"].handler(asked().model_dump(mode="json"))
        assert not asking.is_error, asking.output
        await _swept(*three_steps(POINT))
        read = await specs["second_opinion"].handler(
            {"answers": [{"point": 1, "did": "kept", "why": "WHYWORD"}]})
        assert not read.is_error and "POINTWORD" in read.output
    assert any(e["event"] == "second_opinion_read" for e in logs)
    with use_athlete(athlete), open_session() as s:
        record = str([tuple(r) for r in s.execute(select(ToolCall.__table__)).all()])
        ledger = str([tuple(r) for r in s.execute(select(LLMCostEvent.__table__)).all()])
    assert "ask_second_opinion" in record and "coach:opinion" in ledger
    for word in WORDS:
        assert word not in str(logs) and word not in record and word not in ledger


async def test_status_counts_without_a_word(athlete):
    with use_athlete(athlete), open_session() as s:
        assert store.status_lines(s) == []
    held = _ask()
    await _swept(*three_steps(POINT, CHOICE))
    _read(held["id"], answers=[{"point": 1, "did": "partly", "why": "WHYWORD"}])
    with use_athlete(athlete), open_session() as s:
        head, line = store.status_lines(s)
    assert head.startswith("second opinions: 1, 0.0") and line.endswith(
        "block, asked by coach, done, 1 material, 1 choice, 0 withdrawn; changed 0, partly 1, kept 0, unanswered 1")
    assert not any(word in head + line for word in WORDS)


def _open_matters(athlete, *, on: dt.date | None = None) -> list[str]:
    with use_athlete(athlete), open_session() as s:
        ctx = brief_module._Context(s, on or athlete_today(), lambda *_a, **_k: {})
        return brief_module.opinion_lines(ctx)


async def test_the_brief_keeps_what_the_coach_left_open(athlete):
    by = dt.date.today() + dt.timedelta(days=20)
    held = _ask()
    assert _open_matters(athlete) == []
    await _swept(*three_steps({**POINT, "watch_by": by.isoformat()}, CHOICE))
    returns = "second_opinion(id) returns each whole"
    assert _open_matters(athlete) == [
        f"2 points without an answer, 0 to watch; {returns}",
        f"{held['id']} on the block from {asked().starts_on} · no answer to point 1, 2"]
    _read(held["id"], answers=[{"point": 1, "did": "kept", "why": "x"}, {"point": 2, "did": "changed", "why": "x"}])
    kept = [f"0 points without an answer, 1 to watch; {returns}",
            f"by {by} {held['id']} point 1, kept · watch for: {POINT['watch']}"]
    assert _open_matters(athlete) == _open_matters(athlete, on=by + opinions.WATCH_AFTER) == kept
    assert _open_matters(athlete, on=by + opinions.WATCH_AFTER + dt.timedelta(days=1)) == []


async def test_a_far_end_date_never_breaks_the_brief(athlete):
    """The watch falls back to ``ends_on``, and the last date there is plus a week is no date: the brief would fail."""
    held = _ask(ends_on=dt.date.max.isoformat())
    await _swept(*three_steps({**POINT, "watch_by": ""}))
    _read(held["id"], answers=[{"point": 1, "did": "kept", "why": "x"}])
    assert _open_matters(athlete)[1].startswith(f"by {dt.date.max} {held['id']} point 1, kept")


async def test_an_unanswered_point_is_asked_after_then_only_a_problem_is_watched(athlete):
    by = dt.date.today() + dt.timedelta(days=30)
    held = _ask()
    await _swept(*three_steps({**POINT, "watch_by": by.isoformat()}, {**CHOICE, "watch_by": by.isoformat()}))
    last = athlete_today() + opinions.UNANSWERED_FOR
    assert "no answer to point 1, 2" in _open_matters(athlete, on=last)[1]
    _, *after = _open_matters(athlete, on=last + dt.timedelta(days=1))
    assert after == [f"by {by} {held['id']} point 1, not answered · watch for: {POINT['watch']}"]


@pytest.mark.parametrize(("caller", "told"), [("coach", True), ("mcp", True), ("opinion", False)])
async def test_the_brief_never_tells_the_reader_of_an_earlier_opinion(athlete, caller, told):
    held = _ask()
    await _swept(*three_steps(POINT))
    assert (held["id"] in str(_call(app_tools.plan_brief, caller=caller))) is told


def test_the_words_are_in_the_question():
    assert all(w in DRAFT + REASONS + TOLD for w in WORDS[:3])
