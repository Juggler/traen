"""The ``plugin-skill`` guard: the skill the plugin ships keeps its frontmatter, its caps and its files.

The plugin ships one skill, ``plugins/traen/skills/athlete-notes/``. Its description sits in every
conversation the athlete's Claude holds; its body loads whenever the skill matches. The guard is green
on the shipped folder and red on a copy that breaks one rule: a third frontmatter key, a name that
is not the folder's or breaks the published name rule, a description or body over its cap, a CR or
a byte that is not UTF-8, a named file that is missing, or a file the body never names. The safety
floor's pins and the Project block's left with their subject in plugin 3.0.0 (the owner's D120):
``prompt-phrases`` pins the contract's phrases alone. What 3.0.0 ships instead is held here: the
description and the block name the three opening reads, and both manifests say the version.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import yaml

from scripts.harness import served_text

ROOT = Path(__file__).resolve().parents[3]
SHIPPED = "athlete-notes"
ASSET = "assets/project-instructions.md"
BODY = f"1. Give the athlete {ASSET} to paste into their Project instructions.\n"


def test_the_shipped_skill_passes():
    result = served_text.check_plugin_skills()
    assert result.ok, result.detail


def _copy(tmp_path: Path) -> Path:
    """The real skills folder, copied under `tmp_path`; returns the shipped skill's folder."""
    target = tmp_path / served_text.SKILLS_DIR
    shutil.copytree(ROOT / served_text.SKILLS_DIR, target)
    return target / SHIPPED


def _write(folder: Path, frontmatter: str, body: str = BODY) -> None:
    (folder / "SKILL.md").write_bytes(f"---\n{frontmatter}---\n{body}".encode())


def _fails(tmp_path: Path, *needles: str) -> str:
    result = served_text.check_plugin_skills(tmp_path)
    assert not result.ok, "the planted offender passed"
    for needle in needles:
        assert needle in result.detail, (needle, result.detail)
    return result.detail


def test_a_copy_of_the_shipped_skill_passes(tmp_path):
    _copy(tmp_path)
    assert served_text.check_plugin_skills(tmp_path).ok


def test_a_third_frontmatter_key_fails(tmp_path):
    folder = _copy(tmp_path)
    _write(folder, f"name: {SHIPPED}\ndescription: Keep the notes.\nlicense: MIT\n")
    _fails(tmp_path, "frontmatter holds ['description', 'license', 'name']")


def test_a_name_that_differs_from_its_folder_fails(tmp_path):
    folder = _copy(tmp_path)
    _write(folder, "name: athlete-memory\ndescription: Keep the notes.\n")
    _fails(tmp_path, "name 'athlete-memory' is not its folder's, 'athlete-notes'")


@pytest.mark.parametrize("name", [
    "Athlete-notes", "athlete--notes", "-athlete-notes", "athlete-notes-", "athlete_notes",
    "claude-notes", "notes-anthropic", "a" * 65,
])
def test_a_name_outside_the_published_rule_fails(tmp_path, name):
    """The folder is renamed with it, so only the name rule can fail."""
    shipped = _copy(tmp_path)
    folder = shipped.with_name(name)
    shipped.rename(folder)
    _write(folder, f"name: {name}\ndescription: Keep the notes.\n")
    _fails(tmp_path, f"name {name!r} breaks the skill name rule")


def test_the_description_cap_is_300_characters(tmp_path):
    folder = _copy(tmp_path)
    _write(folder, f"name: {SHIPPED}\ndescription: {'d' * served_text.SKILL_DESCRIPTION_CAP_CHARS}\n")
    assert served_text.check_plugin_skills(tmp_path).ok
    _write(folder, f"name: {SHIPPED}\ndescription: {'d' * (served_text.SKILL_DESCRIPTION_CAP_CHARS + 1)}\n")
    _fails(tmp_path, "description is 301 characters (cap 300)")


@pytest.mark.parametrize(("description", "needle"), [
    ("''", "description is 0 characters"),
    ("Keep the <b>notes</b>.", "description holds '<' or '>'"),
])
def test_an_empty_or_tagged_description_fails(tmp_path, description, needle):
    folder = _copy(tmp_path)
    _write(folder, f"name: {SHIPPED}\ndescription: {description}\n")
    _fails(tmp_path, needle)


def test_the_body_cap_is_7500_characters_after_the_frontmatter(tmp_path):
    folder = _copy(tmp_path)
    cap = served_text.SKILL_BODY_CAP_CHARS
    # Characters, not bytes: an en dash is one character and three bytes.
    _write(folder, f"name: {SHIPPED}\ndescription: Keep the notes.\n", BODY + "–" * (cap - len(BODY) - 1) + "\n")
    assert served_text.check_plugin_skills(tmp_path).ok
    _write(folder, f"name: {SHIPPED}\ndescription: Keep the notes.\n", BODY + "–" * (cap - len(BODY)) + "\n")
    _fails(tmp_path, "body is 7501 characters (cap 7500)")


@pytest.mark.parametrize("rel", ["SKILL.md", ASSET])
def test_a_crlf_file_fails(tmp_path, rel):
    path = _copy(tmp_path) / rel
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    _fails(tmp_path, f"{rel} holds a CR")


def test_a_file_that_is_not_utf8_fails(tmp_path):
    path = _copy(tmp_path) / ASSET
    path.write_bytes(path.read_bytes() + b"caf\xe9\n")
    _fails(tmp_path, f"{ASSET} is not UTF-8")


def test_a_skill_without_a_frontmatter_fails(tmp_path):
    folder = _copy(tmp_path)
    (folder / "SKILL.md").write_bytes(BODY.encode())
    _fails(tmp_path, "does not open with a frontmatter")


def test_a_folder_without_skill_md_fails(tmp_path):
    _copy(tmp_path)
    (tmp_path / served_text.SKILLS_DIR / "stray").mkdir()
    (tmp_path / served_text.SKILLS_DIR / "stray" / "notes.md").write_text("x\n", encoding="utf-8")
    _fails(tmp_path, "stray has no SKILL.md")


OPENING_READS = ("plan_brief", "athlete_overview", "list_interactions")


def test_the_description_the_body_and_the_block_name_the_three_opening_reads():
    folder = ROOT / served_text.SKILLS_DIR / SHIPPED
    frontmatter, body = (folder / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)[1:]
    described = yaml.safe_load(frontmatter)["description"]
    block = (folder / ASSET).read_text(encoding="utf-8")
    for tool in OPENING_READS:
        assert tool in described and tool in body and tool in block, tool
    assert "plan_items" in body and "read_authoring_contract" in body
    assert "<link>" not in body + block and "Card" not in body + block  # no notes document, no Card (D120)


def test_both_manifests_say_the_major_release():
    plugin = json.loads((ROOT / "plugins/traen/.claude-plugin/plugin.json").read_text(encoding="utf-8"))
    market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    major = plugin["version"].split(".")[0]
    assert int(major) >= 3 and market["plugins"][0]["version"] == plugin["version"]


def test_prompt_phrases_pins_the_contract_alone():
    """The plugin ships no safety text to pin (D119, D120)."""
    assert list(served_text.MUST_SURVIVE_PHRASES) == ["docs/mcp/authoring-contract.md"]


def test_a_named_asset_that_is_missing_fails(tmp_path):
    folder = _copy(tmp_path)
    (folder / ASSET).unlink()
    _fails(tmp_path, f"the body names {ASSET}, which is not in the folder")


def test_an_asset_nothing_names_fails(tmp_path):
    folder = _copy(tmp_path)
    (folder / "assets" / "safety-floor.md").write_text("Red flags.\n", encoding="utf-8")
    _fails(tmp_path, "assets/safety-floor.md is in the folder, but the body never names it")


def test_the_project_block_asks_before_planning_without_a_read_never_from_it():
    """Asking "before planning from it" asked leave to plan from what was not read (science Should 7)."""
    path = served_text._paths.ROOT / "plugins/traen/skills/athlete-notes/assets/project-instructions.md"
    block = " ".join(path.read_text(encoding="utf-8").split())
    assert "ask me before planning without it." in block and "planning from it" not in block
