"""The ``guide-size`` guard: `CLAUDE.md` and `AGENTS.md` stay short, and the files they hand over to open.

Each plant is one way it fails: a line too many, a guide naming a file that is gone, a rule Claude Code
would load everywhere (no readable `paths`) and one it would load nowhere (a pattern that matches nothing).
"""

from __future__ import annotations

import pytest

from scripts.harness import worklog

pytestmark = pytest.mark.xdist_group("source-tree")  # the real tree, or the worker's scratch copy

RULE = ".claude/rules/database.md"


def test_the_guides_fail_at_the_cap_and_pass_one_line_under_it(scratch_tree):
    guides = [scratch_tree / name for name in ("CLAUDE.md", "AGENTS.md")]
    held = sum(len(guide.read_text(encoding="utf-8").splitlines()) for guide in guides)
    page = guides[0]
    page.write_text(page.read_text(encoding="utf-8") + "x\n" * (worklog.GUIDE_LINES - 1 - held), encoding="utf-8")
    assert worklog.check_guide_size().ok
    page.write_text(page.read_text(encoding="utf-8") + "x\n", encoding="utf-8")
    result = worklog.check_guide_size()
    assert not result.ok and f"{worklog.GUIDE_LINES} lines together" in result.detail, result.detail


def test_a_guide_naming_a_missing_file_fails(scratch_tree):
    (scratch_tree / RULE).unlink()
    result = worklog.check_guide_size()
    assert not result.ok and f"AGENTS.md: names {RULE}, which does not exist" in result.detail, result.detail


@pytest.mark.parametrize(("front", "said"), [
    ("", "no `paths` list"),
    ('---\npaths:\n  - "traen/db/**/*\n---\n', "no `paths` list"),  # an unclosed quote: YAML that does not parse
    ('---\npaths:\n  - "traen/database/**/*"\n---\n', "'traen/database/**/*' matches no file"),
], ids=["no-frontmatter", "unreadable-frontmatter", "a-renamed-folder"])
def test_a_rule_that_would_load_everywhere_or_nowhere_fails(scratch_tree, front, said):
    (scratch_tree / RULE).write_text(f"{front}# The database\n", encoding="utf-8")
    result = worklog.check_guide_size()
    assert not result.ok and RULE in result.detail and said in result.detail, result.detail
