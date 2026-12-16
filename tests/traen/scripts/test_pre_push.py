"""The pre-push hook refuses a push to `main` and lets every other ref through.

Every change lands through a PR (AGENTS.md, "Branch, PR and sync workflow"), so the hook runs
nothing: it reads the refs git hands it on stdin, as git runs it, from the tree's top.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[3] / ".githooks" / "pre-push"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None, reason="the hook is a bash script"
)


def _push(tmp_path: Path, refs: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(HOOK)], cwd=tmp_path, input=refs, capture_output=True, text=True,
                          check=False)


@pytest.mark.parametrize("refs", [
    "refs/heads/x 1111 refs/heads/main 2222\n",
    "refs/heads/x 1111 refs/heads/claude/x 2222\nrefs/heads/main 3333 refs/heads/main 4444\n",
], ids=["main", "main-among-others"])
def test_a_push_to_main_is_refused(tmp_path, refs):
    done = _push(tmp_path, refs)
    assert done.returncode == 1
    assert "pre-push refused" in done.stderr and "open a PR" in done.stderr


def test_a_push_to_another_branch_passes(tmp_path):
    done = _push(tmp_path, "refs/heads/x 1111 refs/heads/claude/x 2222\n")
    assert done.returncode == 0 and done.stderr == ""
