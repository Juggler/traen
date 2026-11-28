"""The ``prompt-tool-refs`` guard: the text traen serves names only published tools.

Since the MCP pivot traen serves the athlete's own Claude the tool definitions (``tools/list``)
and the authoring contract (``read_authoring_contract``); since WP35 the plugin also ships the
``athlete-notes`` skill and its Project block. The guard reads each against the published
registry: green on what is served, red on a copy that names a
tool ``/mcp`` does not publish — in the call form or by its bare name, unregistered, merged
away, optional, or never a tool at all.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Annotated

import pytest
from pydantic import Field

from scripts.harness import served_text
from traen.app import tools

ROOT = Path(__file__).resolve().parents[3]


def test_the_served_contract_and_the_tool_definitions_name_only_published_tools():
    result = served_text.check_prompt_tool_references()
    assert result.ok, result.detail


def test_a_contract_instructing_an_unpublished_tool_fails_the_build(tmp_path):
    contract = tmp_path / "authoring-contract.md"
    served = (ROOT / served_text.AUTHORING_CONTRACT).read_text(encoding="utf-8")
    contract.write_text(served + "\n\nThen record it with `set_macro(macro_yaml=...)` and `no_such_tool(x)`.\n",
                        encoding="utf-8")
    result = served_text.check_prompt_tool_references(contract)
    assert not result.ok
    assert "calls 'set_macro', which /mcp does not publish" in result.detail
    assert "calls 'no_such_tool', which /mcp does not publish" in result.detail
    # A call is reported once, as a call, not again as a bare name.
    assert "names 'set_macro'" not in result.detail
    # A published tool in the call form is what the contract may name.
    contract.write_text(served + "\n\nThen check it with `plan_audit(...)`.\n", encoding="utf-8")
    assert served_text.check_prompt_tool_references(contract).ok


def test_a_bare_name_of_an_unpublished_tool_fails_the_build(tmp_path):
    """The call form was the only one guarded until WP7; the WP0 review found twelve
    unpublished tools named in plain text. Merged away (with or without an adapter left),
    dropped and optional are all a dead end for the athlete's Claude."""
    contract = tmp_path / "authoring-contract.md"
    served = (ROOT / served_text.AUTHORING_CONTRACT).read_text(encoding="utf-8")
    contract.write_text(
        served + "\n\nWrite the week with put_week, compare it with plan_compare, keep a note with "
        "put_wiki_page and read the past with session_history.\n",
        encoding="utf-8",
    )
    result = served_text.check_prompt_tool_references(contract)
    assert not result.ok
    for name in ("put_week", "plan_compare", "put_wiki_page", "session_history"):
        assert f"names {name!r}, which /mcp does not publish" in result.detail, name
    # A whole word only: a longer identifier or a dotted path is not the tool.
    contract.write_text(served + "\n\nThe put_weekly field, `tools.put_week` and plan_weeks_ago.\n",
                        encoding="utf-8")
    assert served_text.check_prompt_tool_references(contract).ok


def _planted(description: str, parameter: str) -> tuple[str, object]:
    def planted_tool(window=7):
        return {}

    planted_tool.__doc__ = description
    # Real objects, not the strings this module's annotations become: the parameter's
    # description is a closure variable.
    planted_tool.__annotations__ = {"window": Annotated[int, Field(description=parameter)], "return": dict}
    return "planted_tool", planted_tool


def test_a_tool_definition_naming_an_unpublished_tool_fails_the_build():
    """A description or a parameter description is served text too, on every call of
    tools/list; before WP7 nothing guarded it."""
    definitions = [_planted("Read the week; then call plan_compare for the detail.",
                            "Days back, as record_injury takes them.")]
    result = served_text.check_prompt_tool_references(definitions=definitions)
    assert not result.ok
    assert "planted_tool's description names 'plan_compare', which /mcp does not publish" in result.detail
    assert "planted_tool's parameter window names 'record_injury', which /mcp does not publish" in result.detail
    # Naming published tools, and its own name, is what a definition may do.
    definitions = [_planted("Read it with week_review, then planted_tool again.", "Days back; see thresholds.")]
    assert served_text.check_prompt_tool_references(definitions=definitions).ok


def test_the_skill_and_its_block_naming_an_unpublished_tool_fail_the_build(tmp_path):
    """The plugin's skill is served text too: its body loads on a match, and the Project block
    beside it becomes the athlete's own Project instructions (WP35). Each file is read alone."""
    skills = tmp_path / "skills"
    shutil.copytree(ROOT / served_text.SKILLS_DIR, skills)
    skill = skills / "athlete-notes" / "SKILL.md"
    block = skills / "athlete-notes" / "assets" / "project-instructions.md"
    shipped_skill, shipped_block = skill.read_text(encoding="utf-8"), block.read_text(encoding="utf-8")
    assert served_text.check_prompt_tool_references(skills=skills).ok
    skill.write_text(shipped_skill + "\nRecord it with put_week, then read benchmarks.\n", encoding="utf-8")
    block.write_text(shipped_block + "Then call `set_macro(x)` and read session_history.\n", encoding="utf-8")
    result = served_text.check_prompt_tool_references(skills=skills)
    assert not result.ok
    for needle in ("athlete-notes/SKILL.md names 'put_week', which /mcp does not publish",
                   "athlete-notes/SKILL.md names 'benchmarks', which /mcp does not publish",
                   "athlete-notes/assets/project-instructions.md calls 'set_macro', which /mcp does not publish",
                   "athlete-notes/assets/project-instructions.md names 'session_history', which /mcp does not publish"):
        assert needle in result.detail, needle
    # The block alone is enough to fail: it is read even when the skill is clean.
    skill.write_text(shipped_skill, encoding="utf-8")
    block.write_text(shipped_block + "Then read plan_compare.\n", encoding="utf-8")
    result = served_text.check_prompt_tool_references(skills=skills)
    assert not result.ok and "project-instructions.md names 'plan_compare'" in result.detail
    assert "SKILL.md" not in result.detail


def test_the_served_text_is_held_to_the_banned_phrases_too():
    """The thinking-suppression and self-verification wording is kept out of every text traen
    serves (the WP3b review's seam), which is the text this check names tools in."""
    assert served_text.check_banned_prompt_phrases().ok


@pytest.mark.parametrize("rel, plant", [
    (served_text.AUTHORING_CONTRACT, "\nThen double\ncheck the week.\n"),
    (f"{served_text.SKILLS_DIR}/athlete-notes/SKILL.md", "\nAlways double-check the plan.\n"),
    (f"{served_text.SKILLS_DIR}/athlete-notes/assets/project-instructions.md", "\nAlways double-check the plan.\n"),
])
def test_a_banned_phrase_anywhere_in_the_served_files_fails(scratch_tree, rel, plant):
    """The scan read the contract alone, line by line, so a phrase wrapped across a line break, or
    one in the skill or its Project block, passed (round 2's survey, K-9)."""
    target = scratch_tree / rel
    target.write_text(target.read_text(encoding="utf-8") + plant, encoding="utf-8")
    result = served_text.check_banned_prompt_phrases()
    assert not result.ok and f"{rel}: banned prompt phrase" in result.detail, result.detail


def test_a_banned_phrase_in_a_tool_definition_fails():
    """A description or a parameter description is served on every tools/list (K-9)."""
    definitions = [_planted("Read the week. Verify your\n    work before you answer.", "Days back.")]
    result = served_text.check_banned_prompt_phrases(definitions=definitions)
    assert not result.ok and "planted_tool's description: banned prompt phrase 'verify your work'" in result.detail
    definitions = [_planted("Read the week.", "Days back; don't think about it.")]
    result = served_text.check_banned_prompt_phrases(definitions=definitions)
    assert not result.ok and "planted_tool's parameter window: banned prompt phrase \"don't think\"" in result.detail


def test_the_known_names_cover_every_list_the_registry_holds_and_deleted_adapters():
    known = served_text._known_tool_names()
    assert {name for name, _ in tools.iter_tools()} <= known
    assert {name for name, _ in tools.iter_optional_tools()} <= known
    # Merged away with the adapter deleted: still known through the frozen retired names.
    assert {"plan_compare", "session_recovery", "put_week", "set_macro", "read_skill"} <= known
