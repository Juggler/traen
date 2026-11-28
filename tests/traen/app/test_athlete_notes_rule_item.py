"""The skill's rule item carries the owner's two answers of 2026-11-22 (the science post-review's wording)."""

from __future__ import annotations

from pathlib import Path

SKILL = Path(__file__).resolve().parents[3] / "plugins" / "traen" / "skills" / "athlete-notes" / "SKILL.md"


def _rule_item() -> str:
    body = SKILL.read_text(encoding="utf-8")
    return " ".join(body.split("\n4. ", 1)[1].split("\n5. ", 1)[0].split())


def test_a_rule_ends_on_the_athletes_word_except_a_clinicians_limit_on_training():
    item = _rule_item()
    assert "The athlete's word is enough, except that a clinician's limit on what or how much they may train" in item
    assert "relayed, or given ahead as a condition now met" in item
    assert "a clinician's cue or advice is no such limit" in item
    assert "a waived gate is never written as passed" in item
    assert "one with a clinical criterion only on that criterion" not in item


def test_a_new_rule_is_only_what_the_claude_could_not_reach_itself():
    item = _rule_item()
    assert "Propose a new rule only for what you could not know or reach yourself" in item
    assert "This test ends no rule in force." in item
