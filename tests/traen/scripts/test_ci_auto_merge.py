"""auto-merge.yml merges a PR only behind the re-check of what merging it NOW would leave.

A green `checks` run proves the branch merged cleanly into whatever `main` was when it ran,
and `main` moves. That gap landed two Alembic heads on 2026-08-12 and broke every branch for 19
hours (and on 2026-11-28 let #927 call two helpers #928 had removed), so the merge job re-checks
against the current `main`: the job takes one merge at a time, checks `main` out by name, merges
the gated commit into it (the step with id `mergeref`, `scripts/ci/merge_into_main.sh`), the head
check and lint read that tree, and the step that runs `gh pr merge` waits on all three. It is all one
ordering in one workflow file. A tidy-up could drop a step, ungate the merge or swap two steps,
and every PR would still merge, green, with nothing red to say so. (`automerge-gate-lockstep`
holds the job's other gate, the `repo harness` evidence, to checks.yml.)

The job also takes only this repository's own branches (`own_branch_problems`). A fork's PR runs
`checks` from its own copy of checks.yml, so it can make `repo harness` pass, and its branch can be
named `claude/...`; the merge job runs as the base repository, so without the rule it would run
the fork's code there, merge it with AUTOMERGE_TOKEN and deploy it from `main`.

Green on the served workflow, red on each way of breaking it.
"""

from __future__ import annotations

from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "auto-merge.yml"

#: The one expression that gates on the re-check, exactly: anything wider (`|| always()`) is no gate.
AFTER_THE_RECHECK = "steps.mergeref.outputs.ok == 'true'"
HEAD_CHECK = "check_repo.py --only alembic-single-head"
LINT = "check_repo.py --only ruff"
MERGE = "gh pr merge"
#: The job's condition must hold the run's head to this repository, conjoined, not or-ed.
OWN_REPOSITORY = "github.event.workflow_run.head_repository.full_name == github.repository"
#: The PR lookup must drop a fork's PR that shares the branch name.
OWN_PR_ONLY = ".isCrossRepository==false"
FIND = "gh pr list"


def _served() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _steps(doc: dict) -> list[dict]:
    return doc["jobs"]["merge"]["steps"]


def _named(doc: dict, needle: str) -> dict:
    return next(step for step in _steps(doc) if needle in str(step.get("run") or ""))


def _move_behind(doc: dict, moved: str, anchor: str) -> None:
    steps = _steps(doc)
    step = _named(doc, moved)
    steps.remove(step)
    steps.insert(steps.index(_named(doc, anchor)) + 1, step)


def merge_problems(doc: dict) -> list[str]:
    job = doc["jobs"]["merge"]
    steps = _steps(doc)
    positions = {step["id"]: i for i, step in enumerate(steps) if step.get("id")}
    recheck = positions.get("mergeref")
    checkouts = [step for step in steps if str(step.get("uses", "")).startswith("actions/checkout")]
    problems = []
    concurrency = job.get("concurrency") or {}
    if not concurrency.get("group") or concurrency.get("cancel-in-progress") is not False:
        problems.append("the merge job is not one group with cancel-in-progress false: two merges can race")
    if not checkouts or (checkouts[0].get("with") or {}).get("ref") != "main":
        problems.append("the first checkout is not `ref: main`: the head check would read the event's old main")
    for step in checkouts:
        if (step.get("with") or {}).get("persist-credentials") is not False:
            problems.append("a checkout leaves its token in .git/config")
    if recheck is None:
        problems.append("no step with id `mergeref`: nothing merges the PR into main")
    elif "scripts/ci/merge_into_main.sh" not in str(steps[recheck].get("run") or ""):
        problems.append("the `mergeref` step does not merge the PR into main")

    for label, needle in (("the head check", HEAD_CHECK), ("the lint check", LINT), ("the merge", MERGE)):
        found = [(i, step) for i, step in enumerate(steps) if needle in str(step.get("run") or "")]
        if not found:
            problems.append(f"no step runs {label} ({needle!r})")
        for i, step in found:
            if str(step.get("if") or "").strip() != AFTER_THE_RECHECK:
                problems.append(f"{label} does not wait on {AFTER_THE_RECHECK!r}")
            if recheck is not None and i < recheck:
                problems.append(f"{label} runs before `mergeref`, on `main`'s tree")
            if "continue-on-error" in step:
                problems.append(f"{label} may fail without stopping the job")

    merges = [i for i, step in enumerate(steps) if MERGE in str(step.get("run") or "")]
    for label, needle in (("the head check", HEAD_CHECK), ("the lint check", LINT)):
        checks = [i for i, step in enumerate(steps) if needle in str(step.get("run") or "")]
        if checks and merges and max(checks) > min(merges):
            problems.append(f"{label} runs after the merge, when refusing is too late")
    return problems


def own_branch_problems(doc: dict) -> list[str]:
    condition = " ".join(str(doc["jobs"]["merge"].get("if") or "").split())
    problems = []
    if OWN_REPOSITORY not in condition:
        problems.append("the merge job does not require the run's head to be this repository: a fork's PR can merge")
    elif "||" in condition:
        problems.append("the merge job's condition has an `||`: the own-repository rule can be bypassed")
    finds = [step for step in _steps(doc) if FIND in str(step.get("run") or "")]
    if not finds:
        problems.append("no step looks the PR up")
    for step in finds:
        if OWN_PR_ONLY not in " ".join(str(step.get("run")).split()):
            problems.append("the PR lookup keeps a fork's PR of the same branch name")
    return problems


def test_the_served_workflow_merges_only_behind_the_recheck():
    assert merge_problems(_served()) == []


def test_the_served_workflow_merges_only_this_repository_s_branches():
    assert own_branch_problems(_served()) == []


def test_dropping_the_own_repository_rule_is_caught():
    doc = _served()
    job = doc["jobs"]["merge"]
    job["if"] = " && ".join(
        part for part in " ".join(job["if"].split()).split(" && ") if "head_repository" not in part
    )
    assert any("a fork's PR can merge" in problem for problem in own_branch_problems(doc))


def test_or_ing_around_the_own_repository_rule_is_caught():
    doc = _served()
    doc["jobs"]["merge"]["if"] += " || startsWith(github.event.workflow_run.head_branch, 'claude/')"
    assert any("can be bypassed" in problem for problem in own_branch_problems(doc))


def test_a_lookup_that_keeps_fork_prs_is_caught():
    doc = _served()
    find = next(step for step in _steps(doc) if FIND in str(step.get("run") or ""))
    find["run"] = find["run"].replace(" and .isCrossRepository==false", "")
    assert any("keeps a fork's PR" in problem for problem in own_branch_problems(doc))


def test_dropping_the_recheck_is_caught():
    doc = _served()
    doc["jobs"]["merge"]["steps"] = [step for step in _steps(doc) if step.get("id") != "mergeref"]
    assert any("no step with id `mergeref`" in problem for problem in merge_problems(doc))


def test_a_recheck_that_never_merges_the_pr_is_caught():
    doc = _served()
    recheck = next(step for step in _steps(doc) if step.get("id") == "mergeref")
    recheck["run"] = 'echo "ok=true" >> "$GITHUB_OUTPUT"'
    assert any("does not merge the PR into main" in problem for problem in merge_problems(doc))


def test_rechecking_the_event_s_own_main_is_caught():
    doc = _served()
    first = next(step for step in _steps(doc) if str(step.get("uses", "")).startswith("actions/checkout"))
    del first["with"]["ref"]
    assert any("is not `ref: main`" in problem for problem in merge_problems(doc))


def test_a_checkout_that_keeps_its_token_is_caught():
    doc = _served()
    first = next(step for step in _steps(doc) if str(step.get("uses", "")).startswith("actions/checkout"))
    del first["with"]["persist-credentials"]
    assert any("leaves its token" in problem for problem in merge_problems(doc))


def test_merges_that_may_run_side_by_side_are_caught():
    doc = _served()
    del doc["jobs"]["merge"]["concurrency"]
    assert any("two merges can race" in problem for problem in merge_problems(doc))


def test_a_head_check_that_may_fail_is_caught():
    doc = _served()
    _named(doc, HEAD_CHECK)["continue-on-error"] = True
    assert any("the head check may fail" in problem for problem in merge_problems(doc))


def test_ungating_the_merge_is_caught():
    doc = _served()
    _named(doc, MERGE)["if"] = "steps.gates.outputs.ok == 'true'"
    assert any("the merge does not wait" in problem for problem in merge_problems(doc))


def test_widening_the_merge_gate_is_caught():
    doc = _served()
    _named(doc, MERGE)["if"] = f"{AFTER_THE_RECHECK} || always()"
    assert any("the merge does not wait" in problem for problem in merge_problems(doc))


def test_merging_before_the_recheck_is_caught():
    doc = _served()
    steps = _steps(doc)
    merge = _named(doc, MERGE)
    steps.remove(merge)
    steps.insert(next(i for i, step in enumerate(steps) if step.get("id") == "mergeref"), merge)
    assert any("the merge runs before `mergeref`" in problem for problem in merge_problems(doc))


def test_dropping_the_head_check_is_caught():
    doc = _served()
    doc["jobs"]["merge"]["steps"] = [step for step in _steps(doc) if HEAD_CHECK not in str(step.get("run") or "")]
    assert any("no step runs the head check" in problem for problem in merge_problems(doc))


def test_checking_the_heads_after_the_merge_is_caught():
    doc = _served()
    _move_behind(doc, HEAD_CHECK, MERGE)
    assert any("runs after the merge" in problem for problem in merge_problems(doc))


def test_dropping_the_lint_check_is_caught():
    doc = _served()
    doc["jobs"]["merge"]["steps"] = [step for step in _steps(doc) if LINT not in str(step.get("run") or "")]
    assert any("no step runs the lint check" in problem for problem in merge_problems(doc))


def test_a_lint_check_that_may_fail_is_caught():
    doc = _served()
    _named(doc, LINT)["continue-on-error"] = True
    assert any("the lint check may fail" in problem for problem in merge_problems(doc))


def test_linting_after_the_merge_is_caught():
    doc = _served()
    _move_behind(doc, LINT, MERGE)
    assert any("the lint check runs after the merge" in problem for problem in merge_problems(doc))
