"""The brief gate on the two plan writes, and how the recorder keeps its refusals (package 4, A.1 to A.3).

Driven through the handler ``/mcp`` runs, as the athlete's Claude calls it. A write without a brief
is ``NO_BRIEF``; one whose brief is stale, expired, forged or another athlete's is ``STALE_BRIEF``.
Both name ``plan_brief`` as the repair and write nothing. Invented text only.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
from sqlalchemy import update

from tests.traen.app.plan_tool_calls import (
    MARKER,
    NOTE,
    OTHER,
    SUBJECT,
    brief,
    item,
    new_note,
    ok,
    provision_two,
    recorded,
    refused,
    session_item,
    state,
)
from tests.traen.app.tool_sets import CORE_TOOLS
from tests.traen.plan_brief_token import current_brief
from traen.app import tools
from traen.app.mcp.brief_token import MAX_AGE_S
from traen.app.mcp.toolspec import schema_for
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.db.tool_call_models import ToolCall

GATED = ("put_sessions", "put_plan_items")


@pytest.fixture(autouse=True)
def _athletes():
    provision_two()


def _write(name: str) -> dict:
    items = [session_item()] if name == "put_sessions" else [item(NOTE)]
    return {"items": items, "reason": "made-up reason"}


# ── A.1: the published set ───────────────────────────────────────────────────


def test_the_brief_is_the_first_published_tool_and_the_three_are_published():
    names = [name for name, _ in tools.iter_tools()]
    assert names[0] == "plan_brief"
    assert {"plan_items", "put_plan_items"} <= set(names) and len(names) == len(CORE_TOOLS)


def test_no_published_plan_write_is_ungated_but_the_revert():
    """Every published write is one of the two gated ones, or is named here as ungated by decision
    (P4 A.2): a new write lands in neither set until someone decides which."""
    gated = {name for name, fn in tools.iter_tools() if "brief" in schema_for(fn).get("properties", {})}
    assert gated == set(GATED)
    ungated = {"plan_revert", "sync_now", "declare_threshold", "log_activity", "record_session_report",
               "create_check_in", "update_check_in", "answer_check_in",
               "record_estimate",  # an estimate sets nothing in the plan (D318)
               "ask_second_opinion", "second_opinion"}  # a reading of a draft and what became of it: no plan row
    assert {name for name, fn in tools.iter_tools() if not tools.is_read_only(fn)} == gated | ungated


def test_the_briefs_budget_in_the_schema_is_the_builders():
    """The published default and bounds are the brief builder's: the default its most (D200)."""
    from traen.coach.items.brief import DEFAULT_CHARS, MAX_CHARS, MIN_CHARS

    budget = schema_for(dict(tools.iter_tools())["plan_brief"])["properties"]["max_chars"]
    assert (budget["default"], budget["minimum"], budget["maximum"]) == (DEFAULT_CHARS, MIN_CHARS, MAX_CHARS)
    assert DEFAULT_CHARS == MAX_CHARS == 24_000 and str(DEFAULT_CHARS) in budget["description"]


@pytest.mark.parametrize("name", GATED)
def test_brief_is_optional_in_the_schema_and_says_it_is_required(name):
    schema = schema_for(dict(tools.iter_tools())[name])
    assert "brief" not in schema["required"]
    assert schema["properties"]["brief"]["description"].startswith("Required:")


# ── A.2 and A.3: the gate and its record ─────────────────────────────────────


@pytest.mark.parametrize("name", GATED)
@pytest.mark.parametrize("sent", [{}, {"brief": None}, {"brief": ""}, {"brief": "   "}],
                         ids=["absent", "null", "empty", "blank"])
def test_a_write_without_a_brief_is_no_brief_and_writes_nothing(name, sent):
    before = state()
    text = refused(name, {**_write(name), **sent})
    assert text.startswith("ERROR: NO_BRIEF: ") and "plan_brief()" in text and text.endswith("Nothing was written.")
    assert state() == before
    assert [(row.outcome, row.refusal_code) for row in recorded(name)] == [("refused_no_brief", "NO_BRIEF")]


@pytest.mark.parametrize("name", GATED)
def test_another_athletes_token_reads_as_a_forged_one_and_writes_nothing(name):
    """``STALE_BRIEF`` for both, in the same words: the refusal never says a token is someone's."""
    theirs = brief(OTHER)
    before, their_state = state(), state(OTHER)
    foreign = refused(name, {**_write(name), "brief": theirs})
    forged = refused(name, {**_write(name), "brief": f"not-a-token-{MARKER}"})
    assert foreign == forged
    assert foreign.startswith("ERROR: STALE_BRIEF: ") and "plan_brief()" in foreign
    assert foreign.endswith("Nothing was written.") and theirs not in foreign and MARKER not in forged
    assert (state(), state(OTHER)) == (before, their_state)
    assert [(row.outcome, row.refusal_code) for row in recorded(name)] == [("refused_stale_brief", "STALE_BRIEF")] * 2
    assert recorded(name, OTHER) == []


@pytest.mark.parametrize("name", GATED)
def test_a_token_older_than_a_day_is_stale(name):
    then = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=MAX_AGE_S + 120)
    with time_machine.travel(then, tick=False):
        old = current_brief(SUBJECT)
    before = state()
    text = refused(name, {**_write(name), "brief": old})
    assert text.startswith("ERROR: STALE_BRIEF: ") and "24 hours" in text and "plan_brief()" in text
    assert state() == before
    assert [(row.outcome, row.refusal_code) for row in recorded(name)] == [("refused_stale_brief", "STALE_BRIEF")]


@pytest.mark.parametrize("name", GATED)
def test_an_item_write_makes_an_earlier_token_stale(name):
    token = brief()
    new_note("Written after the brief")
    before = state()
    text = refused(name, {**_write(name), "brief": token})
    assert text.startswith("ERROR: STALE_BRIEF: ") and "plan_brief()" in text
    assert state() == before
    assert (recorded(name)[-1].outcome, recorded(name)[-1].refusal_code) == ("refused_stale_brief", "STALE_BRIEF")


def test_an_item_undo_makes_an_earlier_token_stale():
    _id, _token, write = new_note()
    token = brief()
    ok("plan_revert", {"write_id": write, "reason": "not that"})
    assert refused("put_sessions", {**_write("put_sessions"), "brief": token}).startswith("ERROR: STALE_BRIEF")


def test_a_session_write_leaves_the_token_good_for_both_writes():
    token = brief()
    for title in ("Easy run", "Second run"):
        assert ok("put_sessions", {"items": [session_item(title)], "brief": token, "reason": "made up"})["changed"]
    out = ok("put_plan_items", {"items": [item(NOTE)], "brief": token, "reason": "made up"})
    assert out["write_id"]
    # and the token the item write hands back opens the session write
    assert ok("put_sessions", {"items": [session_item("Third run")], "brief": out["brief_token"],
                               "reason": "made up"})["changed"]


def test_the_gate_answers_before_the_writes_own_checks():
    text = refused("put_sessions", {"items": [{"session_yaml": "not: a session", "base_revision": "new"}],
                                    "reason": "made up"})
    assert text.startswith("ERROR: NO_BRIEF: ")
    text = refused("put_plan_items", {"items": [{"item_yaml": "not: an item", "base_revision": "new"}],
                                      "reason": "made up"})
    assert text.startswith("ERROR: NO_BRIEF: ")


def test_another_refusal_is_recorded_as_a_plain_refusal():
    text = refused("put_plan_items", {"items": [item({"kind": "note"})], "brief": brief(), "reason": "made up"})
    assert text.startswith("ERROR: FORMAT: ")
    assert [(row.outcome, row.refusal_code) for row in recorded("put_plan_items")] == [("refused", "FORMAT")]


def test_plan_revert_needs_no_brief():
    note, _token, write = new_note()
    assert ok("plan_revert", {"write_id": write, "reason": "made up"})["changed"] is True
    assert ok("plan_revert", {"item_id": note, "to_revision": 1, "reason": "made up"})["changed"] is True


def test_the_previous_brief_is_the_last_one_that_was_answered():
    """A refused ``plan_brief`` call was never read, so it is not "the previous call"."""
    brief()
    new_note("Written after the first brief")
    # new_note read a brief of its own: age every record, so the refused call below is the newest.
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        s.execute(update(ToolCall).values(called_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=1)))
    refused("plan_brief", {"max_chars": 1})
    assert "plan writes since: 1" in ok("plan_brief", {})["brief"]


@pytest.mark.parametrize("name", GATED)
def test_no_brief_tells_an_old_chat_to_restart(name):
    """A chat opened before the release has no plan_brief to call."""
    text = refused(name, _write(name))
    assert "A chat without plan_brief must be restarted" in text


def test_a_write_that_changed_nothing_hands_out_no_token():
    """Else a token lives on past its day with no brief read (security L2)."""
    first = ok("put_plan_items", {"items": [item(NOTE)], "brief": brief(), "reason": "made up"})
    assert first["brief_token"]
    token = brief()
    again = ok("put_plan_items", {"items": [item(NOTE)], "brief": token, "reason": "made up"})
    assert again["write_id"] is None and [i["status"] for i in again["items"]] == ["existing"]
    assert "brief_token" not in again
    # The one sent is still good: nothing moved.
    assert ok("put_sessions", {**_write("put_sessions"), "brief": token})["changed"]


def test_a_write_that_only_confirms_hands_out_a_token():
    note, _token, _write_id = new_note()
    out = ok("put_plan_items", {"items": [], "confirm": [note], "brief": brief(), "reason": "made up"})
    assert out["write_id"] and out["brief_token"]


@pytest.mark.parametrize("name", ["put_sessions", "plan_revert"])
def test_a_pushed_reason_says_cite_ids_and_never_quote_an_item(name):
    said = schema_for(dict(tools.iter_tools())[name])["properties"]["reason"]["description"].lower()
    assert "cite" in said and "never quote an item" in said
