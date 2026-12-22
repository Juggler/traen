"""`traen chat status`, `cap`, `review` and `reprice`: one athlete's chat as counts, its monthly cap, its weekly
review switch and its ledger rows priced again. None prints a message's words; `cap` and `review` make the thread
when there is none, `cap` refuses no option or both, and a new thread's review is off."""

from __future__ import annotations

import secrets

import pytest
from sqlalchemy import select
from typer.testing import CliRunner

from traen.chat import store
from traen.cli import app
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.cost_models import LLMCostEvent
from traen.db.session import open_session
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
