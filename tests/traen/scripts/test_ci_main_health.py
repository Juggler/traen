"""`main health` keeps two alarms apart: `main-red` for the gate, `deploy-red` for production.

One `main-red` label once covered both "the gate is red" and "production did not get main". A
run that deploys nothing (then a nightly suite; now a prose-only merge) goes green whenever the
harness passes, so it closed the issue a failed deploy had opened that afternoon while production
stayed on the old image. Now each
label hears only its own job (scripts/ci/main_health.sh): the gate's result opens and closes
`main-red`; a failed deploy opens `deploy-red` and only a deploy that rolled closes it; the
TEST-006 dispatch, whose deploy fails by design, says nothing about production.

A fake ``gh`` (track_issue.sh's test's) records every call, by label.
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
SCRIPT = ROOT / "scripts" / "ci" / "main_health.sh"
CHECKS = ROOT / ".github" / "workflows" / "checks.yml"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="a bash script CI runs on Linux; the fake gh is a shebang script",
)


def _health(tmp_path: Path, *, harness: str, deploy: str, roll: str = "", forced: str = "", open_issue: str = "7",
            event: str = "push", report: str | None = None):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable), encoding="utf-8")
    gh.chmod(0o755)
    log = tmp_path / "gh-calls.jsonl"
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    if report is not None:
        (work / "harness-report-guards.md").write_text(report, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("FAKE_GH_")}
    env.update(PATH=f"{bin_dir}{os.pathsep}{env['PATH']}", GH_TOKEN="fake", REPO="o/r", RUN_URL=RUN_URL,
               FAKE_GH_LOG=str(log), FAKE_GH_OPEN_ISSUE=open_issue, EVENT=event, SHA="c" * 40,
               HARNESS=harness, DEPLOY=deploy, ROLL=roll, FORCED=forced)
    done = subprocess.run(["bash", str(SCRIPT)], cwd=work, env=env, capture_output=True, text=True, check=False)
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    return done, calls


def _moves(calls: list[dict]) -> dict[str, list[str]]:
    """Per label, the writes made to its issue (`comment`/`create` on red, `close` on green)."""
    moves: dict[str, list[str]] = {}
    label = None
    for call in calls:
        args = call["args"]
        if args[:2] == ["issue", "list"]:
            label = args[args.index("--label") + 1]
            moves.setdefault(label, [])
        elif args[0] == "issue":
            moves[label].append(args[1])
    return moves


def test_a_run_that_deploys_nothing_does_not_close_the_deploy_alarm(tmp_path):
    """The incident: a green run whose deploy was skipped closed what a failed deploy opened."""
    done, calls = _health(tmp_path, harness="success", deploy="skipped")
    assert done.returncode == 0, done.stderr
    assert _moves(calls) == {"main-red": ["close"]}


def test_a_failed_deploy_opens_the_deploy_alarm_and_leaves_the_gate_s_alone(tmp_path):
    done, calls = _health(tmp_path, harness="success", deploy="failure", roll="true", open_issue="")
    assert done.returncode == 0, done.stderr
    assert _moves(calls) == {"main-red": [], "deploy-red": ["create"]}
    body = calls[-1]["stdin"]
    assert "deploy to scaleway **failure**" in body and RUN_URL in body


def test_only_a_deploy_that_rolled_closes_the_deploy_alarm(tmp_path):
    done, calls = _health(tmp_path, harness="success", deploy="success", roll="true")
    assert done.returncode == 0, done.stderr
    assert _moves(calls) == {"main-red": ["close"], "deploy-red": ["close"]}


def test_a_dispatch_that_rolled_nothing_says_nothing_about_production(tmp_path):
    done, calls = _health(tmp_path, harness="success", deploy="success", roll="false", event="workflow_dispatch")
    assert done.returncode == 0, done.stderr
    assert _moves(calls) == {"main-red": ["close"]}


def test_the_forced_failure_dispatch_opens_no_deploy_alarm(tmp_path):
    done, calls = _health(tmp_path, harness="success", deploy="failure", roll="true", forced="true",
                          event="workflow_dispatch")
    assert done.returncode == 0, done.stderr
    assert _moves(calls) == {"main-red": ["close"]}


def test_a_red_gate_opens_main_red_with_the_harness_reports(tmp_path):
    done, calls = _health(tmp_path, harness="failure", deploy="skipped", open_issue="", report="## ruff: FAIL\n")
    assert done.returncode == 0, done.stderr
    assert _moves(calls) == {"main-red": ["create"]}
    body = calls[-1]["stdin"]
    assert "repo harness **failure**" in body and "## ruff: FAIL" in body and RUN_URL in body


@pytest.mark.parametrize("harness", ["cancelled", "skipped"])
def test_a_gate_that_did_not_finish_says_nothing(tmp_path, harness):
    done, calls = _health(tmp_path, harness=harness, deploy="skipped")
    assert done.returncode == 0, done.stderr
    assert calls == []


def test_the_served_step_hands_the_script_every_result():
    job = yaml.safe_load(CHECKS.read_text(encoding="utf-8"))["jobs"]["main-health"]
    (step,) = [step for step in job["steps"] if "main_health.sh" in str(step.get("run") or "")]
    assert job["needs"] == ["repo-harness", "deploy"]
    assert step["env"]["HARNESS"] == "${{ needs.repo-harness.result }}"
    assert step["env"]["DEPLOY"] == "${{ needs.deploy.result }}"
    assert step["env"]["ROLL"] == "${{ needs.deploy.outputs.roll }}"
    assert step["env"]["FORCED"] == "${{ inputs.force_failed_migration }}"
