"""A dispatch main has moved past rolls nothing; a push run, and the rollback, always roll.

checks.yml's dispatch runs in a group of its own beside main's push runs. A merge landing while
a dispatch's gate ran could deploy first, and the dispatch's older image then rolled over it, with
every run green (and last_deployed_sha.sh reading the newer run as what production had). So the
deploy job's first step, inside the `scaleway-deploy` group, asks scripts/ci/deploy_current.sh
whether to roll, and every later step waits on the answer. A push run is never asked about main:
re-running an older push run on purpose is how a rollback is done (wiki/operations.md).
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
SCRIPT = ROOT / "scripts" / "ci" / "deploy_current.sh"
CHECKS = ROOT / ".github" / "workflows" / "checks.yml"
SHA = "a" * 40
NEWER = "b" * 40

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="a bash script CI runs on Linux; the fake gh is a shebang script",
)

#: Answers `gh api repos/o/r/commits/main --jq .sha` with FAKE_HEAD (`<empty>`: an empty line),
#: or fails when it is unset.
FAKE_GH = """#!{python}
import json, os, sys
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
if not os.environ.get("FAKE_HEAD"):
    sys.stderr.write("HTTP 502: Bad Gateway\\n")
    sys.exit(1)
print(os.environ["FAKE_HEAD"].replace("<empty>", ""))
"""


def _ask(tmp_path: Path, event: str, head: str | None, script: str | None = None):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable), encoding="utf-8")
    gh.chmod(0o755)
    log = tmp_path / "gh-calls.jsonl"
    output = tmp_path / "github-output"
    env = {k: v for k, v in os.environ.items() if not k.startswith("FAKE_")}
    env.update(PATH=f"{bin_dir}{os.pathsep}{env['PATH']}", GH_TOKEN="fake", REPO="o/r", EVENT=event, SHA=SHA,
               FAKE_GH_LOG=str(log), FAKE_HEAD=head or "", GITHUB_OUTPUT=str(output))
    command = ["bash", "-e", "-c", script] if script else ["bash", str(SCRIPT)]
    done = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    return done, calls, output


def test_a_dispatch_of_main_s_head_rolls(tmp_path):
    done, calls, _ = _ask(tmp_path, "workflow_dispatch", SHA)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "roll=true\n"
    assert calls == [["api", "repos/o/r/commits/main", "--jq", ".sha"]]


def test_a_dispatch_main_has_moved_past_rolls_nothing(tmp_path):
    done, _, _ = _ask(tmp_path, "workflow_dispatch", NEWER)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "roll=false\n"
    assert "::notice::" in done.stderr and NEWER[:12] in done.stderr


def test_a_dispatch_that_cannot_read_main_rolls_nothing_and_goes_red(tmp_path):
    done, _, _ = _ask(tmp_path, "workflow_dispatch", None)
    assert done.returncode == 1
    assert done.stdout == ""
    assert "::error::" in done.stderr


@pytest.mark.parametrize("answer", ["<empty>", "null", "main", SHA[:12]])
def test_a_dispatch_whose_head_answer_is_no_sha_rolls_nothing_and_goes_red(tmp_path, answer):
    """An answer that exits 0 but names no commit is a doubt, not a main that moved on."""
    done, _, _ = _ask(tmp_path, "workflow_dispatch", answer)
    assert done.returncode == 1
    assert done.stdout == ""
    assert "::error::" in done.stderr


def test_a_push_run_rolls_without_asking_so_a_rollback_re_run_still_rolls(tmp_path):
    """Re-running an older push run deploys that older commit on purpose; main is not asked."""
    done, calls, _ = _ask(tmp_path, "push", NEWER)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "roll=true\n"
    assert calls == []


# --- the workflow wiring --------------------------------------------------------------------


def _deploy() -> dict:
    return yaml.safe_load(CHECKS.read_text(encoding="utf-8"))["jobs"]["deploy"]


def test_the_check_runs_first_inside_the_deploy_group_and_gates_every_later_step():
    job = _deploy()
    steps = job["steps"]
    ids = [step.get("id") for step in steps]
    current = ids.index("current")

    assert job["concurrency"] == {"group": "scaleway-deploy", "cancel-in-progress": False}
    assert [str(step.get("uses", "")).split("@")[0] for step in steps[:current]] == ["actions/checkout"]
    assert "if" not in steps[current]
    for step in steps[current + 1:]:
        assert str(step.get("if")).strip() == "steps.current.outputs.roll == 'true'", step
    assert job["outputs"]["roll"] == "${{ steps.current.outputs.roll }}"


@pytest.mark.parametrize(("event", "head", "expected"), [
    ("workflow_dispatch", SHA, "roll=true\n"),
    ("workflow_dispatch", NEWER, "roll=false\n"),
    ("push", None, "roll=true\n"),
])
def test_the_served_step_writes_the_answer(tmp_path, event, head, expected):
    current = next(step for step in _deploy()["steps"] if step.get("id") == "current")
    assert current["env"]["EVENT"] == "${{ github.event_name }}" and current["env"]["SHA"] == "${{ github.sha }}"
    done, _, output = _ask(tmp_path, event, head, script=current["run"])
    assert done.returncode == 0, done.stderr
    assert output.read_text(encoding="utf-8") == expected
