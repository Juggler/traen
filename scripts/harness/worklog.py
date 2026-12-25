"""What every session reads at start stays small: `WORKLOG.md` under its byte cap, `CLAUDE.md` and
`AGENTS.md` under their line cap, with the rest in files that open when needed."""

from __future__ import annotations

import re

import yaml

from scripts.harness import paths as _paths
from scripts.harness.common import CheckResult

#: `WORKLOG.md`'s cap, in UTF-8 bytes; its header states the same number. 20,981 when set (2026-11-27, the
#: decisions moved to the wiki); 40,000 from the code-quality rounds; 45,000 on 2026-12-11, when the wiki
#: was removed and new decisions came back here as short rows (D241). It was 101,641 before the first move.
WORKLOG_CAP_BYTES = 45_000

#: The lines `CLAUDE.md` and `AGENTS.md`, which it imports, stay under together: Claude Code's documentation says
#: "target under 200 lines per CLAUDE.md file", as longer ones "consume more context and reduce adherence"
#: (code.claude.com/docs/en/memory, read 2026-12-25). They held 370 before D316.
GUIDE_LINES = 200
#: A pointer from a guide to a file or folder that opens when needed.
_ON_DEMAND = re.compile(r"`(\.claude/(?:rules|skills)/[\w./-]*[\w-](?:\.md|/))`")


def check_worklog_size() -> CheckResult:
    """`WORKLOG.md` (`_paths.WORKLOG`) holds at most `WORKLOG_CAP_BYTES` bytes, the cap its header states.

    Why: every session reads the file whole at start and again after a compaction (`AGENTS.md`, "Start
    here"), so each byte costs every session. It grew to 101,641 bytes, three quarters of it a decisions
    table that kept every row any code cited; with no cap it grows back, because adding a line is always
    cheaper than removing a finished one. A missing file fails too: every session's first read would find
    nothing.
    Fix: take finished items out (a finished item leaves in the PR that finishes it; git keeps it), take
    out a decision row whose work has landed and that nothing open rests on (git keeps it too), shorten a
    line to what is still true; or raise the cap here and in the header on purpose, in its own commit that
    says why.
    """
    page = _paths.WORKLOG
    rel = page.relative_to(_paths.ROOT).as_posix()
    if not page.is_file():
        return CheckResult("worklog-size", False, f"{rel}: missing; every session reads it at start")
    size = len(page.read_bytes())
    if size > WORKLOG_CAP_BYTES:
        return CheckResult(
            "worklog-size", False,
            f"{rel}: {size:,} bytes, over its cap of {WORKLOG_CAP_BYTES:,} "
            "(scripts/harness/worklog.py says how to bring it under)",
        )
    return CheckResult("worklog-size", True, f"{rel}: {size:,} of {WORKLOG_CAP_BYTES:,} bytes.")


def check_guide_size() -> CheckResult:
    """`CLAUDE.md` and `AGENTS.md` stay under `GUIDE_LINES` lines together, and what they moved out still opens:
    each `.claude/rules/` or `.claude/skills/` path they name exists, each rule in `.claude/rules/` has a
    `paths` list whose every pattern matches a file, and no skill's description is cut short.

    Why: every session carries both files whole, and a rule in a long file is followed less. A rule file fails
    silently: Claude Code loads one whose frontmatter does not parse in every session, and one whose pattern
    matches nothing (a renamed folder) in none. A skill is found by its description, and YAML ends an unquoted
    one at " #" (`old-records` lost its last words so on 2026-12-25).
    Fix: move what only one part of the code needs into that part's rule file, and a procedure into a skill
    (`AGENTS.md`'s opening says where); point a pattern at the folder's new name; quote the description.
    Blind spot: whether a rule's text is still true.
    """
    faults: list[str] = []
    guides = {name: (_paths.ROOT / name).read_text(encoding="utf-8") for name in ("CLAUDE.md", "AGENTS.md")}
    lines = sum(len(text.splitlines()) for text in guides.values())
    if lines >= GUIDE_LINES:
        faults.append(f"CLAUDE.md and AGENTS.md: {lines} lines together, not under {GUIDE_LINES}")
    for name, text in guides.items():
        faults += [f"{name}: names {target}, which does not exist" for target in _ON_DEMAND.findall(text)
                   if not (_paths.ROOT / target).exists()]
    for rule in sorted((_paths.ROOT / ".claude" / "rules").glob("**/*.md")):
        rel = rule.relative_to(_paths.ROOT).as_posix()
        head = re.match(r"---\n(.*?)\n---\n", rule.read_text(encoding="utf-8"), re.DOTALL)
        try:
            patterns = (yaml.safe_load(head[1]) or {}).get("paths") if head else None
        except (yaml.YAMLError, AttributeError):
            patterns = None
        if not isinstance(patterns, list) or not patterns:
            faults.append(f"{rel}: no `paths` list in its frontmatter, so every session would load it")
            continue
        faults += [f"{rel}: its pattern {pattern!r} matches no file" for pattern in patterns
                   if not any(path.is_file() for path in _paths.ROOT.glob(pattern))]
    for skill in sorted((_paths.ROOT / ".claude" / "skills").glob("*/SKILL.md")):
        front = skill.read_text(encoding="utf-8").split("\n---", 1)[0]
        if re.search(r"^description: [^\"'|>].* #", front, re.MULTILINE):
            faults.append(f"{skill.relative_to(_paths.ROOT).as_posix()}: its description is cut at ' #'; quote it")
    if faults:
        return CheckResult("guide-size", False, "\n".join(faults))
    return CheckResult("guide-size", True, f"CLAUDE.md and AGENTS.md: {lines} lines together, under {GUIDE_LINES}.")
