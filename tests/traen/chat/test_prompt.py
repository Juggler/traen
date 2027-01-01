"""The coach's own system prompt (``traen.chat.prompt``): its map names every tool and no other, it keeps the rules that
may not be lost, and a detail it leaves to the authoring contract stands there."""

from __future__ import annotations

import re
import uuid
from pathlib import Path

from tests.traen.chat.conftest import SUBJECT
from traen.chat import prompt
from traen.chat.tools import CoachTools

CONTRACT = Path(__file__).resolve().parents[3] / "docs" / "mcp" / "authoring-contract.md"


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_the_map_names_every_tool_and_only_tools():
    tools = {d["name"] for d in CoachTools(athlete_id=uuid.uuid4(), subject=SUBJECT, thread_id=uuid.uuid4(),
                                           pubmed_url="").definitions()}
    named = set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", prompt.TOOLS)) | {"wellness", "thresholds"}
    assert named == tools
    assert set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", prompt.ROLE + prompt.MEMORY)) - {"lifts_when"} <= tools


def test_the_map_names_every_evidence_theme():
    assert all(re.search(rf"\b{theme}\b", prompt.TOOLS) for theme in prompt.evidence_themes())


def test_what_holds_is_said_before_the_contract_is_opened():
    """What the science review of 2027-01-01 asked to stay in view: a limit past its day holds, and what may end one."""
    text = _flat(prompt.system_prompt(athlete_name="Alex", zone="Europe/Copenhagen"))
    for said in (
        "read plan_brief, athlete_overview and list_interactions together",
        "Without list_interactions, ask what they have reported before you change anything.",
        "You need no permission.",
        "A clinician's limit on training is loosened only on the clinician's word",
        "A rule past its review day still holds: check it against what it rests on",
        "that means the athlete's word, a clinician's word, or its `lifts_when` being met",
        "Before you judge such a goal or close it, read how in read_authoring_contract.",
        "Plan inside them. A limit of theirs closes only what it names; weigh why they set it.",
        "never loosen it yourself",
        "Follow it; where the goal needs otherwise, say why and let them choose. Equipment they have not listed is "
        "unknown, not missing: ask.",
        "Write a rule only for what an injury, an illness or a clinician sets.",
        "is recorded from what the athlete reports**, never from data alone",
        "The athlete's name is Alex. Their time zone is Europe/Copenhagen.",
    ):
        assert said in text, said


def test_the_contract_holds_what_the_prompt_leaves_to_it():
    contract = _flat(CONTRACT.read_text(encoding="utf-8"))
    for said in (
        "about eight weeks for a strength level, four whole weeks for a habit, four to six for a level kept",
        "when two later days, measured as at the start, both lie below it by clearly more than the test's own error "
        "(about one and a half times it)",
        "It says what changes and why, naming the ids it rests on",
        "`missing_report` says what to assume when the athlete has not reported",
        "Reps on longer rests than planned come easier.",
    ):
        assert said in contract, said


def test_the_summary_keeps_what_was_not_stored_and_leaves_the_rest_to_the_card():
    asked = _flat(prompt.SUMMARY_INSTRUCTIONS)
    assert "do not retell what is stored there" in asked and "**Not stored yet**" in asked
    assert "the id of the wake-up" in asked
