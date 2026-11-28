"""scripts/ci/gate_evidence.sh merges on a gate job that ran green, and on nothing else.

auto-merge.yml asks it whether the triggering `checks` run's `repo harness` job ran and passed.
On 2026-11-10 PR #645's run finished that job green at 13:42:10, the question was asked at
13:42:20 and answered "not green", and the PR sat open until someone re-ran its checks: the
jobs API can answer before a just-finished job's conclusion shows. So an answer that is merely
NOT READY (the job absent, still running, or completed without a conclusion yet) is asked
again over a bounded wait; a SETTLED answer decides at once. The dangerous answer is a wrong
"yes", so a skipped, cancelled or failed gate (a draft PR's run, #124) is "no" with no wait,
and an answer that never settles or a lookup that keeps failing is "unknown": no merge either,
but auto-merge says so on the PR, which would otherwise sit open and green unseen.

A fake ``gh`` stands in for GitHub: each call gets the next answer of a scripted sequence (the
string its ``--jq`` would have produced, or ``None`` for a failed call), the last one repeating.
A fake ``sleep`` records each wait instead of taking it.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "ci" / "gate_evidence.sh"
PREDICATE = '.name == "repo harness"'

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="a bash script CI runs on Linux; the fake gh is a shebang script",
)

FAKE_GH = """#!{python}
import json, os, sys
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
with open(os.environ["FAKE_GH_LOG"], encoding="utf-8") as log:
    n = sum(1 for _ in log)
answers = json.loads(os.environ["FAKE_ANSWERS"])
answer = answers[min(n, len(answers)) - 1]
if answer is None:
    sys.stderr.write("HTTP 502: Bad Gateway\\n")
    sys.exit(1)
print(answer)
"""

FAKE_SLEEP = """#!/usr/bin/env bash
echo "$1" >> "$FAKE_SLEEP_LOG"
"""


def _fakes(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name, body in (("gh", FAKE_GH.format(python=sys.executable)), ("sleep", FAKE_SLEEP)):
        tool = bin_dir / name
        tool.write_text(body, encoding="utf-8")
        tool.chmod(0o755)
    return bin_dir


def _ask(tmp_path: Path, answers: list[str | None]):
    bin_dir = _fakes(tmp_path)
    log, sleeps = tmp_path / "gh-calls.jsonl", tmp_path / "sleeps.txt"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("FAKE_", "GATE_POLL_"))}
    env.update(PATH=f"{bin_dir}{os.pathsep}{env['PATH']}", GH_TOKEN="fake", REPO="o/r")
    env.update(FAKE_GH_LOG=str(log), FAKE_SLEEP_LOG=str(sleeps), FAKE_ANSWERS=json.dumps(answers))
    done = subprocess.run(
        ["bash", str(SCRIPT), "42", PREDICATE], env=env, capture_output=True, text=True, check=False
    )
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    waits = sleeps.read_text(encoding="utf-8").split() if sleeps.exists() else []
    return done, calls, waits


def test_green_at_once_merges_without_waiting(tmp_path):
    done, calls, waits = _ask(tmp_path, ["completed/success"])

    assert done.returncode == 0, done.stderr
    assert done.stdout == "ok=true\n"
    assert len(calls) == 1 and waits == []
    # The triggering run's jobs, filtered by the predicate the workflow passes (the
    # name `automerge-gate-lockstep` reads from the workflow, not from this script).
    assert calls[0][:2] == ["api", "repos/o/r/actions/runs/42/jobs"]
    assert PREDICATE in calls[0][calls[0].index("--jq") + 1]


@pytest.mark.parametrize(
    "not_ready",
    [
        "",  # the job is not listed yet
        "in_progress/null",  # still running, as far as the API knows
        "completed/null",  # completed, but no conclusion yet
    ],
)
def test_an_answer_not_ready_then_green_merges(tmp_path, not_ready):
    """PR #645's case: the first answer is not the finished job's, a later one is."""
    done, calls, waits = _ask(tmp_path, [not_ready, not_ready, "completed/success"])

    assert done.returncode == 0, done.stderr
    assert done.stdout == "ok=true\n"
    assert len(calls) == 3
    assert len(waits) == 2
    # Each answer is in the log, so the next stale read is provable from the run page.
    assert done.stderr.count("gate job") >= 3


def test_an_answer_that_never_settles_leaves_the_pr_open_within_a_bounded_wait(tmp_path):
    done, calls, waits = _ask(tmp_path, ["in_progress/null"])

    assert done.returncode == 0
    assert done.stdout == "ok=unknown\n"
    assert len(calls) == 6
    # Seconds, not minutes: the whole wait is bounded.
    assert len(waits) == 5 and sum(int(w) for w in waits) <= 30
    assert "Leaving the PR open" in done.stderr


@pytest.mark.parametrize("conclusion", ["skipped", "cancelled", "failure", "timed_out"])
def test_a_settled_gate_that_is_not_green_leaves_the_pr_open_at_once(tmp_path, conclusion):
    """A draft PR's run (#124) has the gate SKIPPED: that is final, so no wait."""
    done, calls, waits = _ask(tmp_path, [f"completed/{conclusion}", "completed/success"])

    assert done.returncode == 0
    assert done.stdout == "ok=false\n"
    assert len(calls) == 1 and waits == []
    assert conclusion in done.stderr and "Leaving the PR open" in done.stderr


def test_a_failed_lookup_is_asked_again(tmp_path):
    done, calls, waits = _ask(tmp_path, [None, "completed/success"])

    assert done.stdout == "ok=true\n"
    assert len(calls) == 2 and len(waits) == 1


def test_a_lookup_that_keeps_failing_is_unknown_and_never_fails_the_step(tmp_path):
    """A failed step would post the PR comment about Alembic heads, which would be wrong."""
    done, calls, _ = _ask(tmp_path, [None])

    assert done.returncode == 0
    assert done.stdout == "ok=unknown\n"
    assert len(calls) == 6


def test_the_served_gates_step_runs_this_script_on_the_checked_out_tree():
    """The script must be on disk before the `gates` step, and its stdout is the step's output."""
    import yaml

    workflow = ROOT / ".github" / "workflows" / "auto-merge.yml"
    steps = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]["merge"]["steps"]
    ids = [step.get("id") for step in steps]
    gates = steps[ids.index("gates")]
    checkouts = [i for i, step in enumerate(steps) if str(step.get("uses", "")).startswith("actions/checkout")]

    assert checkouts and checkouts[0] < ids.index("gates")
    assert str(steps[checkouts[0]].get("if") or "").strip() == "steps.find.outputs.pr != ''"
    assert "bash scripts/ci/gate_evidence.sh" in gates["run"]
    assert f"'{PREDICATE}'" in gates["run"]
    assert '>> "$GITHUB_OUTPUT"' in gates["run"]


@pytest.mark.parametrize(
    ("answers", "expected"),
    [(["", "completed/success"], "ok=true\n"), (["completed/skipped"], "ok=false\n"), ([None], "ok=unknown\n")],
)
def test_the_served_gates_step_writes_the_verdict(tmp_path, answers, expected):
    """The step's own `run:` text, run as the runner runs it (`bash -e`) from the checkout."""
    import yaml

    workflow = ROOT / ".github" / "workflows" / "auto-merge.yml"
    steps = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]["merge"]["steps"]
    gates = next(step for step in steps if step.get("id") == "gates")
    bin_dir = _fakes(tmp_path)
    output = tmp_path / "github-output"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("FAKE_", "GATE_POLL_"))}
    env.update(PATH=f"{bin_dir}{os.pathsep}{env['PATH']}", GH_TOKEN="fake", REPO="o/r", RUN_ID="42")
    env.update(FAKE_GH_LOG=str(tmp_path / "gh-calls.jsonl"), FAKE_SLEEP_LOG=str(tmp_path / "sleeps.txt"))
    env.update(FAKE_ANSWERS=json.dumps(answers), GITHUB_OUTPUT=str(output))
    done = subprocess.run(
        ["bash", "-e", "-c", gates["run"]], cwd=ROOT, env=env, capture_output=True, text=True, check=False
    )

    assert done.returncode == 0, done.stderr
    assert output.read_text(encoding="utf-8") == expected


def test_an_unknown_verdict_is_said_on_the_pr_and_nothing_merges():
    """A verdict that never settled merged nothing and said nothing: the PR sat open and green."""
    import yaml

    workflow = ROOT / ".github" / "workflows" / "auto-merge.yml"
    steps = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]["merge"]["steps"]
    said = [step for step in steps if str(step.get("if") or "").strip() == "steps.gates.outputs.ok == 'unknown'"]

    assert len(said) == 1 and 'gh pr comment "$PR"' in said[0]["run"]
    # Every step that leads to the merge waits on a plain `ok=true`, which `unknown` is not.
    gated = [step for step in steps if "steps.gates.outputs.ok" in str(step.get("if") or "") and step not in said]
    assert gated and all(str(step["if"]).strip() == "steps.gates.outputs.ok == 'true'" for step in gated)
    # A comment that fails must not set off `failure()`, whose step says the wrong thing (two heads).
    refusal = [step for step in steps if str(step.get("if") or "").strip().startswith("failure()")]
    assert len(refusal) == 1 and steps.index(refusal[0]) > steps.index(said[0])
    assert said[0].get("continue-on-error") is True
