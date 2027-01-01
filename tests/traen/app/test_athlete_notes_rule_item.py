"""The skill's rule item: a rule holds what an injury, an illness or a clinician sets, changes without an approval
round, and a clinician's limit on training still moves only on the clinician's word (WORKLOG D259; the owner's
answers of 2026-11-22 for the clinician's part). The gate kind is retired (D260), so the skill names none."""

from __future__ import annotations

import re
from pathlib import Path

SKILL = Path(__file__).resolve().parents[3] / "plugins" / "traen" / "skills" / "athlete-notes" / "SKILL.md"


def _rule_item() -> str:
    """The numbered point on rules, found by its opening words, so a renumbering of the list moves it whole."""
    body = SKILL.read_text(encoding="utf-8")
    points = [" ".join(p.split()) for p in re.split(r"\n\d+\. ", body)[1:]]
    (item,) = [p for p in points if p.startswith("The athlete's `schedule` and `profile` items are theirs:")]
    assert "Write a rule only for what an injury, an illness or a clinician sets." in item
    return item


def test_a_clinicians_limit_on_training_moves_only_on_the_clinicians_word():
    item = _rule_item()
    assert (
        "A clinician's limit on what or how much the athlete may train is loosened or ended only on the"
        " clinician's word, either relayed or given ahead as a condition that is now met." in item
    )
    assert "A clinician's cue or advice is not such a limit." in item


def test_a_rule_changes_without_an_approval_round():
    item = _rule_item()
    assert "Then tell the athlete what changed. You need no approval." in item
    assert "agrees" not in item and "Propose a new rule" not in item


def test_the_skill_names_no_gate():
    assert not re.search(r"\bgates?\b", SKILL.read_text(encoding="utf-8"), re.IGNORECASE)
