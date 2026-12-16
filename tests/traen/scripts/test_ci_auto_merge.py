"""auto-merge.yml merges a green PR only when what lands is the tree its run tested.

A PR run tests GitHub's merge of its head into `main` as `main` was when the run started, so a
head that already contains the current `main` squashes to exactly that tree. The merge job takes
one merge at a time; its `head` step asks whether the gated head is still the PR's and how far it
is behind `main`; the merge step runs only on `act == 'merge'` (behind by 0) and pins the gated
commit (`--match-head-commit`); the `update` step runs only on `act == 'update'` and has GitHub
merge `main` into the branch, pinned to the gated head (`expected_head_sha`), so the new head's own
run decides. Stale greens once landed two Alembic heads (2026-08-12, 19 hours red) and called
helpers another PR had just removed (#927 after #928, 2026-11-28); a push two seconds after a green
run once merged the untested new head (#786, 2026-11-16). A head that moves meanwhile ends a step
quietly: its own run triggers this workflow again.

The job also takes only this repository's own branches (`own_branch_problems`). A fork's PR runs
`checks` from its own copy of checks.yml, so it can make `repo harness` pass, and its branch can be
named `claude/...`; the merge job runs as the base repository, so without the rule it would merge
the fork's code with AUTOMERGE_TOKEN and deploy it from `main`.

The shape is read from the served workflow, green there and red on each way of breaking it; each
step's `run:` is executed as CI does (`bash -e`) against a fake `gh` that records each call with
the token it was given.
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

WORKFLOW = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "auto-merge.yml"
GATED, NEWER = "a" * 40, "b" * 40
MERGE_GATE = "steps.head.outputs.act == 'merge'"
UPDATE_GATE = "steps.head.outputs.act == 'update'"
#: The job's condition must hold the run's head to this repository, conjoined, not or-ed.
OWN_REPOSITORY = "github.event.workflow_run.head_repository.full_name == github.repository"
#: The PR lookup must drop a fork's PR that shares the branch name.
OWN_PR_ONLY = ".isCrossRepository==false"


def _served() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _steps(doc: dict) -> list[dict]:
    return doc["jobs"]["merge"]["steps"]


def _step(doc: dict, key: str) -> dict:
    """The merge job's step with this id, or else this name."""
    return next(step for step in _steps(doc) if key in (step.get("id"), step.get("name")))


def merge_problems(doc: dict) -> list[str]:
    job = doc["jobs"]["merge"]
    steps = _steps(doc)
    ids = [step.get("id") for step in steps]
    problems = []
    concurrency = job.get("concurrency") or {}
    if not concurrency.get("group") or concurrency.get("cancel-in-progress") is not False:
        problems.append("the merge job is not one group with cancel-in-progress false: two merges can race")
    if "head" not in ids:
        return [*problems, "no step with id `head`: nothing asks whether the head contains main"]
    for step_id, gate in (("merge", MERGE_GATE), ("update", UPDATE_GATE)):
        if step_id not in ids:
            problems.append(f"no step with id `{step_id}`")
            continue
        step = steps[ids.index(step_id)]
        if " ".join(str(step.get("if") or "").split()) != gate:
            problems.append(f"the {step_id} step does not wait on {gate!r}")
        if ids.index(step_id) < ids.index("head"):
            problems.append(f"the {step_id} step runs before the `head` step")
        if "continue-on-error" in step:
            problems.append(f"the {step_id} step may fail without stopping the job")
        if step.get("env", {}).get("HEAD_SHA") != "${{ github.event.workflow_run.head_sha }}":
            problems.append(f"the {step_id} step does not read the gated head")
    merges = [line for step in steps for line in str(step.get("run") or "").splitlines() if "gh pr merge" in line]
    if not merges or not all('--match-head-commit "$HEAD_SHA"' in line for line in merges):
        problems.append("a merge is not pinned to the gated head (`--match-head-commit`)")
    if "update" in ids and '-f "expected_head_sha=$HEAD_SHA"' not in str(steps[ids.index("update")].get("run")):
        problems.append("the update is not pinned to the gated head (`expected_head_sha`)")
    return problems


def own_branch_problems(doc: dict) -> list[str]:
    condition = " ".join(str(doc["jobs"]["merge"].get("if") or "").split())
    problems = []
    if OWN_REPOSITORY not in condition:
        problems.append("the merge job does not require the run's head to be this repository: a fork's PR can merge")
    elif "||" in condition:
        problems.append("the merge job's condition has an `||`: the own-repository rule can be bypassed")
    finds = [step for step in _steps(doc) if "gh pr list" in str(step.get("run") or "")]
    if not finds:
        problems.append("no step looks the PR up")
    for step in finds:
        if OWN_PR_ONLY not in " ".join(str(step.get("run")).split()):
            problems.append("the PR lookup keeps a fork's PR of the same branch name")
    return problems


def test_the_served_workflow_merges_only_a_head_that_contains_main():
    assert merge_problems(_served()) == []


def test_the_served_workflow_merges_only_this_repository_s_branches():
    assert own_branch_problems(_served()) == []


def _drop_own_repository(doc: dict) -> None:
    job = doc["jobs"]["merge"]
    job["if"] = " && ".join(part for part in " ".join(job["if"].split()).split(" && ") if "head_repository" not in part)


def _keep_fork_prs(doc: dict) -> None:
    find = _step(doc, "find")
    find["run"] = find["run"].replace(" and .isCrossRepository==false", "")


@pytest.mark.parametrize("break_it, says", [
    (_drop_own_repository, "a fork's PR can merge"),
    (lambda doc: doc["jobs"]["merge"].update({"if": doc["jobs"]["merge"]["if"] + " || true"}), "can be bypassed"),
    (_keep_fork_prs, "keeps a fork's PR"),
], ids=["no-own-repository", "or-ed-around", "fork-prs-kept"])
def test_letting_a_fork_s_pr_through_is_caught(break_it, says):
    doc = _served()
    break_it(doc)
    assert any(says in problem for problem in own_branch_problems(doc))


def _set(key: str, field: str, value=None):
    """A breakage: the step's ``field`` set to ``value`` (None drops it)."""
    def apply(doc: dict) -> None:
        step = _step(doc, key)
        if value is None:
            del step[field]
        else:
            step[field] = value
    return apply


def _unpin(key: str, flag: str):
    def apply(doc: dict) -> None:
        _step(doc, key)["run"] = _step(doc, key)["run"].replace(flag, "")
    return apply


def _merge_first(doc: dict) -> None:
    steps = _steps(doc)
    steps.insert(1, steps.pop(steps.index(_step(doc, "merge"))))


@pytest.mark.parametrize("break_it, says", [
    (lambda doc: doc["jobs"]["merge"].pop("concurrency"), "two merges can race"),
    (_set("merge", "if"), "the merge step does not wait"),
    (_set("merge", "if", f"{MERGE_GATE} || always()"), "the merge step does not wait"),
    (_set("update", "if", "steps.head.outputs.act != 'merge'"), "the update step does not wait"),
    (lambda doc: _steps(doc).remove(_step(doc, "head")), "no step with id `head`"),
    (_merge_first, "the merge step runs before"),
    (_unpin("merge", ' --match-head-commit "$HEAD_SHA"'), "(`--match-head-commit`)"),
    (_unpin("update", ' -f "expected_head_sha=$HEAD_SHA"'), "(`expected_head_sha`)"),
], ids=["side-by-side", "ungated", "widened", "update-on-a-doubt", "no-head-step", "merge-first", "merge-unpinned",
        "update-unpinned"])
def test_merging_a_tree_no_run_tested_is_caught(break_it, says):
    doc = _served()
    break_it(doc)
    assert any(says in problem for problem in merge_problems(doc)), merge_problems(doc)


# --- each step as CI runs it -------------------------------------------------------------------

needs_bash = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="bash steps CI runs on Linux; the fake gh is a shebang script",
)

FAKE_GH = """#!{python}
import json, os, sys
args = sys.argv[1:]
env = os.environ.get
with open(env("FAKE_GH_LOG"), "a", encoding="utf-8") as log:
    log.write(json.dumps({{"args": args, "token": env("GH_TOKEN")}}) + "\\n")
if args[0] == "api" and args[-1].startswith("expected_head_sha="):
    answer = env("FAKE_UPDATE", "202")
    if answer != "202":
        sys.stderr.write(env("FAKE_UPDATE_SAYS", "gh: Validation Failed") + f" (HTTP {{answer}})\\n")
        sys.exit(1)
    print('{{"message":"Updating pull request branch."}}')
elif args[0] == "api" and "/compare/" in args[1]:
    print(env("FAKE_BEHIND", "0"))
elif args[0] == "api" or args[:2] == ["pr", "view"]:
    print(env("FAKE_HEAD_NOW", ""))
elif args[:2] == ["pr", "merge"]:
    sys.exit(int(env("FAKE_MERGE_RC", "0")))
elif args[:2] == ["pr", "comment"]:
    sys.exit(int(env("FAKE_COMMENT_RC", "0")))
"""


def _run(tmp_path: Path, key: str, **fake: str):
    """The step ``key`` as CI runs it. A lower-case keyword sets the fake gh's ``FAKE_<NAME>``; an upper-case
    one overrides the step's own variable."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable), encoding="utf-8")
    gh.chmod(0o755)
    log, out = tmp_path / "gh-calls.jsonl", tmp_path / "output.txt"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("FAKE_", "GH_", "GITHUB_"))}
    env.update(PATH=f"{bin_dir}{os.pathsep}{env['PATH']}", GH_TOKEN="the-token", AUTOMERGE_TOKEN="the-pat",
               DEFAULT_TOKEN="the-default", REPO="o/r", PR="930", BRANCH="claude/x", HEAD_SHA=GATED,
               RUN="https://example.invalid/run", UPDATE_CONFLICT="", GITHUB_OUTPUT=str(out),
               FAKE_GH_LOG=str(log), FAKE_HEAD_NOW=GATED)
    env.update({k.upper() if k[0].isupper() else f"FAKE_{k.upper()}": v for k, v in fake.items()})
    done = subprocess.run(["bash", "-e", "-c", _step(_served(), key)["run"]], env=env, capture_output=True,
                          text=True, check=False)
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    outputs = dict(line.split("=", 1) for line in out.read_text(encoding="utf-8").splitlines()) if out.exists() else {}
    return done, calls, outputs


def _called(calls, *prefix: str):
    return [c for c in calls if c["args"][: len(prefix)] == list(prefix)]


def _comments(calls):
    return [c["args"][c["args"].index("--body") + 1] for c in _called(calls, "pr", "comment")]


@needs_bash
@pytest.mark.parametrize("behind, act", [("0", "merge"), ("3", "update")])
def test_a_head_that_contains_main_merges_and_one_behind_it_is_updated(tmp_path, behind, act):
    done, calls, outputs = _run(tmp_path, "head", behind=behind)
    assert done.returncode == 0, done.stderr
    assert outputs == {"act": act}
    (compare,) = [c for c in calls if "/compare/" in c["args"][1]]
    assert compare["args"][1] == f"repos/o/r/compare/main...{GATED}"


@needs_bash
def test_a_head_moved_since_the_gate_does_nothing_and_fails_nothing(tmp_path):
    done, calls, outputs = _run(tmp_path, "head", head_now=NEWER)
    assert done.returncode == 0, done.stderr
    assert outputs == {} and "moved on" in done.stdout
    assert not [c for c in calls if "/compare/" in c["args"][1]]


@needs_bash
def test_a_compare_that_answers_no_count_fails_the_step(tmp_path):
    done, _calls, outputs = _run(tmp_path, "head", behind="null")
    assert done.returncode != 0 and outputs == {}


@needs_bash
def test_the_merge_squashes_the_gated_commit(tmp_path):
    done, calls, _ = _run(tmp_path, "merge")
    assert done.returncode == 0, done.stderr
    (merge,) = _called(calls, "pr", "merge")
    assert merge["args"][-2:] == ["--match-head-commit", GATED] and "--squash" in merge["args"]
    assert "--delete-branch" in merge["args"]


@needs_bash
@pytest.mark.parametrize("head_now, fails", [(NEWER, False), (GATED, True)], ids=["head-moved", "head-unmoved"])
def test_a_refused_merge_ends_quietly_only_when_the_head_moved(tmp_path, head_now, fails):
    done, _calls, _ = _run(tmp_path, "merge", merge_rc="1", head_now=head_now)
    assert (done.returncode != 0) is fails, done.stdout


@needs_bash
def test_a_head_behind_main_is_updated_with_the_pat_pinned_to_its_gated_head_and_told_once(tmp_path):
    done, calls, outputs = _run(tmp_path, "update")
    assert done.returncode == 0, done.stderr
    assert outputs == {"updated": "true"}
    (update,) = [c for c in calls if c["args"][-1].startswith("expected_head_sha=")]
    assert update["args"][:4] == ["api", "-X", "PUT", "repos/o/r/pulls/930/update-branch"]
    assert update["args"][-2:] == ["-f", f"expected_head_sha={GATED}"]
    assert update["token"] == "the-pat"  # a push made with the default token starts no run
    (body,) = _comments(calls)
    assert "does not contain the current `main`" in body and "into `claude/x`" in body
    assert "git pull --no-rebase" in body  # the agent fetches before pushing again


@needs_bash
def test_without_the_pat_nothing_is_updated_and_the_pr_is_told_why(tmp_path):
    done, calls, outputs = _run(tmp_path, "update", AUTOMERGE_TOKEN="")
    assert done.returncode == 0, done.stderr
    assert outputs == {"updated": "false"}
    assert not [c for c in calls if c["args"][-1].startswith("expected_head_sha=")]
    (body,) = _comments(calls)
    assert "AUTOMERGE_TOKEN" in body and "Merge the latest `origin/main`" in body
    assert all(c["token"] == "the-default" for c in calls)


@needs_bash
def test_an_update_refused_because_the_head_moved_ends_quietly(tmp_path):
    done, calls, outputs = _run(tmp_path, "update", update="422", head_now=NEWER,
                                update_says="gh: expected head sha didn't match current head ref.")
    assert done.returncode == 0, done.stderr
    assert outputs == {"updated": "false"} and _comments(calls) == []


@needs_bash
@pytest.mark.parametrize("update, head_now, conflict", [("422", GATED, True), ("502", GATED, False),
                                                       ("502", "", False)],
                         ids=["conflict", "other-failure", "head-unread"])
def test_any_other_refused_update_fails_the_step_and_only_a_422_is_a_conflict(tmp_path, update, head_now, conflict):
    done, calls, outputs = _run(tmp_path, "update", update=update, head_now=head_now)
    assert done.returncode != 0
    assert outputs == ({"conflict": "true"} if conflict else {})
    assert _comments(calls) == []  # the refusal step says it, once


@needs_bash
def test_a_failed_comment_after_the_update_fails_nothing(tmp_path):
    """The branch was updated; a failed step here would post the refusal comment, which is wrong."""
    done, _calls, outputs = _run(tmp_path, "update", comment_rc="1")
    assert done.returncode == 0, done.stderr
    assert outputs == {"updated": "true"} and "::warning::" in done.stdout


@needs_bash
@pytest.mark.parametrize("update_conflict, says, never", [
    ("true", "conflicts with a commit", "Alembic"),
    # PR 921: GitHub could not merge it, and the comment blamed two Alembic heads
    ("", "a step of the merge failed", "conflicts"),
], ids=["update-conflict", "any-other-step"])
def test_the_refusal_names_what_refused(tmp_path, update_conflict, says, never):
    step = _step(_served(), "Say on the PR why it did not merge")
    assert step["env"]["UPDATE_CONFLICT"] == "${{ steps.update.outputs.conflict }}"
    done, calls, _ = _run(tmp_path, "Say on the PR why it did not merge", UPDATE_CONFLICT=update_conflict)
    assert done.returncode == 0, done.stderr
    (body,) = _comments(calls)
    assert says in body and never not in body and "https://example.invalid/run" in body, body
