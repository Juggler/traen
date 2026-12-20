"""`traen chat status`, `cap` and `review`: one athlete's chat as counts, its monthly cap and its weekly review
switch. None prints a message's words; `cap` and `review` make the thread when there is none, `cap` refuses no
option or both, and a new thread's review is off."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from traen.chat import store
from traen.cli import app
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.session import open_session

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
