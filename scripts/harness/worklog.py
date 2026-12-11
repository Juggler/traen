"""`WORKLOG.md` stays under its size cap."""

from __future__ import annotations

from scripts.harness import paths as _paths
from scripts.harness.common import CheckResult

#: `WORKLOG.md`'s cap, in UTF-8 bytes; its header states the same number. 20,981 when set (2026-11-27, the
#: decisions moved to the wiki); 40,000 from the code-quality rounds; 45,000 on 2026-12-11, when the wiki
#: was removed and new decisions came back here as short rows (D241). It was 101,641 before the first move.
WORKLOG_CAP_BYTES = 45_000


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
