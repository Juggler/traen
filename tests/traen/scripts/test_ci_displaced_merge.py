"""A green PR whose auto-merge run was displaced while it waited still merges.

auto-merge.yml merges one PR at a time, and GitHub keeps ONE waiting run per concurrency group:
a third green PR arriving while one merges and one waits cancels the waiting run, and its PR sat
open and green with nothing to say so. After each merge job that ran, the `displaced` job
re-runs the oldest such run (scripts/ci/rerun_displaced_merge.sh), which asks every question again
with its own event. One per merge, outside the group, never failing the job. A displaced run ran
no step; one a person cancelled after its merge job started is left cancelled.

A fake ``gh`` serves the runs listing and each run's jobs through the script's own --jq (real jq)
and records each re-run.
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

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "ci" / "rerun_displaced_merge.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "auto-merge.yml"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None or shutil.which("jq") is None,
    reason="a bash script CI runs on Linux; the fake gh is a shebang script and reads --jq through jq",
)

FAKE_GH = """#!{python}
import json, os, subprocess, sys
args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\\n")
fails = os.environ.get("FAKE_FAIL", "")
if args[0] == "api":
    path = next(arg for arg in args if arg.startswith("repos/"))
    kind = "jobs" if path.endswith("/jobs") else "list"
    if fails == kind:
        sys.stderr.write("HTTP 502: Bad Gateway\\n")
        sys.exit(1)
    jq = args[args.index("--jq") + 1]
    if kind == "list":
        doc = {{"workflow_runs": json.loads(os.environ["FAKE_RUNS"])}}
    else:
        run_id = path.split("/runs/")[1].split("/")[0]
        doc = json.loads(os.environ.get("FAKE_JOBS", "{{}}")).get(run_id, {{"jobs": [
            {{"name": "merge", "conclusion": "cancelled", "steps": []}},
            {{"name": "re-run a displaced merge", "conclusion": "skipped", "steps": []}}]}})
    sys.stdout.write(subprocess.run(["jq", "-r", jq], input=json.dumps(doc), text=True, capture_output=True,
                                    check=True).stdout)
elif args[:2] == ["run", "rerun"] and fails == "rerun":
    sys.stderr.write("HTTP 403: Resource not accessible by integration\\n")
    sys.exit(1)
"""


def _run(run_id: int, created: str, event: str = "workflow_run") -> dict:
    return {"id": run_id, "created_at": created, "event": event, "conclusion": "cancelled"}


def _sweep(tmp_path: Path, runs: list[dict], fail: str = "", jobs: dict | None = None):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable), encoding="utf-8")
    gh.chmod(0o755)
    log = tmp_path / "gh-calls.jsonl"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("FAKE_", "LOOKBACK_"))}
    env.update(PATH=f"{bin_dir}{os.pathsep}{env['PATH']}", GH_TOKEN="fake", REPO="o/r",
               FAKE_GH_LOG=str(log), FAKE_RUNS=json.dumps(runs), FAKE_FAIL=fail, FAKE_JOBS=json.dumps(jobs or {}))
    done = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, check=False)
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    assert done.returncode == 0, done.stderr  # never fails the job
    return done, calls


def _reruns(calls: list[list[str]]) -> list[str]:
    return [call[2] for call in calls if call[:2] == ["run", "rerun"]]


def test_the_oldest_displaced_run_is_re_run_and_only_that_one(tmp_path):
    runs = [_run(30, "2026-11-28T10:05:00Z"), _run(10, "2026-11-28T10:01:00Z"), _run(20, "2026-11-28T10:03:00Z")]
    done, calls = _sweep(tmp_path, runs)

    assert _reruns(calls) == ["10"]
    assert calls[-1] == ["run", "rerun", "10", "--repo", "o/r"]
    listing = calls[0]
    assert listing[:4] == ["api", "-X", "GET", "repos/o/r/actions/workflows/auto-merge.yml/runs"]
    assert "status=cancelled" in listing
    assert any(arg.startswith("created=>=20") for arg in listing)  # a day back, not all history
    assert "displaced" in done.stdout


def test_a_run_of_another_event_is_left_alone(tmp_path):
    _, calls = _sweep(tmp_path, [_run(10, "2026-11-28T10:01:00Z", event="workflow_dispatch")])
    assert _reruns(calls) == []


def test_nothing_displaced_re_runs_nothing(tmp_path):
    done, calls = _sweep(tmp_path, [])
    assert _reruns(calls) == []
    assert "No auto-merge run was displaced" in done.stdout


@pytest.mark.parametrize("fail", ["list", "jobs", "rerun"])
def test_a_failed_call_is_reported_and_left_to_the_next_merge(tmp_path, fail):
    done, calls = _sweep(tmp_path, [_run(10, "2026-11-28T10:01:00Z")], fail=fail)
    assert "::warning::" in done.stderr
    if fail == "jobs":
        assert _reruns(calls) == []  # never re-run on a doubt


def _merging(conclusion: str = "cancelled") -> dict:
    """The jobs of a run a person cancelled mid-merge: the merge job got a runner and ran steps."""
    steps = [{"name": "Set up job", "conclusion": "success"}, {"name": "Squash-merge the green PR",
                                                              "conclusion": conclusion}]
    return {"jobs": [{"name": "merge", "conclusion": "cancelled", "steps": steps},
                     {"name": "re-run a displaced merge", "conclusion": "skipped", "steps": []}]}


def test_a_run_cancelled_after_its_merge_started_is_left_cancelled(tmp_path):
    """Cancelling a merge in progress on purpose stays cancelled; the next displaced run is re-run."""
    runs = [_run(10, "2026-11-28T10:01:00Z"), _run(20, "2026-11-28T10:03:00Z")]
    done, calls = _sweep(tmp_path, runs, jobs={"10": _merging()})

    assert _reruns(calls) == ["20"]
    assert "run 10 was cancelled after its merge job started" in done.stdout


def test_only_runs_cancelled_mid_merge_re_runs_nothing(tmp_path):
    done, calls = _sweep(tmp_path, [_run(10, "2026-11-28T10:01:00Z")], jobs={"10": _merging()})
    assert _reruns(calls) == []
    assert "No auto-merge run was displaced" in done.stdout


def test_the_job_runs_after_every_merge_job_that_ran_outside_its_group():
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    job = jobs["displaced"]
    condition = str(job["if"]).replace(" ", "")

    assert job["needs"] == "merge"
    assert "!cancelled()" in condition  # with no status function the implicit success() skips a refusal
    assert "needs.merge.result=='success'" in condition and "needs.merge.result=='failure'" in condition
    assert "concurrency" not in job
    assert job["permissions"] == {"contents": "read", "actions": "write"}
    assert any("bash scripts/ci/rerun_displaced_merge.sh" in str(step.get("run") or "") for step in job["steps"])
    # The merge job keeps its one group and never cancels a merge in progress.
    assert jobs["merge"]["concurrency"] == {"group": "auto-merge", "cancel-in-progress": False}
