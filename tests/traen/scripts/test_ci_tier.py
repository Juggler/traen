"""checks.yml's `tier` step skips the suite only for a change of prose the suite never reads.

The dangerous answer is a wrong fast tier: code would merge with only ruff and the guards run on
it. So the step takes the fast tier only when every file the PR (or push) changes is README.md,
CLAUDE.md, AGENTS.md, WORKLOG.md or under science/, exactly those paths, and nothing deploys;
every doubt (no diff to read, a dispatch) is the whole gate. Before this step the tier was a
paths-filter whose exclusions never subtracted (#170: always full until a probe PR showed it).

The step runs as CI runs it (`bash -e`), in a real git repository whose HEAD is the change.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

CHECKS = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "checks.yml"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None, reason="a bash step CI runs on Linux"
)


def _git(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_CONFIG_GLOBAL": os.devnull}
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


def _full(tmp_path: Path, change: list[str], *, event: str = "pull_request", app: str = "false",
          before: str | None = None) -> str:
    """The `full=` the served step writes when HEAD changes ``change`` over its parent."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "base").write_text("base", encoding="utf-8")
    _git(repo, "add", "base")
    _git(repo, "commit", "-q", "-m", "base")
    parent = _git(repo, "rev-parse", "HEAD")
    for path in change:
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text("changed", encoding="utf-8")
        _git(repo, "add", path)
    _git(repo, "commit", "-q", "-m", "change")
    step = next(step for step in yaml.safe_load(CHECKS.read_text(encoding="utf-8"))["jobs"]["changes"]["steps"]
                if step.get("id") == "tier")
    output = tmp_path / "github-output"
    env = {**os.environ, "APP": app, "EVENT": event, "BEFORE": parent if before is None else before,
           "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(tmp_path / "summary")}
    done = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=repo, env=env, capture_output=True, text=True,
                          check=False)
    assert done.returncode == 0, done.stderr
    return dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())["full"]


@pytest.mark.parametrize("change", [
    ["WORKLOG.md"], ["science/evidence.md", "science/sources/a-2026-note.md"], ["AGENTS.md", "CLAUDE.md", "README.md"],
], ids=["worklog", "science", "root-guides"])
@pytest.mark.parametrize("event", ["pull_request", "push"])
def test_a_prose_only_change_takes_the_fast_tier(tmp_path, change, event):
    assert _full(tmp_path, change, event=event) == "false"


@pytest.mark.parametrize("change", [
    ["traen/cli.py"], [".github/workflows/checks.yml"], ["WORKLOG.md", "tests/traen/test_x.py"],
    # Anchored and exact: look-alikes run the suite.
    ["docs/WORKLOG.md"], ["WORKLOG.md.bak"], ["traen/science/rule.py"], ["science-data/x.md"],
], ids=["code", "workflow", "prose-riding-with-a-test", "worklog-elsewhere", "worklog-backup",
        "science-package", "science-prefixed"])
def test_a_change_touching_anything_else_runs_the_whole_gate(tmp_path, change):
    assert _full(tmp_path, change) == "true"


@pytest.mark.parametrize("kwargs", [
    {"app": "true"}, {"event": "workflow_dispatch"}, {"event": "push", "before": "0" * 40},
], ids=["a-deploy", "a-dispatch", "an-unreadable-before"])
def test_a_deploy_or_a_doubt_runs_the_whole_gate_even_for_prose(tmp_path, kwargs):
    assert _full(tmp_path, ["WORKLOG.md"], **kwargs) == "true"
