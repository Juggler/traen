"""infra.yml's nightly drift job keeps ONE `infra-drift` issue, and a plan that cannot run opens it.

The job promised the issue as its alarm, but its issue step ran only after a plan that succeeded:
a failed init or plan (an expired or rotated deployer key, a provider error, a lock held past its
timeout) ended the job first, and a red scheduled run tells only the cron's last editor. So the
step now runs on every outcome but a cancel, and scripts/ci/drift_issue.sh maps the plan's exit
code (empty when the plan never ran) onto track_issue.sh. A fake ``gh`` records every call.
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

from tests.traen.scripts.test_ci_track_issue import FAKE_GH, RUN_URL

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "ci" / "drift_issue.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "infra.yml"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="a bash script CI runs on Linux; the fake gh is a shebang script",
)

PLAN = """\
scaleway_secret.x: Refreshing state... [id=fr-par/abc]

  # scaleway_container.app will be updated in-place
  ~ resource "scaleway_container" "app" {
      ~ environment_variables = {
          ~ "TZ" = "Europe/Copenhagen" -> "UTC"
        }
    }

Plan: 0 to add, 1 to change, 0 to destroy.
"""


def _drift(tmp_path: Path, code: str, *, open_issue: str = "", plan: str | None = PLAN):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable), encoding="utf-8")
    gh.chmod(0o755)
    log = tmp_path / "gh-calls.jsonl"
    plan_file = tmp_path / "drift.txt"
    if plan is not None:
        plan_file.write_text(plan, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("FAKE_GH_")}
    env.update(PATH=f"{bin_dir}{os.pathsep}{env['PATH']}", GH_TOKEN="fake", REPO="o/r", RUN_URL=RUN_URL,
               FAKE_GH_LOG=str(log), FAKE_GH_OPEN_ISSUE=open_issue)
    done = subprocess.run(["bash", str(SCRIPT), code, str(plan_file)], env=env, capture_output=True, text=True,
                          check=False)
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    assert done.returncode == 0, done.stderr
    return calls


def _verbs(calls):
    return [call["args"][:2] for call in calls]


def test_a_clean_plan_closes_the_issue(tmp_path):
    calls = _drift(tmp_path, "0", open_issue="9")
    assert _verbs(calls) == [["issue", "list"], ["issue", "close"]]
    assert calls[0]["args"][calls[0]["args"].index("--label") + 1] == "infra-drift"


def test_drift_names_the_changed_resources_and_never_their_values(tmp_path):
    calls = _drift(tmp_path, "2")
    assert _verbs(calls) == [["issue", "list"], ["label", "create"], ["issue", "create"]]
    body = calls[-1]["stdin"]
    assert "# scaleway_container.app will be updated in-place" in body
    assert "Plan: 0 to add, 1 to change, 0 to destroy." in body
    assert "Europe/Copenhagen" not in body and "Refreshing" not in body
    assert RUN_URL in body


@pytest.mark.parametrize("code", ["1", ""])
def test_a_plan_that_could_not_run_opens_the_issue_without_its_output(tmp_path, code):
    """1: the plan failed. Empty: init failed, so the plan step never wrote a code."""
    calls = _drift(tmp_path, code, plan="Error: failed to get shared config profile, token=xyz\n" if code else None)
    assert _verbs(calls) == [["issue", "list"], ["label", "create"], ["issue", "create"]]
    body = calls[-1]["stdin"]
    assert "could not run" in body and RUN_URL in body
    assert "token=xyz" not in body


def test_the_issue_step_runs_after_a_failed_plan_and_reads_its_code():
    steps = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["drift"]["steps"]
    ids = [step.get("id") for step in steps]
    issue = next(step for step in steps if "drift_issue.sh" in str(step.get("run") or ""))

    assert steps.index(issue) > ids.index("plan")
    assert str(issue.get("if")).replace(" ", "") == "${{!cancelled()}}"
    assert issue["env"]["CODE"] == "${{ steps.plan.outputs.code }}"
    assert issue["run"].strip() == 'bash scripts/ci/drift_issue.sh "$CODE" drift.txt'
