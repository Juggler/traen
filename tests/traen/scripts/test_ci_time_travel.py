"""time-travel.yml keeps its `time-bomb` issue honest, on a runner that has its Postgres.

Two ways the canary went blind with nothing red: ubuntu-latest became the 26.04 image in November
2026, which has no PostgreSQL 16, so every run died before its suite; and from 2026-11-16 (or
earlier) a run whose suite never ran filed no issue, so it stayed blind for a week. The issue step
runs here as GitHub runs it (its own ``run:`` under ``bash -e``), with track_issue.sh stubbed to
record its arguments and body.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "time-travel.yml"


def _job() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["canary"]


def _issue_step() -> dict:
    return next(step for step in _job()["steps"] if "track_issue.sh" in str(step.get("run") or ""))


def test_the_canary_runs_on_the_image_that_ships_its_postgres():
    start = next(step for step in _job()["steps"] if "pg_ctl" in str(step.get("run") or ""))
    assert "/usr/lib/postgresql/16/bin/pg_ctl" in start["run"]
    assert _job()["runs-on"] == "ubuntu-24.04"


def _issue(tmp_path: Path, *, outcome: str, job_status: str) -> tuple[subprocess.CompletedProcess, str]:
    stub = tmp_path / "scripts" / "ci" / "track_issue.sh"
    stub.parent.mkdir(parents=True)
    calls = tmp_path / "calls"
    stub.write_text(f'printf "%s|%s\\n" "$1" "$3" >> {calls}\ncat "$4" >> {calls}\n', encoding="utf-8")
    env = {**os.environ, "OUTCOME": outcome, "JOB_STATUS": job_status, "FAKE": "2026-11-30 23:15 UTC",
           "RUN_URL": "https://example.invalid/run", "RUNNER_TEMP": str(tmp_path)}
    done = subprocess.run(["bash", "-e", "-c", _issue_step()["run"]], env=env, cwd=tmp_path, capture_output=True,
                          text=True, check=False)
    assert done.returncode == 0, done.stderr
    return done, calls.read_text(encoding="utf-8") if calls.exists() else ""


needs_bash = pytest.mark.skipif(
    not sys.platform.startswith("linux") or shutil.which("bash") is None,
    reason="the step is bash, as on CI's Linux runner",
)


@needs_bash
def test_a_suite_that_never_ran_after_a_failed_step_files_the_probe_red(tmp_path):
    assert _issue_step()["env"]["JOB_STATUS"] == "${{ job.status }}"
    _done, calls = _issue(tmp_path, outcome="skipped", job_status="failure")
    assert calls.startswith("time-bomb|red\n")
    assert "could not run the suite" in calls and "2026-11-30 23:15 UTC" in calls


@needs_bash
def test_a_cancelled_run_gives_no_verdict(tmp_path):
    done, calls = _issue(tmp_path, outcome="cancelled", job_status="cancelled")
    assert calls == "" and "no verdict" in done.stdout


@needs_bash
def test_a_red_suite_files_its_failures_and_a_green_one_closes_the_issue(tmp_path):
    (tmp_path / "red").mkdir()
    (tmp_path / "red" / "pytest.log").write_text("FAILED tests/traen/x.py::test_y - boom\n", encoding="utf-8")
    _done, calls = _issue(tmp_path / "red", outcome="failure", job_status="failure")
    assert calls.startswith("time-bomb|red\n") and "FAILED tests/traen/x.py::test_y" in calls
    (tmp_path / "green").mkdir()
    _done, calls = _issue(tmp_path / "green", outcome="success", job_status="success")
    assert calls.startswith("time-bomb|green\n")
