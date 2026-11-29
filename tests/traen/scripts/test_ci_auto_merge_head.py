"""auto-merge.yml merges only the commit the completed `checks` run gated (WP41 4/4).

The workflow fires when a `checks` run completes, and that run tested one commit: its
`head_sha`. A push after the run finished moves the PR's head to a commit no gate has passed, and
an unpinned `gh pr merge` merges whatever the head is then (#786, 2026-11-16: green run on
5f4fe82ed completed at 20:33:57 UTC, a new head c2f1b9735 pushed two seconds later, squash-merged
at 20:34:15 while its own run had just started). The merge step therefore pins the gated commit
(`--match-head-commit`), and a moved head ends the step quietly: the new head's own run triggers
this workflow again. Any other merge failure still fails the job, so the PR hears why, and the
refusal names the step that refused: a merge that cannot be made is a conflict (and so is a branch
update GitHub refused, the `update` step's), two heads are the heads check's, a merged tree that
fails lint is the lint check's, anything else an earlier step's.

Each step's `run:` is executed as CI does (`bash -e`) against a fake `gh`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "auto-merge.yml"
GATED, NEWER = "a" * 40, "b" * 40

FAKE_GH = """#!{python}
import os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
    log.write(" ".join(args) + "\\n")
if args[:2] == ["pr", "view"]:
    heads = os.environ["FAKE_GH_HEADS"].split(",")
    count_file = os.environ["FAKE_GH_LOG"] + ".views"
    n = int(open(count_file).read()) if os.path.exists(count_file) else 0
    open(count_file, "w").write(str(n + 1))
    print(heads[min(n, len(heads) - 1)])
elif args[:2] == ["pr", "merge"]:
    sys.exit(int(os.environ.get("FAKE_GH_MERGE_RC", "0")))
"""


def _merge_step() -> dict:
    steps = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["merge"]["steps"]
    return next(step for step in steps if "gh pr merge" in str(step.get("run") or ""))


def test_the_merge_pins_the_commit_the_gate_ran_on():
    step = _merge_step()
    assert step["env"].get("HEAD_SHA") == "${{ github.event.workflow_run.head_sha }}", step.get("env")
    merges = [line for line in step["run"].splitlines() if "gh pr merge" in line]
    assert merges and all('--match-head-commit "$HEAD_SHA"' in line for line in merges), merges


needs_bash = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="a bash step CI runs on Linux; the fake gh is a shebang script",
)


def _run(tmp_path: Path, heads: list[str], merge_rc: int = 0) -> tuple[subprocess.CompletedProcess, list[str]]:
    """The merge step as CI runs it, against a fake gh whose `pr view` answers ``heads`` in turn."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable), encoding="utf-8")
    gh.chmod(0o755)
    log = tmp_path / "gh-calls.log"
    env = {k: v for k, v in os.environ.items() if not k.startswith("FAKE_GH_")}
    env.update(PATH=f"{bin_dir}{os.pathsep}{env['PATH']}", GH_TOKEN="fake-token", REPO="o/r", PR="786",
               BRANCH="claude/x", HEAD_SHA=GATED, FAKE_GH_LOG=str(log), FAKE_GH_HEADS=",".join(heads),
               FAKE_GH_MERGE_RC=str(merge_rc))
    done = subprocess.run(["bash", "-e", "-c", _merge_step()["run"]], env=env, capture_output=True, text=True,
                          check=False)
    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return done, calls


@needs_bash
def test_an_unmoved_head_is_merged_at_the_gated_commit(tmp_path):
    done, calls = _run(tmp_path, [GATED])
    assert done.returncode == 0, done.stderr
    (merge,) = [c for c in calls if c.startswith("pr merge")]
    assert f"--match-head-commit {GATED}" in merge and "--squash" in merge


@needs_bash
def test_a_head_moved_since_the_gate_is_not_merged_and_nothing_fails(tmp_path):
    done, calls = _run(tmp_path, [NEWER])
    assert done.returncode == 0, done.stderr
    assert not [c for c in calls if c.startswith("pr merge")]
    assert "moved on" in done.stdout


@needs_bash
def test_a_merge_refused_because_the_head_moved_meanwhile_ends_quietly(tmp_path):
    done, calls = _run(tmp_path, [GATED, NEWER], merge_rc=1)
    assert done.returncode == 0, done.stderr
    assert "moved on during the merge" in done.stdout


@needs_bash
def test_any_other_merge_failure_still_fails_the_step(tmp_path):
    done, _calls = _run(tmp_path, [GATED, GATED], merge_rc=1)
    assert done.returncode != 0


def _refusal_step() -> dict:
    steps = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["merge"]["steps"]
    return next(step for step in steps if step.get("name") == "Say on the PR why it did not merge")


def _refusal(tmp_path: Path, heads: str, merge: str, lint: str = "success", conflict: str = "",
             update_conflict: str = "") -> str:
    """The refusal comment's body, from the step as CI runs it with these steps' outcomes (and the
    merge-into-main and update steps' ``conflict`` outputs)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable), encoding="utf-8")
    gh.chmod(0o755)
    log = tmp_path / "gh-calls.log"
    env = {k: v for k, v in os.environ.items() if not k.startswith("FAKE_GH_")}
    env.update(PATH=f"{bin_dir}{os.pathsep}{env['PATH']}", GH_TOKEN="fake-token", REPO="o/r", PR="921",
               RUN="https://example.invalid/run", HEADS=heads, MERGE=merge, LINT=lint, CONFLICT=conflict,
               UPDATE_CONFLICT=update_conflict, FAKE_GH_LOG=str(log), FAKE_GH_HEADS="")
    done = subprocess.run(["bash", "-e", "-c", _refusal_step()["run"]], env=env, capture_output=True, text=True,
                          check=False)
    assert done.returncode == 0, done.stderr
    (comment,) = [c for c in log.read_text(encoding="utf-8").split("pr comment ") if c]
    return comment


def test_the_refusal_reads_the_outcomes_of_the_steps_that_can_refuse():
    step = _refusal_step()
    assert step["env"].get("CONFLICT") == "${{ steps.mergeref.outputs.conflict }}", step.get("env")
    assert step["env"].get("UPDATE_CONFLICT") == "${{ steps.update.outputs.conflict }}", step.get("env")
    assert step["env"].get("HEADS") == "${{ steps.heads.outcome }}", step.get("env")
    assert step["env"].get("LINT") == "${{ steps.lint.outcome }}", step.get("env")
    assert step["env"].get("MERGE") == "${{ steps.merge.outcome }}", step.get("env")
    steps = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["merge"]["steps"]
    ids = {step.get("id"): step for step in steps}
    assert "merge_into_main.sh" in ids["mergeref"]["run"] and "alembic-single-head" in ids["heads"]["run"]
    assert "--only ruff" in ids["lint"]["run"] and "gh pr merge" in ids["merge"]["run"]
    assert "/update-branch" in ids["update"]["run"]


@needs_bash
@pytest.mark.parametrize("conflict, heads, lint, merge, says, never", [
    # PR 921: green, then GitHub could not merge it into a main that had moved; the comment blamed
    # two Alembic heads, and the heads check had passed
    ("", "success", "success", "failure", "conflicts with a commit", "Alembic heads"),
    # the same conflict, now found by the merge into main before the checks
    ("true", "skipped", "skipped", "skipped", "conflicts with a commit", "Alembic heads"),
    ("", "failure", "skipped", "skipped", "two Alembic heads", "conflicts"),
    # #927 after #928: green on its own, merged into the moved main it calls removed helpers
    ("", "success", "failure", "skipped", "fails lint", "Alembic heads"),
    ("", "skipped", "skipped", "skipped", "a step before the merge failed", "Alembic heads"),
], ids=["merge-refused", "merge-into-main-conflict", "two-heads", "lint", "earlier-step"])
def test_the_refusal_names_the_step_that_refused(tmp_path, conflict, heads, lint, merge, says, never):
    body = _refusal(tmp_path, heads, merge, lint=lint, conflict=conflict)
    assert says in body and never not in body, body
    assert "https://example.invalid/run" in body


@needs_bash
def test_a_branch_update_github_refused_is_named_a_conflict(tmp_path):
    """The verdict did not hold, the checks passed, and GitHub would not merge `main` into the branch."""
    body = _refusal(tmp_path, "success", "skipped", update_conflict="true")
    assert "conflicts with a commit" in body and "Alembic heads" not in body, body
