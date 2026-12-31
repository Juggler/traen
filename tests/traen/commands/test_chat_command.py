"""`traen chat status`, `cap`, `review` and `reprice`: one athlete's chat as counts, its monthly cap, its weekly
review switch and its ledger rows priced again. None prints a message's words; `cap` and `review` make the thread
when there is none, `cap` refuses no option or both, and a new thread's review is off. `status` lists the latest
checks of a weekly review, what each found and what the coach then wrote."""

from __future__ import annotations

import datetime as dt
import secrets

import pytest
from sqlalchemy import select
from typer.testing import CliRunner

from tests.traen.chat.night import checked_review
from traen.chat import store
from traen.cli import app
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.cost_models import LLMCostEvent
from traen.db.session import open_session
from traen.db.tool_call_models import ToolCall
from traen.llm import accounting

runner = CliRunner()
pytestmark = pytest.mark.usefixtures("cli_subject")


def test_status_counts_a_thread_without_its_words():
    assert "thread: none" in runner.invoke(app, ["chat", "status"]).output
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        thread = store.locked_thread(s, create=True, cap=60.0)
        store.append(s, thread, role="user", kind="athlete", content=[{"type": "text", "text": "My knee aches"}],
                     search_text="My knee aches")
    result = runner.invoke(app, ["chat", "status"])
    assert result.exit_code == 0, result.output
    assert "cap 60.00 USD a month" in result.output and "messages: athlete 1" in result.output
    assert "knee" not in result.output


def _call(at: dt.datetime, tool: str, *, caller: str = "coach", outcome: str = "ok") -> None:
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        s.add(ToolCall(tool=tool, caller=caller, outcome=outcome, duration_ms=5, called_at=at))


def test_status_lists_the_latest_eight_review_checks_and_the_writes_that_answered_one():
    """A line each, oldest first. The writes are the coach's own, answered, within the turn that answered the check."""
    mondays = [dt.datetime(2026, 10, 19, 3, 30) + dt.timedelta(weeks=n) for n in range(10)]
    records = [  # the first is the ninth latest, and the fifth was never checked: neither is listed
        ("clean", {"points": 11, "findings": 0}),
        ("clean", {"points": 18, "findings": 0}),
        ("failed", {"error": "overloaded"}),
        ("found", {"points": 24, "findings": 1, "error": "cap"}),
        (None, {}),
        ("found", {"points": 24, "findings": 2, "answer": "done"}),
        ("found", {"points": 9, "findings": 1, "answer": "done"}),
        ("failed", {"error": "interrupted"}),
        ("found", {"points": 30, "findings": 3, "answer": "running"}),
        ("running", {}),
    ]
    for at, (status, record) in zip(mondays, records, strict=True):
        checked_review(DEFAULT_ATHLETE_ID, at, status, **record)
    told = mondays[5] + dt.timedelta(minutes=10)
    for seconds, tool, more in (
        (20, "put_sessions", {}), (40, "sync_now", {}), (60, "put_sessions", {}),
        (50, "put_sessions", {"outcome": "refused"}), (30, "plan_week", {}), (35, "put_sessions", {"caller": "mcp"}),
        (-20, "put_sessions", {}), (301, "put_plan_items", {}),  # before the turn, and after it ended
    ):
        _call(told + dt.timedelta(seconds=seconds), tool, **more)
    _call(mondays[8] + dt.timedelta(minutes=11), "plan_revert")

    result = runner.invoke(app, ["chat", "status"])
    assert result.exit_code == 0, result.output
    assert result.output.splitlines()[-9:] == [
        "review checks, the latest 8:",
        "  2026-10-26: clean, 18 checked, 0 findings",
        "  2026-11-02: failed (overloaded)",
        "  2026-11-09: found, 24 checked, 1 finding (not sent: cap)",
        "  2026-11-23: found, 24 checked, 2 findings; answer done, 3 writes (put_sessions 2, sync_now 1)",
        "  2026-11-30: found, 9 checked, 1 finding; answer done, 0 writes",
        "  2026-12-07: failed (interrupted)",
        "  2026-12-14: found, 30 checked, 3 findings; answer running, 1 write (plan_revert 1)",
        "  2026-12-21: running",
    ]
    assert "knee" not in result.output


def test_status_says_how_often_the_evidence_was_read_and_whether_before_the_plan_changed():
    """A read before the turn's first change counts for the turn; one after it, a refused one, the athlete's own
    Claude's and one before the window do not."""
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    began = [now - dt.timedelta(days=days) for days in (40, 20, 10, 5, 2)]
    for at in began:
        checked_review(DEFAULT_ATHLETE_ID, at, "clean", points=1, findings=0)
    minute = dt.timedelta(minutes=1)
    for at, tool, more in (
        (began[0] + minute, "read_training_evidence", {}), (began[0] + 2 * minute, "put_sessions", {}),
        (began[1] + minute, "read_training_evidence", {}), (began[1] + 2 * minute, "put_sessions", {}),
        (began[2] + minute, "put_plan_items", {}), (began[2] + 2 * minute, "read_training_evidence", {}),
        (began[3] + minute, "read_training_evidence", {"outcome": "refused"}),
        (began[3] + 2 * minute, "plan_revert", {}),
        (began[4] + minute, "read_training_evidence", {}), (began[4] + 2 * minute, "plan_week", {}),
        (began[4] + 2 * minute, "put_sessions", {"caller": "mcp"}),
    ):
        _call(at, tool, **more)
    output = runner.invoke(app, ["chat", "status"]).output
    assert "evidence, the last 28 days: 3 themes read; 1 of the 3 turns that changed the plan read one first" in output


def test_status_says_what_the_subagents_were_used_for_and_what_they_cost():
    """The coach's runs by outcome, and the subagents' own calls by tool; nothing is said where none ran."""
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        store.locked_thread(s, create=True, cap=60.0)
    assert "subagents" not in runner.invoke(app, ["chat", "status"]).output
    now = dt.datetime.now(dt.timezone.utc)
    recent, old = (now.replace(tzinfo=None) - dt.timedelta(days=days) for days in (3, 40))
    for at, tool, more in (
        (recent, "run_subagent", {}), (recent, "run_subagent", {"outcome": "error"}), (old, "run_subagent", {}),
        (recent, "query_training_data", {"caller": "subagent"}), (recent, "query_training_data", {"caller": "coach"}),
        *[(recent, "pubmed_search_articles", {"caller": "subagent"})] * 2,
    ):
        _call(at, tool, **more)
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        s.add_all(LLMCostEvent(id=f"ce_{secrets.token_hex(8)}", consumer=consumer, provider="anthropic",
                               occurred_at=(now - dt.timedelta(days=days)).isoformat(), model="a-made-up-model",
                               cost_usd=cost, cost_source="priced")
                  for days, consumer, cost in ((3, "coach:subagent", 1.25), (3, "coach:turn", 9.0),
                                               (40, "coach:subagent", 5.0)))
    output = runner.invoke(app, ["chat", "status"]).output
    assert ("subagents, the last 28 days: 2 runs (error 1, ok 1), 1.25 USD, the longest 0.0 min\n"
            "  they called: pubmed_search_articles 2, query_training_data 1\n") in output


def test_cap_sets_and_lifts_the_monthly_budget():
    result = runner.invoke(app, ["chat", "cap", "--usd", "25"])
    assert (result.exit_code, result.output.strip()) == (0, "cap: 25.00 USD a month")
    assert runner.invoke(app, ["chat", "cap", "--none"]).output.strip() == "cap: none"
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        assert store.thread_of(s).monthly_cap_usd is None
    assert runner.invoke(app, ["chat", "cap"]).exit_code == 2
    assert runner.invoke(app, ["chat", "cap", "--usd", "5", "--none"]).exit_code == 2


def test_review_switches_the_weekly_review_which_a_new_thread_has_off():
    assert runner.invoke(app, ["chat", "cap", "--usd", "25"]).exit_code == 0
    assert "weekly review off" in runner.invoke(app, ["chat", "status"]).output
    result = runner.invoke(app, ["chat", "review", "--on"])
    assert (result.exit_code, result.output.strip()) == (0, "weekly review: on")
    assert "weekly review on" in runner.invoke(app, ["chat", "status"]).output
    assert runner.invoke(app, ["chat", "review", "--off"]).output.strip() == "weekly review: off"
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        assert store.thread_of(s).weekly_review is False


def _ledger_row(consumer: str, *, tokens: tuple[int, int, int, int], cost: float, detail: dict) -> str:
    row_id = "ce_" + secrets.token_hex(5)
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        s.add(LLMCostEvent(id=row_id, occurred_at="2026-12-21T02:04:00+00:00", consumer=consumer,
                           provider="anthropic", model="claude-opus-5-5", cost_usd=cost, cost_source="computed",
                           input_tokens=tokens[0], output_tokens=tokens[1], cache_read_tokens=tokens[2],
                           cache_write_tokens=tokens[3], detail=detail))
    return row_id


def test_reprice_counts_a_summary_priced_at_nothing_and_corrects_it_with_write():
    """The 12-22 probe: a compaction's tokens were in `iterations` alone, so its row cost nothing. A turn priced
    from its top-level counts is the near miss and stays as it was."""
    zero = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    summary = _ledger_row("coach:compact", tokens=(0, 0, 0, 0), cost=0.0, detail={**zero, "iterations": [
        {"type": "compaction", "input_tokens": 100_000, "output_tokens": 2_000, "cache_read_input_tokens": 0,
         "cache_creation_input_tokens": 0}]})
    turn_usage = {"input_tokens": 10, "output_tokens": 100, "cache_read_input_tokens": 1_000,
                  "cache_creation_input_tokens": 0}
    turn_cost, _, _ = accounting._priced("anthropic", "claude-opus-5-5", input_tokens=10, output_tokens=100,
                                         cache_read_tokens=1_000, cache_write_tokens=0)
    turn = _ledger_row("coach:turn", tokens=(10, 100, 1_000, 0), cost=turn_cost,
                       detail={**turn_usage, "iterations": [{"type": "message", **turn_usage}]})

    dry = runner.invoke(app, ["chat", "reprice"])
    assert dry.exit_code == 0, dry.output
    assert dry.output.strip() == "reprice: 2 coach rows read, 1 differ: 0.00 -> 0.44 USD (dry run)"
    wrote = runner.invoke(app, ["chat", "reprice", "--write"])
    assert wrote.output.strip() == "reprice: 2 coach rows read, 1 differ: 0.00 -> 0.44 USD (written)"
    assert runner.invoke(app, ["chat", "reprice"]).output.strip().startswith("reprice: 2 coach rows read, 0 differ")
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        rows = {r.id: r for r in s.scalars(select(LLMCostEvent))}
    assert (rows[summary].input_tokens, rows[summary].output_tokens, rows[summary].cost_usd) == (100_000, 2_000, 0.44)
    assert rows[turn].input_tokens == 10
