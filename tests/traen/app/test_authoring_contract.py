"""The served authoring contract after the MCP pivot (WP3b).

``read_authoring_contract`` serves the one document traen still serves: the session
contract ``put_sessions`` enforces, the plan items' formats (``test_plan_items_contract.py``), the
draft ``plan_audit`` and ``training_forecast`` read, the strength-set format ``log_activity``
takes. It carries no coaching doctrine (the safety and referral line was removed on 2026-10-18),
and names no tool ``/mcp`` does not publish, in any form.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from scripts.harness import served_text
from traen.app import tools
from traen.app.mcp.toolspec import description_for, schema_for
from traen.db.tenancy import provision_user, use_subject

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "docs" / "mcp" / "authoring-contract.md"


def _flat(text: str) -> str:
    return " ".join(text.split())


def _section(text: str, heading: str) -> str:
    return text.split(f"\n{heading}\n", 1)[1].split("\n## ", 1)[0]


def test_the_tool_serves_the_contract_and_says_what_it_carries():
    provision_user("github|alice")
    with use_subject("github|alice"):
        served = tools.read_authoring_contract()["text"]
    assert served == CONTRACT.read_text(encoding="utf-8")
    description = description_for(tools.read_authoring_contract)
    assert len(description) <= 400
    for carried in ("put_sessions", "put_plan_items", "plan_audit", "log_activity"):
        assert carried in description
    assert len(description) + len(str(schema_for(tools.read_authoring_contract))) <= 1_000


def test_the_contract_carries_no_coaching_doctrine():
    """The owner removed the safety and referral section on 2026-10-18; the harness guards
    only the contract's own rule in it."""
    text = CONTRACT.read_text(encoding="utf-8")
    assert "## Where coaching stops" not in text
    assert served_text.MUST_SURVIVE_PHRASES["docs/mcp/authoring-contract.md"] == [
        "STRUCTURE_IN_PROSE", "structured field",
    ]
    assert served_text.check_prompt_phrases().ok


def test_the_contract_names_no_tool_mcp_does_not_publish():
    """The WP0 review found twelve unpublished tools named in plain text; the call form was
    guarded, the bare name was not. Every tool name traen has ever registered — published,
    optional, dropped or merged away — is checked as a whole word."""
    from tests.traen.app.tool_sets import DROPPED_TOOLS, MERGED_AWAY

    published = {name for name, _ in tools.iter_tools()}
    known = {
        name for name, value in vars(tools).items()
        if callable(value) and getattr(value, "__module__", "").startswith("traen.app.tools.")
    } | {name for name, _ in tools.iter_optional_tools()} | DROPPED_TOOLS | MERGED_AWAY
    text = CONTRACT.read_text(encoding="utf-8")
    named = {name for name in known if re.search(rf"(?<![\w.]){re.escape(name)}(?![\w])", text)}
    assert named <= published, sorted(named - published)
    for gone in ("set_macro", "put_week", "put_session", "plan_validate", "put_wiki_page", "record_injury",
                 "plan_macro", "session_brief", "plan_compare", "open_decision", "standing_commitments"):
        assert not re.search(rf"\b{gone}\b", text), gone


@pytest.mark.parametrize("left", [
    "## Week file", "## Authoring from a brief", "## Macro", "## Wiki pages", "key_session: threshold run",
    "FUELLING_UNDECLARED", "several routines", "readiness_rules",
])
def test_the_week_season_plan_and_wiki_contract_left(left):
    assert left not in CONTRACT.read_text(encoding="utf-8")


def test_the_contract_documents_put_sessions_the_draft_and_the_strength_sets():
    text = CONTRACT.read_text(encoding="utf-8")
    writing = _flat(_section(text, "## Writing: `put_sessions`"))
    for fact in ("ONE transaction", "base_revision", '"new"', "Nothing is removed unless named",
                 "A new `day` moves a session", "dated before today or already done", "allow_duplicate",
                 "effective_intensity", "key_session", "restores a removed session, at the end of its week"):
        assert fact in writing, fact
    # A done session's place is no part of its activity's link (2026-11): nothing refuses a write
    # for moving it, so the contract names no such refusal.
    assert "done session comes after it" not in writing and "place in its week is part" not in writing
    draft = _flat(_section(text, "## Checking a change first: the draft"))
    assert "plan_audit(draft=" in draft and "training_forecast(draft=" in draft and "remove" in draft
    # The duplicate guard reads a draft as it reads a write, and the audit's blockers are
    # not the write's every refusal (the WP3b review, F1 and F4).
    assert "with the same content it is that session, counted once" in draft
    assert "and a change to a past or done session; the write's refusal text is the authority" in draft
    assert "a done session's place" not in draft
    sets =_flat(_section(text, "## Strength sets: `log_activity`'s `strength_sets`"))
    for field in ("block_index", "item_index", "set_index", "load_semantics", "as_prescribed", "actual_effort"):
        assert field in sets
    # The envelope dates a session; a weekday names no day without a week.
    envelope = _section(text, "## Session envelope (every sport)")
    assert "day: '2026-10-20'" in envelope and "mon..sun" not in envelope


def test_the_draft_section_names_the_write_only_refusals_and_defers_to_the_write():
    """`put_sessions` refuses a key-session link the session did not carry (`traen/coach/write/put.py`),
    and the draft does not report it; the list of write-only refusals names it and claims no
    completeness: the write's refusal text is the authority (WP42, F49). Two id-less items of one
    call with one date, sport and title the draft reports too (G-9), and the section says so."""
    draft = _flat(_section(CONTRACT.read_text(encoding="utf-8"), "## Checking a change first: the draft"))
    for refusal in ("the tokens", "a `general_info.key_session` link the session did not carry",
                    "a change to a past or done session"):
        assert refusal in draft, refusal
    assert "and a new item repeating an earlier one's date, sport and title)" in draft
    assert "two new items in one call" not in draft
    assert "the write's refusal text is the authority" in draft
    assert "are the write's alone" not in draft


def test_the_served_strength_set_example_is_what_log_activity_accepts():
    """The example is what an agent copies: it parses as the JSON `log_activity` takes and
    validates as the log's `strength_sets` (`StrengthSetActual`, unique coordinates)."""
    import json

    from traen.schemas.manual_activity import ManualActivityLog

    sets = _section(CONTRACT.read_text(encoding="utf-8"), "## Strength sets: `log_activity`'s `strength_sets`")
    (example,) = re.findall(r"```json\n(.*?)```", sets, flags=re.DOTALL)
    log = ManualActivityLog.model_validate({
        "sport": "strength", "title": "Lower strength", "date": "2026-10-14", "duration_minutes": 45,
        "strength_sets": json.loads(example), "source": "mcp",
    })
    (first,) = log.strength_sets
    assert (first.block_index, first.item_index, first.set_index, first.status) == (0, 0, 1, "done")


def test_the_contract_stays_near_the_session_contract():
    """About 16k for the session contract (the runbook's aim) and the strength-set format:
    bounded so it cannot grow back into the agents' one. The bound fell from 21,000 to
    18,000 when the safety section left the contract (2026-10-18). The bound is the session
    contract's: "Plan items" (package 4) has its own (``test_plan_items_contract.py``)."""
    text = CONTRACT.read_text(encoding="utf-8")
    sessions, items = text.split("\n## Plan items\n", 1)
    assert "\n## " not in items, "Plan items is the last part, so the two bounds cover the document"
    assert len(sessions) <= 18_000
