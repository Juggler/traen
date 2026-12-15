"""A push to main deploys whatever changed since the commit production runs.

`checks.yml` gives main one concurrency group that keeps ONE pending run, and a newer push
replaces it. On 2026-11-10 #646 (Dockerfile, pyproject.toml, uv.lock) merged, its run was still
pending when #648 (wiki only) merged and replaced it, and the replacing run's deploy filter
compared with its own push's `before`, saw wiki files and deployed nothing. Production stayed on
the old image. So the `changes` job's `deployed` step asks production which commit it runs
(`commit` in GET /health) and hands it to the `app` filter as `base`. Any doubt gives an empty
base, the push's own diff, and the step never fails the run.

The step runs as CI runs it (`bash -e`), in a real git repository, with `curl` stubbed to answer
as production would.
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

CHECKS = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "checks.yml"


def _changes_steps() -> list[dict]:
    return yaml.safe_load(CHECKS.read_text(encoding="utf-8"))["jobs"]["changes"]["steps"]


def _deployed() -> dict:
    return next(step for step in _changes_steps() if step.get("id") == "deployed")


def test_the_app_filter_compares_with_what_the_deployed_step_found_on_a_push():
    steps = _changes_steps()
    ids = [step.get("id") for step in steps]
    found = _deployed()
    assert ids.index("deployed") < ids.index("filter")
    assert str(found.get("if")).strip() == "github.event_name == 'push'"
    assert found.get("continue-on-error") is True
    assert steps[ids.index("filter")]["with"]["base"] == "${{ steps.deployed.outputs.base }}"


def _git(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_CONFIG_GLOBAL": os.devnull}
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


def _ask(tmp_path: Path, answer: str | None) -> tuple[str, str]:
    """The step's `base=` line, with production answering ``answer`` (None: no answer), and the
    commit the repository's first parent is."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    for name in ("deployed", "wiki"):
        (repo / name).write_text(name, encoding="utf-8")
        _git(repo, "add", name)
        _git(repo, "commit", "-q", "-m", name)
    deployed = _git(repo, "rev-parse", "HEAD^")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    curl = bin_dir / "curl"
    body = "exit 7\n" if answer is None else f"cat <<'BODY'\n{answer.replace('DEPLOYED', deployed)}\nBODY\n"
    curl.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
    curl.chmod(0o755)
    output = tmp_path / "github-output"
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "GITHUB_OUTPUT": str(output)}
    done = subprocess.run(["bash", "-e", "-c", _deployed()["run"]], cwd=repo, env=env,
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    return output.read_text(encoding="utf-8"), deployed


needs_bash = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None or shutil.which("jq") is None,
    reason="a bash step CI runs on Linux, reading the answer with jq",
)


@needs_bash
@pytest.mark.parametrize("status", ["ok", "unavailable"])
def test_the_base_is_the_commit_production_reports(tmp_path, status):
    """A 503 still names the running image: the database is down, not the deploy."""
    out, deployed = _ask(tmp_path, json.dumps({"status": status, "commit": "DEPLOYED"}))
    assert out == f"base={deployed}\n"


@needs_bash
@pytest.mark.parametrize("answer", [
    None,
    "<html>bad gateway</html>",
    json.dumps({"status": "ok", "commit": "unknown"}),
    json.dumps({"status": "ok", "commit": "f" * 40}),
], ids=["no-answer", "not-json", "unknown-build", "commit-not-in-clone"])
def test_any_doubt_leaves_the_base_empty(tmp_path, answer):
    out, _ = _ask(tmp_path, answer)
    assert out == "base=\n"
