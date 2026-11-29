"""Which changes checks.yml's `gate` filter lets skip the suite, evaluated on the served workflow.

`gate` decides whether the repo-harness job runs pytest and the web tests or only ruff and the
guards. `gate-filter-polarity` holds the filter's SHAPE (default-deny, `every`, no deploy path
excluded); this module holds its MEANING: a change of only `WORKLOG.md`, or only files under
`science/`, is inert (19 of 30 commits on main were worklog-only and each paid the full suite),
while a change that touches code, tests, scripts, the workflows or a deploy path stays gated.

paths-filter matches with picomatch (`dot: true`) and, under `predicate-quantifier: every`, a file
is gate-relevant only when it matches EVERY pattern; a `!` pattern matches a file its glob does
not. A change is gate-relevant when any of its files is. `_glob` is the subset of picomatch the
filter uses (`**`, `*`, literals); `test_the_matcher_reads_globs_as_picomatch_does` pins it.

auto-merge reads the same exclusions a second way: a green PR merges over a `main` that moved
since its run only when every path `main` changed is one of them (`scripts/ci/verdict_holds.sh`,
its `INERT` list, held equal to the served one here; test_ci_verdict_holds.py runs the cases below
through it).
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest
import yaml

from scripts.harness import ci_infra

ROOT = Path(__file__).resolve().parents[3]

WORKFLOW = ROOT / ".github" / "workflows" / "checks.yml"
VERDICT = ROOT / "scripts" / "ci" / "verdict_holds.sh"


def _served_gate_patterns() -> list[str]:
    steps = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["changes"]["steps"]
    for step in steps:
        block = ci_infra._filter_block(str((step.get("with") or {}).get("filters") or ""), "gate")
        if block:
            assert step["with"].get("predicate-quantifier") == "every"
            return [
                line.strip().removeprefix("-").strip().strip("'\"")
                for line in block.splitlines()
                if line.strip().startswith("-")
            ]
    raise AssertionError("no `gate:` filter in checks.yml")


def _glob(pattern: str) -> re.Pattern[str]:
    """A picomatch glob as a regex: `**` spans segments (dotted ones too), `*` stays in one."""
    out = []
    for i, part in enumerate(pattern.split("/")):
        sep = "/" if i else ""
        if part == "**":
            out.append(f"(?:{sep}.*)?" if i else "(?:.*)")
        else:
            out.append(sep + "".join("[^/]*" if c == "*" else re.escape(c) for c in part))
    return re.compile("".join(out) + r"\Z")


def _gate_relevant(path: str, patterns: list[str]) -> bool:
    """Under `every`: the file must match each pattern, and a `!` pattern matches what its glob does not."""
    for pattern in patterns:
        negated = pattern.startswith("!")
        hit = bool(_glob(pattern.lstrip("!")).match(path))
        if hit == negated:
            return False
    return True


def _runs_the_suite(change: list[str], patterns: list[str]) -> bool:
    return any(_gate_relevant(path, patterns) for path in change)


INERT_CHANGES = {
    "worklog only": ["WORKLOG.md"],
    "science only": ["science/evidence.md", "science/sources/friel-2009-estimating-tss.md"],
    "a new science note": ["science/sources/new-2026-note.md"],
    "worklog and science": ["WORKLOG.md", "science/README.md"],
    "wiki only": ["wiki/README.md"],
    "root guides": ["AGENTS.md", "CLAUDE.md", "README.md"],
}

GATED_CHANGES = {
    "traen": ["traen/cli.py"],
    "tests": ["tests/traen/scripts/test_ci_gate_filter.py"],
    "scripts": ["scripts/harness/check_repo.py"],
    "a workflow": [".github/workflows/checks.yml"],
    "the served contract": ["docs/mcp/authoring-contract.md"],
    "the dashboard": ["web/src/App.svelte"],
    "the lock": ["uv.lock"],
    "a worklog edit riding with code": ["WORKLOG.md", "traen/cli.py"],
    "a science note riding with a test": ["science/evidence.md", "tests/traen/test_x.py"],
    # Exclusions are anchored at the root and exact: look-alikes stay gated.
    "a worklog elsewhere": ["docs/WORKLOG.md"],
    "a worklog backup": ["WORKLOG.md.bak"],
    "a science package in code": ["traen/science/rule.py"],
    "a science-prefixed directory": ["science-data/x.md"],
}


@pytest.mark.parametrize("change", INERT_CHANGES.values(), ids=INERT_CHANGES.keys())
def test_a_prose_only_change_skips_the_suite(change):
    assert not _runs_the_suite(change, _served_gate_patterns())


@pytest.mark.parametrize("change", GATED_CHANGES.values(), ids=GATED_CHANGES.keys())
def test_a_change_touching_code_runs_the_suite(change):
    assert _runs_the_suite(change, _served_gate_patterns())


@pytest.mark.parametrize(("pattern", "path", "hit"), [
    ("**", "WORKLOG.md", True),
    ("**", ".github/workflows/checks.yml", True),
    ("**", ".claude/settings.json", True),
    ("science/**", "science/evidence.md", True),
    ("science/**", "science/sources/a.md", True),
    ("science/**", "traen/science/a.py", False),
    ("science/**", "science-data/a.md", False),
    ("WORKLOG.md", "WORKLOG.md", True),
    ("WORKLOG.md", "docs/WORKLOG.md", False),
    ("WORKLOG.md", "WORKLOGXmd", False),
    ("docs/*.md", "docs/a.md", True),
    ("docs/*.md", "docs/sub/a.md", False),
])
def test_the_matcher_reads_globs_as_picomatch_does(pattern, path, hit):
    assert bool(_glob(pattern).match(path)) is hit


def _verdict_inert_patterns() -> list[str]:
    (line,) = [line for line in VERDICT.read_text(encoding="utf-8").splitlines() if line.startswith("INERT=(")]
    return shlex.split(line.removeprefix("INERT=(").removesuffix(")"))


def test_auto_merge_s_verdict_calls_inert_exactly_what_the_gate_filter_excludes():
    """A path the script called inert and the filter gates would merge code no suite ran over; one
    the filter excludes and the script reads costs a needless re-run. Both directions, exactly."""
    excluded = [pattern.removeprefix("!") for pattern in _served_gate_patterns()[1:]]
    inert = _verdict_inert_patterns()
    assert sorted(inert) == sorted(excluded) and len(set(inert)) == len(inert), (inert, excluded)
