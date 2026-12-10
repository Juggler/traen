"""The ``plugin-skill`` guard: the skills the plugin ships keep their frontmatter, their caps and their files.

The plugin ships two skills, ``plugins/traen/skills/athlete-notes/`` and, since D238,
``training-evidence/``, whose theme files hold graded, cited findings. A description sits in every
conversation the athlete's Claude holds; a body loads whenever the skill matches, and a file beside it
when Claude opens it. The guard is green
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


def test_a_file_beside_skill_md_over_its_cap_fails(tmp_path):
    path = _copy(tmp_path) / ASSET
    cap = served_text.SKILL_FILE_CAP_CHARS
    path.write_text("–" * cap, encoding="utf-8")
    assert served_text.check_plugin_skills(tmp_path).ok
    path.write_text("–" * (cap + 1), encoding="utf-8")
    _fails(tmp_path, f"{ASSET} is {cap + 1} characters (cap {cap})")


# ── the evidence skill (D238) ──────────────────────────────────────────────────

EVIDENCE = served_text.EVIDENCE_SKILL
THEME = "references/recovery-readiness.md"


def _evidence(tmp_path: Path) -> Path:
    """The real skills folder, copied; returns the evidence skill's folder."""
    _copy(tmp_path)
    return tmp_path / served_text.SKILLS_DIR / EVIDENCE


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_the_shipped_evidence_skill_defines_every_grade_and_dates_each_theme():
    folder = ROOT / served_text.SKILLS_DIR / EVIDENCE
    body = (folder / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)[2]
    for grade in served_text.EVIDENCE_GRADES:
        assert f"**{grade}.**" in body, grade
    themes = sorted(p.relative_to(folder).as_posix() for p in (folder / "references").glob("*.md"))
    assert themes and all(theme in body for theme in themes)
    assert all(f"skills/{EVIDENCE}/{theme}" in served_text.PLUGIN_FILES for theme in themes)


def test_an_ungraded_finding_fails(tmp_path):
    path = _evidence(tmp_path) / THEME
    _replace(path, "\n- **Moderate.** ", "\n- Moderate: ")
    _fails(tmp_path, f"{EVIDENCE}/{THEME}", "a finding does not open with a bold grade")


def test_a_grade_outside_the_scale_fails(tmp_path):
    path = _evidence(tmp_path) / THEME
    _replace(path, "\n1. **Moderate.** ", "\n1. **Likely.** ")
    _fails(tmp_path, "In short: a finding does not open with a bold grade")


def test_a_finding_without_a_pmid_or_doi_fails(tmp_path):
    path = _evidence(tmp_path) / THEME
    _replace(path, "(Dial 2025, PMID 40834291).", "(Dial 2025).")
    _fails(tmp_path, "HRV: a finding cites no PMID or DOI")


def test_an_untested_finding_and_the_summary_need_no_citation(tmp_path):
    folder = _evidence(tmp_path)
    (folder / THEME).write_text(
        "# Theme\n\nReviewed: 2026-12-10. Scope.\n\n## In short\n\n1. **Weak.** A summary line.\n\n"
        "## Findings\n\n- **Weak.** A finding (Author 2020, PMID 1).\n- **Disputed.** Another (doi:10.1/x).\n"
        "- **Untested.** Nobody tried it.\n", encoding="utf-8")
    assert served_text.check_plugin_skills(tmp_path).ok


def test_a_theme_without_its_review_date_fails(tmp_path):
    path = _evidence(tmp_path) / THEME
    _replace(path, "Reviewed: 2026-12-10.", "Reviewed in December.")
    _fails(tmp_path, f"{THEME}'s second line does not open with 'Reviewed: YYYY-MM-DD'")


@pytest.mark.parametrize(("wording", "said"), [
    ("see a doctor", "see a doctor"), ("You should rest", "you should"), ("red flags", "red flags"),
    ("consult a clinician", "consult a"), ("athletes must", "athletes must"), ("do not train", "do not train"),
    ("stop training until", "stop training until"),
])
def test_a_prescription_or_referral_fails(tmp_path, wording, said):
    path = _evidence(tmp_path) / "references/illness.md"
    _replace(path, "(odds ratio 0.74;", f"({wording}; odds ratio 0.74;")
    _fails(tmp_path, f"says {said!r}: a finding is stated, never prescribed")


@pytest.mark.parametrize("finding", [
    "illness requiring medical attention", "after a consultation", "runners who stop training for 14 days",
])
def test_a_finding_that_only_names_care_or_time_off_passes(tmp_path, finding):
    path = _evidence(tmp_path) / "references/illness.md"
    _replace(path, "(odds ratio 0.74;", f"({finding}; odds ratio 0.74;")
    assert served_text.check_plugin_skills(tmp_path).ok


def test_a_grade_the_body_does_not_define_fails(tmp_path):
    path = _evidence(tmp_path) / "SKILL.md"
    _replace(path, "- **Disputed.**", "- Disputed:")
    _fails(tmp_path, "body does not define the grade **Disputed.**")


def _theme(tmp_path: Path, findings: str) -> None:
    (_evidence(tmp_path) / THEME).write_text(
        f"# Theme\n\nReviewed: 2026-12-10. Scope.\n\n## Findings\n\n{findings}", encoding="utf-8")


@pytest.mark.parametrize("cited", [
    "(A 2020, PMID 1)", "(A 2020, PMID: 1)", "(A 2020, doi:10.1/x)", "(A 2020, https://doi.org/10.1/x)",
    "(A 2020, DOI 10.1/x)",
])
def test_each_spelling_of_a_citation_passes(tmp_path, cited):
    _theme(tmp_path, f"- **Weak.** A finding {cited}.\n")
    assert served_text.check_plugin_skills(tmp_path).ok, served_text.check_plugin_skills(tmp_path).detail


@pytest.mark.parametrize("cited", ["(A 2020, doi:)", "(A 2020)", "(A 2020, PMID)"])
def test_a_citation_without_an_id_fails(tmp_path, cited):
    _theme(tmp_path, f"- **Weak.** A finding {cited}.\n")
    _fails(tmp_path, "Findings: a finding cites no PMID or DOI")


def test_a_citation_on_an_unindented_wrapped_line_counts(tmp_path):
    _theme(tmp_path, "- **Weak.** A finding wrapped\nwithout an indent (A 2020, PMID\n\t12345).\n")
    assert served_text.check_plugin_skills(tmp_path).ok, served_text.check_plugin_skills(tmp_path).detail


@pytest.mark.parametrize("item", ["* A star bullet (PMID 1).", "1) A numbered one (PMID 1).", "  - Nested (PMID 1)."])
def test_every_list_marker_is_a_finding(tmp_path, item):
    _theme(tmp_path, f"{item}\n")
    _fails(tmp_path, "Findings: a finding does not open with a bold grade")


def test_a_list_before_the_first_heading_is_read(tmp_path):
    (_evidence(tmp_path) / THEME).write_text(
        "# Theme\n\nReviewed: 2026-12-10. Scope.\n\n- An ungraded claim.\n", encoding="utf-8")
    _fails(tmp_path, "before the first heading: a finding does not open with a bold grade")


def test_a_summary_heading_with_more_words_keeps_its_exemption(tmp_path):
    (_evidence(tmp_path) / THEME).write_text(
        "# Theme\n\nReviewed: 2026-12-10. Scope.\n\n## In short (graded)\n\n1. **Weak.** A summary line.\n",
        encoding="utf-8")
    assert served_text.check_plugin_skills(tmp_path).ok, served_text.check_plugin_skills(tmp_path).detail
