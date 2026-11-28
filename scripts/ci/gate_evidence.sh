#!/usr/bin/env bash
# Did the gate job of a `checks` run actually run AND pass?
#
#   gate_evidence.sh <run-id> '<jq predicate naming the gate job>'
#
# Prints exactly one line, `ok=true`, `ok=false` or `ok=unknown`, for auto-merge.yml to
# append to $GITHUB_OUTPUT, and always exits 0: a failed step there would post the PR
# comment about Alembic heads, which would be wrong. Each answer it reads goes to stderr,
# so the job log shows what GitHub said.
#
# The predicate (`.name == "repo harness"`) stays in the workflow, where the
# automerge-gate-lockstep harness check reads it.
#
# An answer is SETTLED when every matching job is `completed` with a conclusion:
#   - one of them `success`               -> ok=true at once;
#   - otherwise (skipped, cancelled,       -> ok=false at once, no wait: a draft PR's
#     failure, ...)                           run skips the gate on every run (#124).
# Anything else is NOT READY: the job absent, still running, completed without a
# conclusion yet, or the lookup failing. That is asked again, GATE_POLL_ATTEMPTS
# times (default 6) GATE_POLL_SECONDS apart (default 5), then answered ok=unknown:
# the PR is left open, never merged on a doubt, and auto-merge says so on it (a
# settled `no` needs no word: the draft's ready_for_review run carries the PR).
#
# Why: on 2026-11-10 PR #645's run finished its gate green at 13:42:10, this question
# was asked at 13:42:20 and counted no green gate, and the PR stayed open until its
# checks were re-run by hand; the same query later answered green. The jobs API can
# answer before a just-finished job's conclusion is visible.
#
# Environment: GH_TOKEN (actions: read), REPO (owner/name).
set -uo pipefail

run=${1:?usage: gate_evidence.sh <run-id> <jq predicate>}
predicate=${2:?usage: gate_evidence.sh <run-id> <jq predicate>}
attempts=${GATE_POLL_ATTEMPTS:-6}
interval=${GATE_POLL_SECONDS:-5}

verdict() {
  echo "ok=$1"
  exit 0
}

if [ -z "${REPO:-}" ]; then
  echo "REPO is not set; leaving the PR open." >&2
  verdict false
fi

template='[.jobs[] | select(PREDICATE) | "\(.status)/\(.conclusion)"] | join(" ")'
filter=${template/PREDICATE/"$predicate"}  # quoted: bash 5.2 expands `&` in a bare replacement

for ((i = 1; i <= attempts; i++)); do
  if answer=$(gh api "repos/$REPO/actions/runs/$run/jobs" --jq "$filter"); then
    echo "Ask $i/$attempts: run $run's gate job ($predicate): ${answer:-not listed}" >&2
    settled=${answer:+yes}
    for job in $answer; do
      if [ "$job" = "completed/success" ]; then
        echo "The gate job ran green in run $run." >&2
        verdict true
      fi
      case "$job" in
        completed/null | completed/) settled="" ;;
        completed/*) ;;
        *) settled="" ;;
      esac
    done
    if [ -n "$settled" ]; then
      echo "The gate job did not run green in run $run ($answer): a draft-PR run, or a skipped, cancelled or failed gate. Leaving the PR open; the ready_for_review / next push run will carry it." >&2
      verdict false
    fi
  else
    echo "Ask $i/$attempts: could not read run $run's jobs." >&2
  fi
  if [ "$i" -lt "$attempts" ]; then
    sleep "$interval"
  fi
done

echo "::warning::Run $run's gate job showed no settled conclusion after $attempts asks, ${interval}s apart. Leaving the PR open; re-run this auto-merge run to carry it." >&2
verdict unknown
