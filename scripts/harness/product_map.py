"""The documents' caps: the product wiki (`wiki/product/`) keeps its page format, its links and its caps,
and `wiki/agent-patterns.md` and `WORKLOG.md` stay under their size caps."""

from __future__ import annotations

from scripts.harness import paths as _paths
from scripts.harness.common import CheckResult


def check_product_map() -> CheckResult:
    """Every page of the product wiki (`_paths.PRODUCT_WIKI`) keeps the format `scripts/productmap/schema.py` states.

    Runs `scripts.productmap.check.load_map`, which says each rule once (`wiki/product/GUIDE.md` is the
    author's view). It fails on any error: front matter that is not YAML, lacks a required key, holds an
    unknown key or a bad value; a missing or second title; a section that is unknown, repeated or out of
    order; a page ID (its folder name) outside the rule or used twice; a file in a page folder other than
    README.md; a `depends_on` naming nothing; a relative link to no file; a cap exceeded; a child of a
    dropped page that is not dropped; a file with a code extension named outside a `verified:` line. A
    `verified:` ref (a pytest node ID, or an id in `gate.REGISTRY`) that does not resolve is a WARNING,
    listed in the message and never a failure.
    Why: the wiki is where the owner and every agent think about traen's functions. A page over its cap
    stops being reviewable, a dangling ID or link misleads the next reader, and a code path ties a
    function to an implementation it should outlive; stale specs are the main reported risk, and links
    hold only when a build checks them (E-A33, E-A34). A broken `verified:` ref never fails, so the wiki
    never blocks a code change (the owner's decision D-c, 2026-11-15): the ref shows as broken, in this
    message and in the viewer, and its page is no longer verified.
    Fix: each line names the file, the field and the fix; `python -m scripts.productmap check` prints the
    same list locally.
    """
    from scripts.harness import gate
    from scripts.productmap.check import load_map

    found = load_map(_paths.ROOT, _paths.PRODUCT_WIKI, set(gate.CHECKS))
    lines = [problem.render() for problem in found.problems] + [found.summary_line()]
    summary = "\n".join([f"**product-map**: {found.summary_line()}", *(f"- {w.render()}" for w in found.warnings)])
    return CheckResult("product-map", not found.errors, "\n".join(lines), report=summary)


#: `wiki/agent-patterns.md`'s cap, in characters. 84,911 when set (2026-11-21, 100 entries): room for
#: about thirty-five more entries at the page's mean length before the page must be worked on.
AGENT_PATTERNS_CAP_CHARS = 115_000


def check_agent_patterns_size() -> CheckResult:
    """`wiki/agent-patterns.md` (`_paths.AGENT_PATTERNS`) holds at most `AGENT_PATTERNS_CAP_CHARS` characters.

    Why: the page is read whole: `research-scout` reads it before it searches, and a design cites its
    entries, so every agent that opens it pays its length. Entries are never deleted (a newer source marks
    one superseded), so the page only grows, and without a cap it grows past the point where a reader
    takes it in at all. A missing page fails too: the agents that cite it would read nothing.
    Fix: tighten entries to the page's format (one finding, one source, one effect; a superseded entry
    may shrink to its heading, its source and `superseded by E-A…`), or raise the cap here on purpose,
    in its own commit that says why.
    """
    page = _paths.AGENT_PATTERNS
    rel = page.relative_to(_paths.ROOT).as_posix()
    if not page.is_file():
        return CheckResult(
            "agent-patterns-size", False, f"{rel}: missing; the research-scout and every design citing E-A… read it",
        )
    size = len(page.read_text(encoding="utf-8"))
    if size > AGENT_PATTERNS_CAP_CHARS:
        return CheckResult(
            "agent-patterns-size", False,
            f"{rel}: {size:,} characters, over its cap of {AGENT_PATTERNS_CAP_CHARS:,} "
            "(scripts/harness/product_map.py says how to bring it under)",
        )
    return CheckResult(
        "agent-patterns-size", True, f"{rel}: {size:,} of {AGENT_PATTERNS_CAP_CHARS:,} characters.",
    )


#: `WORKLOG.md`'s cap, in UTF-8 bytes; its header states the same number. 20,981 when set (2026-11-27, the
#: decisions moved to `wiki/decisions.md`): room for the code-quality project's later rounds, whose findings
#: join the file, before it must be worked on. It was 101,641 before the move.
WORKLOG_CAP_BYTES = 40_000


def check_worklog_size() -> CheckResult:
    """`WORKLOG.md` (`_paths.WORKLOG`) holds at most `WORKLOG_CAP_BYTES` bytes, the cap its header states.

    Why: every session reads the file whole at start and again after a compaction (`AGENTS.md`, "Start
    here"), so each byte costs every session. It grew to 101,641 bytes, three quarters of it the
    decisions table, before that moved to `wiki/decisions.md`; with no cap it grows back, because adding
    a line is always cheaper than removing a finished one. A missing file fails too: every session's
    first read would find nothing.
    Fix: take finished items out (a finished item leaves in the PR that finishes it; git keeps it), put
    a decision in `wiki/decisions.md` rather than here, shorten a line to what is still true; or raise
    the cap here and in the header on purpose, in its own commit that says why.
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
            "(scripts/harness/product_map.py says how to bring it under)",
        )
    return CheckResult("worklog-size", True, f"{rel}: {size:,} of {WORKLOG_CAP_BYTES:,} bytes.")
