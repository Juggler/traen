"""The skill's opening reads: planning, reviewing or recording needs all three, a log alone none and a
check-in answer list_interactions alone, for its id (WORKLOG D203, plugin 3.2.0); the safeguards for a
read that failed stay."""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
SKILL = ROOT / "plugins" / "traen" / "skills" / "athlete-notes" / "SKILL.md"
BLOCK = SKILL.parent / "assets" / "project-instructions.md"
READS = "plan_brief, athlete_overview and list_interactions"


def _flat(text: str) -> str:
    return " ".join(text.split())


def _skill() -> tuple[str, str]:
    """The skill's frontmatter description and its first numbered point."""
    _, front, body = SKILL.read_text(encoding="utf-8").split("---", 2)
    points = [_flat(p) for p in re.split(r"\n\d+\. ", body)[1:]]
    return yaml.safe_load(front)["description"], points[0]


def test_the_description_names_the_reads_and_that_a_log_alone_needs_none():
    description, _ = _skill()
    assert "Use when planning, reviewing or changing training, or recording what the athlete reports." in description
    assert f"Read {READS} first (a log alone needs none)." in description


def test_a_log_needs_no_opening_read_a_check_in_answer_only_its_id_and_the_safeguards_stay():
    _, first = _skill()
    # Recording counts too: a review of D315's draft found it dropped here.
    assert first.startswith(f"Before you plan, review, change or record training, read {READS}. ")
    assert (
        "To log an activity you need none of them. To answer a check-in you need only list_interactions, which"
        " gives the check-in's id." in first
    )
    assert (
        "Without plan_brief, do not change the plan or advise a session from memory; ask the athlete what is in"
        " force." in first
    )
    assert "Without list_interactions, ask what they have reported before you change the plan." in first


def test_the_project_block_says_the_same_in_the_athletes_voice():
    block = _flat(BLOCK.read_text(encoding="utf-8"))
    assert f"Use {READS} before you plan, review or record anything about my training;" in block
    assert (
        "logging an activity of mine, and nothing else, needs none of them, and my answer to a check-in only"
        " list_interactions." in block
    )


def test_the_plugin_is_released_at_3_2_0_or_later_in_both_manifests():
    # A later release keeps this skill text, so the pin is a floor, not an exact version (an exact pin
    # failed the 3.3.0 release, which changed only the published tools).
    plugin = json.loads((ROOT / "plugins" / "traen" / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    (entry,) = [p for p in market["plugins"] if p["name"] == "traen"]
    assert plugin["version"] == entry["version"]
    assert tuple(int(part) for part in plugin["version"].split(".")) >= (3, 2, 0)
