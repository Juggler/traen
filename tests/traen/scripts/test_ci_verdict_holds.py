"""scripts/ci/verdict_holds.sh lets a green PR merge only when its run's verdict holds for the current `main`.

A green `checks` run tested GitHub's merge of the PR into `main` as `main` was when the run started;
auto-merge lands it on `main` as it is now. When `main` has moved since in a way the suite can see,
the verdict says nothing about the merged code: two PRs green side by side each passed without the
other, and the second to land turned `main` red after its merge. So the merge job reads the run's
`tested-merge` record (checks.yml's `repo harness` keeps one for every green PR run) against the
merge `merge_into_main.sh` just made, and answers `holds=true` only when the suite saw that code:
the run was fast tier, or the merged tree is the tested one, or `main` changed only paths the suite
never reads since the tested base. The dangerous answer is a wrong `true` (a red `main`); every
doubt is `false` (one more run).

Run as CI runs it: `merge_into_main.sh` in a shallow clone of a real (local) origin first, then this
script on the tree it leaves, with a record written as checks.yml writes it. GitHub's tested merge
is `git merge-tree` of the recorded base and the gated head.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests.traen.scripts.test_ci_gate_filter import GATED_CHANGES, INERT_CHANGES
from tests.traen.scripts.test_ci_merge_into_main import _GIT_ENV, PR, Origin, _commit, _git
from tests.traen.scripts.test_ci_merge_into_main import _run as _merge_into_main

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "ci" / "verdict_holds.sh"
CHECKS = ROOT / ".github" / "workflows" / "checks.yml"
AUTO_MERGE = ROOT / ".github" / "workflows" / "auto-merge.yml"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None or shutil.which("git") is None,
    reason="a bash step CI runs on Linux, over git",
)


def _tested_tree(repo: Path, base: str, head: str) -> str:
    """The tree of GitHub's merge of ``head`` into ``base``: what the PR run tested."""
    return _git(repo, "merge-tree", "--write-tree", base, head).splitlines()[0]


def _record(tmp_path: Path, **fields: str) -> Path:
    path = tmp_path / "record" / "tested-merge.txt"
    path.parent.mkdir(exist_ok=True)
    path.write_text("".join(f"{key}={value}\n" for key, value in fields.items()), encoding="utf-8")
    return path


def _verdict(checkout: Path, head: str, record: Path | None) -> tuple[subprocess.CompletedProcess, dict[str, str]]:
    env = {k: v for k, v in os.environ.items() if k not in ("RECORD", "HEAD_SHA")}
    env.update(_GIT_ENV, HEAD_SHA=head, RECORD=str(record) if record else "")
    done = subprocess.run(["bash", str(SCRIPT)], cwd=checkout, env=env, capture_output=True, text=True,
                          check=False)
    assert done.returncode == 0, done.stderr  # never fails the job: a doubt is `holds=false`
    lines = done.stdout.splitlines()
    assert [line.split("=", 1)[0] for line in lines] == ["holds", "why"], done.stdout
    return done, dict(line.split("=", 1) for line in lines)


class Scenario:
    """A PR gated on ``base``, the record its green run kept, and ``main`` free to move after."""

    def __init__(self, tmp_path: Path, pr_files: dict[str, str] | None = None) -> None:
        self.tmp = tmp_path
        self.origin = Origin(tmp_path)
        self.base = self.origin.main({"traen/a.py": "A = 1\n", "traen/x.py": "X = 1\n", "WORKLOG.md": "log\n"})
        self.gated = self.origin.pr(pr_files or {"traen/b.py": "B = 2\n"}, base=self.base)

    def record(self, **overrides: str) -> Path:
        fields = {"tier": "full", "base": self.base, "head": self.gated,
                  "tree": _tested_tree(self.origin.work, self.base, self.gated)}
        return _record(self.tmp, **{**fields, **overrides})

    def merged(self) -> Path:
        """`main` as auto-merge's checkout leaves it after merge_into_main.sh."""
        checkout = self.origin.checkout()
        done, outputs = _merge_into_main(checkout, self.gated)
        assert outputs == {"ok": "true"}, done.stderr
        return checkout


def test_an_unmoved_main_holds(tmp_path):
    s = Scenario(tmp_path)
    _, out = _verdict(s.merged(), s.gated, s.record())
    assert out["holds"] == "true", out


def test_main_moved_only_in_prose_holds(tmp_path):
    s = Scenario(tmp_path)
    s.origin.main({"WORKLOG.md": "log 2\n", "README.md": "x\n", "science/evidence.md": "e\n"})
    _, out = _verdict(s.merged(), s.gated, s.record())
    assert out["holds"] == "true", out
    assert "only paths the suite never reads (3)" in out["why"]


def test_main_moved_in_code_the_suite_reads_does_not_hold_and_names_it(tmp_path):
    """The case it exists for: the other PR landed code the suite runs, after this run tested."""
    s = Scenario(tmp_path)
    s.origin.main({"traen/c.py": "C = 3\n", "WORKLOG.md": "log 2\n"})
    _, out = _verdict(s.merged(), s.gated, s.record())
    assert out["holds"] == "false"
    assert "`traen/c.py`" in out["why"] and "1 path(s)" in out["why"] and "WORKLOG" not in out["why"]
    assert s.base[:12] in out["why"]


def test_many_paths_are_named_five_then_counted(tmp_path):
    s = Scenario(tmp_path)
    s.origin.main({f"traen/m{n}.py": f"M = {n}\n" for n in range(8)})
    _, out = _verdict(s.merged(), s.gated, s.record())
    assert out["holds"] == "false"
    assert out["why"].count("`traen/m") == 5 and "and 3 more" in out["why"], out["why"]


def test_code_moved_into_an_inert_folder_does_not_hold(tmp_path):
    """A rename shows only its new name unless renames are off, and the code it left is read."""
    s = Scenario(tmp_path)
    (s.origin.work / "science").mkdir(exist_ok=True)
    _git(s.origin.work, "mv", "traen/x.py", "science/x.py")
    _git(s.origin.work, "commit", "-q", "-m", "move")
    _git(s.origin.work, "push", "-q", "origin", "main")
    _, out = _verdict(s.merged(), s.gated, s.record())
    assert out["holds"] == "false" and "`traen/x.py`" in out["why"], out


def test_a_fast_tier_run_holds_whatever_main_did(tmp_path):
    """The PR changes nothing the suite reads, so `main`'s own run is the verdict on its code."""
    s = Scenario(tmp_path, pr_files={"science/page.md": "words\n"})
    s.origin.main({"traen/c.py": "C = 3\n"})
    _, out = _verdict(s.merged(), s.gated, s.record(tier="fast"))
    assert out["holds"] == "true" and "fast tier" in out["why"], out


def test_merging_into_the_tree_it_tested_holds_though_main_changed_code(tmp_path):
    """`main` gained the PR's very file meanwhile: the merged tree is the tested one, byte for byte."""
    s = Scenario(tmp_path)
    s.origin.main({"traen/b.py": "B = 2\n"})
    _, out = _verdict(s.merged(), s.gated, s.record())
    assert out["holds"] == "true" and "leaves the tree its run tested" in out["why"], out


def test_a_branch_that_already_holds_main_holds_without_a_record(tmp_path):
    """The author merged `main` in before pushing, or an earlier update did: the run tested this tree.
    Without this, a lost record would update a branch that has nothing to gain from it."""
    s = Scenario(tmp_path)
    moved = s.origin.main({"traen/c.py": "C = 3\n"})
    _git(s.origin.work, "checkout", "-q", "pr")
    _git(s.origin.work, "merge", "-q", "--no-edit", moved)
    s.gated = _git(s.origin.work, "rev-parse", "HEAD")
    _git(s.origin.work, "push", "-q", "-f", "origin", f"pr:refs/pull/{PR}/head")
    _git(s.origin.work, "checkout", "-q", "main")
    _, out = _verdict(s.merged(), s.gated, None)
    assert out["holds"] == "true" and "already holds the current `main`" in out["why"], out


def test_no_record_does_not_hold(tmp_path):
    s = Scenario(tmp_path)
    s.origin.main({"traen/c.py": "C = 3\n"})
    checkout = s.merged()
    for record in (None, tmp_path / "absent" / "tested-merge.txt"):
        _, out = _verdict(checkout, s.gated, record)
        assert out["holds"] == "false" and "no record" in out["why"], out


@pytest.mark.parametrize(("overrides", "says"), [
    ({"head": "d" * 40}, "names the head"),
    ({"tier": ""}, "names no tier"),
    ({"tier": "partial"}, "names no tier"),
    ({"base": "not-a-sha"}, "no tested base"),
    ({"base": "e" * 40}, "not in the fetched history"),
], ids=["another-head", "no-tier", "unknown-tier", "no-base", "base-not-fetched"])
def test_a_record_in_doubt_does_not_hold(tmp_path, overrides, says):
    s = Scenario(tmp_path)
    s.origin.main({"traen/c.py": "C = 3\n"})
    _, out = _verdict(s.merged(), s.gated, s.record(**overrides))
    assert out["holds"] == "false" and says in out["why"], out


def test_a_base_off_main_s_history_does_not_hold(tmp_path):
    s = Scenario(tmp_path)
    s.origin.main({"traen/c.py": "C = 3\n"})
    checkout = s.merged()
    _git(checkout, "checkout", "-q", "-b", "side", "HEAD^1")
    stray = _commit(checkout, {"traen/side.py": "S = 1\n"}, "never on main")
    _git(checkout, "checkout", "-q", "-")
    _, out = _verdict(checkout, s.gated, s.record(base=stray))
    assert out["holds"] == "false" and "not in the history of the current `main`" in out["why"], out


def test_a_checkout_that_is_not_the_gated_merge_does_not_hold(tmp_path):
    s = Scenario(tmp_path)
    _, out = _verdict(s.origin.checkout(), s.gated, s.record())
    assert out["holds"] == "false" and "not the gated commit" in out["why"], out


def test_the_why_stays_one_line(tmp_path):
    s = Scenario(tmp_path)
    s.origin.main({"traen/odd\nname.py": "N = 1\n"})
    _, out = _verdict(s.merged(), s.gated, s.record())
    assert out["holds"] == "false" and "odd name.py" in out["why"], out


def _merged_locally(tmp_path: Path, main_moves: list[str]) -> tuple[Path, str, Path]:
    """A plain repository at the gated head merged into a `main` that moved by ``main_moves``."""
    repo = tmp_path / "repo"
    _git(tmp_path, "init", "-q", "-b", "main", str(repo))
    base = _commit(repo, {"traen/a.py": "A = 1\n"}, "base")
    _git(repo, "checkout", "-q", "-b", "pr")
    gated = _commit(repo, {"traen/pr_change.py": "P = 1\n"}, "pr")
    _git(repo, "checkout", "-q", "main")
    _commit(repo, {path: "moved\n" for path in main_moves}, "main moves")
    record = _record(tmp_path, tier="full", base=base, head=gated, tree=_tested_tree(repo, base, gated))
    _git(repo, "merge", "-q", "--no-ff", "--no-edit", gated)
    return repo, gated, record


@pytest.mark.parametrize("change", INERT_CHANGES.values(), ids=INERT_CHANGES.keys())
def test_main_moving_in_a_path_the_gate_filter_calls_inert_holds(tmp_path, change):
    repo, gated, record = _merged_locally(tmp_path, change)
    _, out = _verdict(repo, gated, record)
    assert out["holds"] == "true", out


@pytest.mark.parametrize("change", GATED_CHANGES.values(), ids=GATED_CHANGES.keys())
def test_main_moving_in_a_path_the_gate_filter_runs_the_suite_for_does_not_hold(tmp_path, change):
    repo, gated, record = _merged_locally(tmp_path, change)
    _, out = _verdict(repo, gated, record)
    assert out["holds"] == "false", out


# The record's path through CI: checks.yml's `changes` job names the merge's parents, `repo harness`
# writes them under one artifact name, auto-merge downloads that name and hands this script the file.

def _steps(workflow: Path, job: str) -> list[dict]:
    return yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"][job]["steps"]


def test_the_tier_step_names_the_parents_of_github_s_merge_on_a_pr(tmp_path):
    repo, gated, _ = _merged_locally(tmp_path, ["traen/c.py"])
    tier = next(step for step in _steps(CHECKS, "changes") if step.get("id") == "tier")
    out = tmp_path / "out.txt"
    env = {**os.environ, **_GIT_ENV, "GATE": "true", "EVENT": "pull_request", "GITHUB_OUTPUT": str(out),
           "GITHUB_STEP_SUMMARY": os.devnull}
    done = subprocess.run(["bash", "-c", tier["run"]], cwd=repo, env=env, capture_output=True, text=True,
                          check=False)
    assert done.returncode == 0, done.stderr
    outputs = dict(line.split("=", 1) for line in out.read_text(encoding="utf-8").splitlines())
    assert outputs["base"] == _git(repo, "rev-parse", "HEAD^1") and outputs["head"] == gated
    assert outputs["tree"] == _git(repo, "rev-parse", "HEAD^{tree}")
    changes = yaml.safe_load(CHECKS.read_text(encoding="utf-8"))["jobs"]["changes"]["outputs"]
    assert changes["base"] == "${{ steps.tier.outputs.base }}"
    assert changes["head"] == "${{ steps.tier.outputs.head }}"


@pytest.mark.parametrize(("full", "tier"), [("true", "full"), ("false", "fast"), ("", "")])
def test_the_record_checks_yml_writes_is_the_one_this_script_reads(tmp_path, full, tier):
    steps = _steps(CHECKS, "repo-harness")
    write = next(step for step in steps if "tested-merge.txt" in str(step.get("run") or ""))
    assert write["if"] == "github.event_name == 'pull_request'", "every green PR run, in both tiers"
    env = write["env"]
    assert (env["FULL"], env["BASE"], env["PR_HEAD"], env["TREE"]) == (
        "${{ needs.changes.outputs.full }}", "${{ needs.changes.outputs.base }}",
        "${{ needs.changes.outputs.head }}", "${{ needs.changes.outputs.tree }}")
    values = {"FULL": full, "BASE": "1" * 40, "PR_HEAD": "2" * 40, "TREE": "3" * 40}
    done = subprocess.run(["bash", "-e", "-c", write["run"]], cwd=tmp_path, env={**os.environ, **values},
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    written = (tmp_path / "tested-merge.txt").read_text(encoding="utf-8").splitlines()
    assert written == [f"tier={tier}", f"base={'1' * 40}", f"head={'2' * 40}", f"tree={'3' * 40}"]

    upload = steps[steps.index(write) + 1]
    assert str(upload["uses"]).startswith("actions/upload-artifact@") and upload["if"] == write["if"]
    assert upload["with"]["path"] == "tested-merge.txt"
    merge_steps = _steps(AUTO_MERGE, "merge")
    download = next(step for step in merge_steps if str(step.get("uses", "")).startswith("actions/download-artifact@"))
    assert download["with"]["name"] == upload["with"]["name"] == "tested-merge"
    assert download["with"]["run-id"] == "${{ github.event.workflow_run.id }}"
    verdict = next(step for step in merge_steps if step.get("id") == "verdict")
    assert verdict["env"]["RECORD"] == f"{download['with']['path']}/tested-merge.txt"
