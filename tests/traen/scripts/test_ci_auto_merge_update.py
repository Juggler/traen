"""auto-merge.yml brings a stale green PR up to date with `main` instead of merging it.

When the `verdict` step answers that the run's verdict does not hold for the current `main`
(scripts/ci/verdict_holds.sh), the `update` step asks GitHub to merge `main` into the PR branch,
pinned to the gated head (`expected_head_sha`). Only AUTOMERGE_TOKEN can do that usefully: a push
made with the default token starts no `checks` run, so the new head would sit with no gate; without
the PAT the PR is told to merge `main` itself. A head that moved meanwhile ends quietly (its own
run decides), a refusal GitHub gives with the head unmoved (422) is the conflict the refusal step
names, and any other failure fails the step. Each path leaves at most one comment.

The step's `run:` is executed as CI does (`bash -e`) against a fake `gh` that records each call
with the token it was given.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "auto-merge.yml"
GATED, NEWER = "a" * 40, "b" * 40
WHY = ("`main` has moved since that run tested it against `cccccccccccc`, changing 1 path(s) the suite reads "
       "(`traen/c.py`)")

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="a bash step CI runs on Linux; the fake gh is a shebang script",
)

FAKE_GH = """#!{python}
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({{"args": args, "token": os.environ.get("GH_TOKEN")}}) + "\\n")
env = os.environ.get
if args[0] == "api" and args[-1].startswith("expected_head_sha="):
    answer = env("FAKE_UPDATE", "202")
    if answer == "202":
        print('{{"message":"Updating pull request branch.","url":"https://example.invalid/pr"}}')
    else:
        sys.stderr.write(env("FAKE_UPDATE_SAYS", "gh: Validation Failed") + f" (HTTP {{answer}})\\n")
        sys.exit(1)
elif args[0] == "api":
    print(env("FAKE_HEAD_NOW", ""))
elif args[:2] == ["pr", "comment"]:
    sys.exit(int(env("FAKE_COMMENT_RC", "0")))
"""


def _update_step() -> dict:
    steps = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["merge"]["steps"]
    return next(step for step in steps if step.get("id") == "update")


def _run(tmp_path: Path, *, pat: str = "the-pat", update: str = "202", head_now: str = GATED,
         says: str = "", comment_rc: int = 0, why: str = WHY):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable), encoding="utf-8")
    gh.chmod(0o755)
    log, out = tmp_path / "gh-calls.jsonl", tmp_path / "output.txt"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("FAKE_", "GH_", "GITHUB_"))}
    env.update(PATH=f"{bin_dir}{os.pathsep}{env['PATH']}", AUTOMERGE_TOKEN=pat, DEFAULT_TOKEN="the-default",
               REPO="o/r", PR="930", BRANCH="claude/x", HEAD_SHA=GATED, WHY=why, GITHUB_OUTPUT=str(out),
               FAKE_GH_LOG=str(log), FAKE_UPDATE=update, FAKE_HEAD_NOW=head_now, FAKE_COMMENT_RC=str(comment_rc))
    if says:
        env["FAKE_UPDATE_SAYS"] = says
    done = subprocess.run(["bash", "-e", "-c", _update_step()["run"]], env=env, capture_output=True, text=True,
                          check=False)
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    outputs = dict(line.split("=", 1) for line in out.read_text(encoding="utf-8").splitlines()) if out.exists() else {}
    return done, calls, outputs


def _updates(calls):
    return [c for c in calls if c["args"][0] == "api" and c["args"][-1].startswith("expected_head_sha=")]


def _comments(calls):
    return [c["args"][c["args"].index("--body") + 1] for c in calls if c["args"][:2] == ["pr", "comment"]]


def test_a_stale_green_pr_is_updated_with_the_pat_pinned_to_its_gated_head_and_told_once(tmp_path):
    done, calls, outputs = _run(tmp_path)
    assert done.returncode == 0, done.stderr
    assert outputs == {"updated": "true"}
    (update,) = _updates(calls)
    assert update["args"][:4] == ["api", "-X", "PUT", "repos/o/r/pulls/930/update-branch"]
    assert update["args"][-2:] == ["-f", f"expected_head_sha={GATED}"]
    assert update["token"] == "the-pat"  # a push made with the default token starts no run
    (body,) = _comments(calls)
    assert WHY in body and "had GitHub merge the current `main` into `claude/x`" in body
    assert "git pull --no-rebase" in body  # the agent fetches before pushing again


def test_without_the_pat_nothing_is_updated_and_the_pr_is_told_why(tmp_path):
    done, calls, outputs = _run(tmp_path, pat="")
    assert done.returncode == 0, done.stderr
    assert outputs == {"updated": "false"}
    assert _updates(calls) == []
    (body,) = _comments(calls)
    assert "AUTOMERGE_TOKEN" in body and WHY in body and "Merge the latest `origin/main`" in body
    assert all(c["token"] == "the-default" for c in calls)


def test_a_head_moved_meanwhile_ends_quietly(tmp_path):
    done, calls, outputs = _run(tmp_path, update="422", head_now=NEWER,
                                says="gh: expected head sha didn't match current head ref.")
    assert done.returncode == 0, done.stderr
    assert outputs == {"updated": "false"}
    assert _comments(calls) == []
    assert "moved on" in done.stdout


def test_a_refusal_with_the_head_unmoved_is_a_conflict_and_fails_the_step(tmp_path):
    done, calls, outputs = _run(tmp_path, update="422", says="gh: merge conflict between base and head")
    assert done.returncode != 0
    assert outputs == {"conflict": "true"}
    assert _comments(calls) == []  # the refusal step says it, once
    assert "merge conflict" in done.stdout


@pytest.mark.parametrize("head_now", [GATED, ""], ids=["head-unmoved", "head-unread"])
def test_any_other_failure_fails_the_step_without_calling_it_a_conflict(tmp_path, head_now):
    done, calls, outputs = _run(tmp_path, update="502", head_now=head_now, says="gh: Bad Gateway")
    assert done.returncode != 0
    assert outputs == {}
    assert _comments(calls) == []


def test_a_failed_comment_after_the_update_fails_nothing(tmp_path):
    """The branch was updated; a failed step here would post the refusal comment, which is wrong."""
    done, _calls, outputs = _run(tmp_path, comment_rc=1)
    assert done.returncode == 0, done.stderr
    assert outputs == {"updated": "true"}
    assert "::warning::" in done.stdout


def test_a_verdict_with_no_reason_still_reads_as_a_sentence(tmp_path):
    _done, calls, _outputs = _run(tmp_path, why="")
    (body,) = _comments(calls)
    assert "but its verdict could not be read against the current `main`." in body


def test_the_step_reads_the_verdict_and_the_gated_head():
    env = _update_step()["env"]
    assert env["WHY"] == "${{ steps.verdict.outputs.why }}"
    assert env["HEAD_SHA"] == "${{ github.event.workflow_run.head_sha }}"
    assert env["AUTOMERGE_TOKEN"] == "${{ secrets.AUTOMERGE_TOKEN }}"
    assert env["DEFAULT_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"
