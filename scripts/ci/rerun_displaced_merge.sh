#!/usr/bin/env bash
# Re-run the oldest auto-merge run a newer one displaced, so its green PR still merges.
#
#   rerun_displaced_merge.sh      (environment: GH_TOKEN with actions: write, REPO,
#                                  LOOKBACK_HOURS optional, default 24)
#
# auto-merge.yml merges one PR at a time in the `auto-merge` group, and GitHub keeps ONE
# waiting run per group: a third green PR arriving while one merges and one waits cancels
# the waiting run, whose PR then stayed open and green with nothing to say so. That run was
# cancelled before its merge job ran a step, so a re-run asks every question again with its
# own event: it still merges only the commit its gate ran on, only if that commit contains
# `main`, one at a time. This runs after each merge job that ran (merged or not), outside the
# group, and re-runs ONE, oldest first, so a burst drains a merge at a time instead of
# refilling the one waiting slot at once; a re-run displaced again is cancelled again, and
# taken up after a later merge.
#
# Only a run none of whose jobs ran a step is displaced: a job that got a runner lists its
# steps. A run a person cancelled once its merge job had started is left cancelled; one
# cancelled while it still waited looks displaced and is re-run, so to stop a PR merging,
# mark it draft or close it (the merge job merges neither).
#
# Cost: one listing call, then one jobs call per cancelled run, oldest first, until a
# displaced one is found (at most the 100 listed). Never fails the job: a lookup or re-run
# that fails is reported and left to the next merge, and a run whose jobs cannot be read is
# passed over, never re-run on a doubt.
set -uo pipefail

hours=${LOOKBACK_HOURS:-24}
since=$(date -u -d "-$hours hours" +%Y-%m-%dT%H:%M:%SZ)
repo=${REPO:-}
if [ -z "$repo" ]; then
  echo "::warning::REPO is not set, so no displaced auto-merge run is looked for." >&2
  exit 0
fi

if ! runs=$(gh api -X GET "repos/$repo/actions/workflows/auto-merge.yml/runs" \
              -f status=cancelled -f "created=>=$since" -F per_page=100 \
              --jq '.workflow_runs | sort_by(.created_at) | .[] | select(.event == "workflow_run") | .id'); then
  echo "::warning::could not list the cancelled auto-merge runs; the next merge looks again." >&2
  exit 0
fi
for id in $runs; do
  if ! idle=$(gh api "repos/$repo/actions/runs/$id/jobs" --jq 'all(.jobs[]; (.steps // []) | length == 0)'); then
    echo "::warning::could not read auto-merge run $id's jobs; passing over it." >&2
    continue
  fi
  if [ "$idle" != true ]; then
    echo "Auto-merge run $id was cancelled after its merge job started; leaving it cancelled."
    continue
  fi
  if gh run rerun "$id" --repo "$repo"; then
    echo "Re-ran auto-merge run $id, which a newer green PR displaced while it waited."
  else
    echo "::warning::could not re-run auto-merge run $id; the next merge tries again." >&2
  fi
  exit 0
done
echo "No auto-merge run was displaced in the last $hours hours."
