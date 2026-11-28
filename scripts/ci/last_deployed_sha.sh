#!/usr/bin/env bash
# Which commit is production running?
#
#   last_deployed_sha.sh            (prints exactly one line: base=<sha> or base=)
#
# checks.yml hands the answer to the `app` paths-filter as `base`, so a push to main
# deploys when anything since the DEPLOYED commit touched a deploy path, not only when its
# own push did. The deployed commit is the head of the `checks` run on main (a push or a
# manual dispatch) whose roll step (`Migrate, roll, smoke-test`, in its `deploy to scaleway`
# job, in any attempt) succeeded LAST, by the time that step completed: production runs the
# image rolled last, whichever run was created first. A push run that waited behind another
# can roll its older image after a dispatch of the newer commit rolled, and a re-run of an old
# push run (a rollback, or a run that got no runner) rolls an older image after newer ones;
# taken by creation, the newer commit would be the base and the next push would deploy
# nothing over the older image. A dispatch main had moved past succeeds with its roll skipped
# (scripts/ci/deploy_current.sh), so it is no deploy. This run itself is never its own base:
# a re-run deploys again.
#
# Every doubt prints `base=` and exits 0: the API failing, no deploy within the look-back, a
# commit that is not a SHA or cannot be fetched. paths-filter then compares with this push's
# own `before`, which is exactly the behaviour before this script existed. The reasons go to
# stderr, into the job log. A base that is too old only deploys again; one that is too new
# would leave a skipped deploy skipped, so a run whose jobs cannot be read, or whose roll's
# completion time is missing or unreadable, is passed over, never taken.
#
# Cost: one runs-list call (main's newest 50 runs), then one jobs call per candidate run,
# newest created first, at most DEPLOY_LOOKBACK (default 20). No call is made for a run last
# updated before the latest roll found so far (its roll steps all completed before it), nor
# for cancelled runs (a pending run a newer push replaced: no jobs ever ran), the nightly and
# PR runs.
#
# Environment: GH_TOKEN (actions: read), REPO (owner/name), RUN_ID (this run),
# DEPLOY_LOOKBACK (optional).
#
# Why: main's concurrency group keeps ONE pending run and a newer push replaces it. On
# 2026-11-10 #646 (Dockerfile, pyproject.toml, uv.lock) merged, its run was replaced
# while pending by #648's (wiki only), whose filter saw only wiki files, and production
# stayed on the old image until a later app merge.
set -uo pipefail

lookback=${DEPLOY_LOOKBACK:-20}
# An API timestamp as epoch seconds: `Z` or a `+hh:mm` offset, with or without fractions
# (the jobs API has answered both). Anything else yields nothing.
epoch='def epoch: (capture("^(?<t>[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})([.][0-9]+)?(?<z>Z|[+-][0-9]{2}:[0-9]{2})$")
  | (.t + "Z" | fromdateiso8601) - (if .z == "Z" then 0 else (if .z[0:1] == "-" then -1 else 1 end)
      * ((.z[1:3] | tonumber) * 3600 + (.z[4:6] | tonumber) * 60) end));
  def at: [strings | try epoch] | .[0] // "-";'
# When the run's roll steps that succeeded completed, the latest: nothing when none did, `-`
# when one's time cannot be read. checks.yml's job `name:` and its roll step's `name:`
# (tests/traen/scripts/test_ci_last_deployed.py holds both to the workflow).
rolled="$epoch"'[.jobs[] | select(.name == "deploy to scaleway" and .conclusion == "success")
  | .steps[]? | select(.name == "Migrate, roll, smoke-test" and .conclusion == "success") | .completed_at | at]
  | if length == 0 then empty elif any(. == "-") then "-" else max end'

fallback() {
  echo "deploy base: $* — the deploy filter compares with this push's own diff." >&2
  echo "base="
  exit 0
}

[ -n "${REPO:-}" ] || fallback "REPO is not set"

runs=$(gh api "repos/$REPO/actions/workflows/checks.yml/runs?branch=main&per_page=50" \
         --jq "$epoch"'.workflow_runs[] | "\(.id) \(.head_sha) \(.event) \(.conclusion) \(.updated_at | at)"') \
  || fallback "could not list the checks runs on main"

asked=0
found=""
found_at=""
while read -r id sha event conclusion updated; do
  [ -n "${id:-}" ] || continue
  [ "$id" != "${RUN_ID:-}" ] || continue
  case "$event" in push | workflow_dispatch) ;; *) continue ;; esac
  [ "$conclusion" != "cancelled" ] && [ "$conclusion" != "skipped" ] || continue
  if [ -n "$found_at" ] && [[ "${updated:-}" =~ ^[0-9]+$ ]] && [ "$updated" -lt "$found_at" ]; then
    continue
  fi
  if [ "$asked" -ge "$lookback" ]; then
    break
  fi
  asked=$((asked + 1))
  if ! at=$(gh api "repos/$REPO/actions/runs/$id/jobs?filter=all&per_page=100" --jq "$rolled"); then
    echo "deploy base: could not read run $id's jobs; passing over it." >&2
    continue
  fi
  [ -n "$at" ] || continue
  if ! [[ "$at" =~ ^[0-9]+$ ]]; then
    echo "deploy base: run $id rolled, but when cannot be read; passing over it." >&2
    continue
  fi
  if [ -z "$found_at" ] || [ "$at" -gt "$found_at" ]; then
    found=$sha
    found_at=$at
    echo "deploy base: run $id rolled $sha (at $at), the latest roll so far." >&2
  fi
done <<< "$runs"

[ -n "$found" ] || fallback "no successful deploy among the last $asked checks runs on main"
[[ "$found" =~ ^[0-9a-f]{40}$ ]] || fallback "run head '$found' is not a commit SHA"
# paths-filter fetches the base itself and THROWS when it cannot, which would fail the
# run: prove it can be fetched first.
git cat-file -e "$found^{commit}" 2>/dev/null \
  || git fetch --quiet --depth=1 --no-tags origin "$found" >/dev/null 2>&1 \
  || fallback "the deployed commit $found cannot be fetched"
git cat-file -e "$found^{commit}" 2>/dev/null || fallback "the deployed commit $found is not in the clone after fetching"

echo "deploy base: deciding the deploy from everything since $found." >&2
echo "base=$found"
