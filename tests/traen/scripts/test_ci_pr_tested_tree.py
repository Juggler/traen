"""scripts/ci/pr_tested_tree.sh answers "yes" only for the exact tree a green PR run tested.

checks.yml asks it on every push to main: yes means the merge's tree is byte-identical
to one its PR run already passed, so the push runs ruff and the guards instead of
the whole suite again. The dangerous answer is a wrong "yes" — main would ship a tree
nobody tested — so every failure mode below must come out "no": no PR, no green run,
no artifact, a different tree, a lookup that fails. A fake ``gh`` on PATH stands in
for GitHub and records what it was asked.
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
SCRIPT = ROOT / "scripts" / "ci" / "pr_tested_tree.sh"
TREE = "a" * 40
PR_HEAD = "b" * 40
SHA = "c" * 40

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="a bash script CI runs on Linux; the fake gh is a shebang script",
)

#: GitHub, as far as the script can tell: `gh api` answers from the environment (the
#: value its --jq would have produced), `gh run download` writes the artifact file.
FAKE_GH = """#!{python}
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\\n")
env = os.environ.get
if args[0] == "api":
    kind = "pulls" if args[1].endswith("/pulls") else "runs"
    if env("FAKE_FAIL") == kind:
        sys.stderr.write("HTTP 502: Bad Gateway\\n")
        sys.exit(1)
    print(env("FAKE_PR_HEAD", "") if kind == "pulls" else env("FAKE_RUN_ID", ""))
elif args[:2] == ["run", "download"]:
    if env("FAKE_TESTED_TREE") is None:
        sys.stderr.write("no artifact matches any of the names or patterns provided\\n")
        sys.exit(1)
    out = args[args.index("--dir") + 1]
    with open(os.path.join(out, "tested-tree.txt"), "w", encoding="utf-8") as fh:
        fh.write(env("FAKE_TESTED_TREE") + "\\n")
"""


def _ask(tmp_path: Path, **github: str):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable), encoding="utf-8")
    gh.chmod(0o755)
    log = tmp_path / "gh-calls.jsonl"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("FAKE_", "GITHUB_SERVER_URL"))}
    env.update(PATH=f"{bin_dir}{os.pathsep}{env['PATH']}", GH_TOKEN="fake", REPO="o/r", SHA=SHA)
    env.update(FAKE_GH_LOG=str(log), **github)
    done = subprocess.run(["bash", str(SCRIPT), TREE], env=env, capture_output=True, text=True, check=False)
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    return done, calls


def test_the_tree_the_pr_run_tested_is_a_yes_naming_that_run(tmp_path):
    done, calls = _ask(tmp_path, FAKE_PR_HEAD=PR_HEAD, FAKE_RUN_ID="77", FAKE_TESTED_TREE=TREE)

    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "https://github.com/o/r/actions/runs/77"
    pulls, runs, download = calls
    assert pulls[1] == f"repos/o/r/commits/{SHA}/pulls"
    # The PR's own green run of THIS workflow, found by the PR head it tested.
    assert runs[1].startswith("repos/o/r/actions/workflows/checks.yml/runs?")
    assert f"head_sha={PR_HEAD}" in runs[1] and "event=pull_request" in runs[1] and "status=success" in runs[1]
    assert download[:3] == ["run", "download", "77"] and download[download.index("--name") + 1] == "tested-tree"


def test_a_different_tree_is_a_no(tmp_path):
    """main moved between the PR's run and the merge — exactly when the suite must run."""
    done, _ = _ask(tmp_path, FAKE_PR_HEAD=PR_HEAD, FAKE_RUN_ID="77", FAKE_TESTED_TREE="d" * 40)

    assert done.returncode == 1
    assert done.stdout == ""
    assert "d" * 40 in done.stderr and TREE in done.stderr


def test_a_run_without_the_artifact_is_a_no(tmp_path):
    done, _ = _ask(tmp_path, FAKE_PR_HEAD=PR_HEAD, FAKE_RUN_ID="77")

    assert done.returncode == 1
    assert "no tested-tree artifact" in done.stderr


def test_a_push_that_merged_no_pr_is_a_no_and_asks_nothing_more(tmp_path):
    done, calls = _ask(tmp_path, FAKE_PR_HEAD="")

    assert done.returncode == 1
    assert len(calls) == 1
    assert "not the merge of a pull request" in done.stderr


def test_a_pr_head_with_no_green_run_is_a_no(tmp_path):
    done, calls = _ask(tmp_path, FAKE_PR_HEAD=PR_HEAD, FAKE_RUN_ID="")

    assert done.returncode == 1
    assert [c[0] for c in calls] == ["api", "api"]  # nothing downloaded


@pytest.mark.parametrize("failing", ["pulls", "runs"])
def test_a_failed_lookup_is_a_no_never_a_yes(tmp_path, failing):
    done, _ = _ask(tmp_path, FAKE_PR_HEAD=PR_HEAD, FAKE_RUN_ID="77", FAKE_TESTED_TREE=TREE, FAKE_FAIL=failing)

    assert done.returncode == 1
    assert done.stdout == ""
    assert "could not" in done.stderr
