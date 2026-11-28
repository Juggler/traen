#!/usr/bin/env bash
# Did the PR this push merged already test THIS EXACT TREE green?
#
#   pr_tested_tree.sh <tree-sha>
#
# Prints the URL of the PR run that tested <tree-sha> and exits 0 if so. Otherwise
# exits 1 and says why on stderr — no PR, no green run, no artifact, a different
# tree, or ANY failed lookup. Every doubt answers "no": the caller then runs the
# full suite, so the worst a bug here can cost is minutes, never an untested main.
#
# Environment: GH_TOKEN (actions: read, pull-requests: read), REPO (owner/name),
# SHA (the pushed commit).
#
# Why: a green PR is squash-merged by auto-merge.yml moments after its `checks` run,
# and the push that merge makes re-ran the full suite on main. In September 2026
# that was 98 runs and 42% of all CI minutes, and 80 of them re-tested a tree
# byte-identical to the one their PR had just passed. The tree is what decides:
# identical tree, identical files, identical suite. When main moved between the
# PR's run and the merge, the trees differ and the full suite runs — which is the
# case it exists for (two green PRs that conflict once combined).
set -uo pipefail

tree=${1:?usage: pr_tested_tree.sh <tree-sha>}
: "${REPO:?REPO must name the repository (owner/name)}"
: "${SHA:?SHA must be the pushed commit}"

no() {
  echo "full suite: $*" >&2
  exit 1
}

pr_head=$(gh api "repos/$REPO/commits/$SHA/pulls" \
            --jq '[.[] | select(.merged_at != null)][0].head.sha // empty') \
  || no "could not look up the pull request behind $SHA"
[ -n "$pr_head" ] || no "$SHA is not the merge of a pull request"

run=$(gh api "repos/$REPO/actions/workflows/checks.yml/runs?event=pull_request&head_sha=$pr_head&status=success&per_page=1" \
        --jq '.workflow_runs[0].id // empty') \
  || no "could not list the checks runs of the PR head $pr_head"
[ -n "$run" ] || no "the PR head $pr_head has no successful checks run"

dir=$(mktemp -d)
gh run download "$run" --repo "$REPO" --name tested-tree --dir "$dir" >/dev/null 2>&1 \
  || no "run $run kept no tested-tree artifact (a guards-only run, or one from before this existed)"
[ -f "$dir/tested-tree.txt" ] || no "run $run's tested-tree artifact holds no tested-tree.txt"
tested=$(tr -d '[:space:]' < "$dir/tested-tree.txt")
[ "$tested" = "$tree" ] || no "run $run tested tree ${tested:-(empty)}, and this push's tree is $tree"

echo "${GITHUB_SERVER_URL:-https://github.com}/$REPO/actions/runs/$run"
