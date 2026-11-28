#!/usr/bin/env bash
# The nightly drift plan's verdict, kept as ONE open `infra-drift` issue (track_issue.sh).
#
#   drift_issue.sh <plan-exit-code> <plan-output-file>
#
#   0          no changes: close the issue
#   2          changes: open or comment, naming the changed resources only (the plan's
#              address and summary lines; never its values, which can be secrets)
#   any other  the plan could not run (1, or empty when init never let it start: an
#              expired or rotated key, a provider error, the state lock held past its
#              timeout): open or comment saying so, with the run link and no plan output
#
# Environment: as track_issue.sh (GH_TOKEN, REPO, RUN_URL).
#
# Why the third case: the drift job promised one issue as the alarm, but a plan that failed
# ended the job before the issue step, and a red scheduled run tells only the cron's last
# editor, by email. A deployer key rotated without its GitHub secret would have gone unseen
# until the next infrastructure PR.
set -euo pipefail

code=${1-}
plan=${2:?usage: drift_issue.sh <plan-exit-code> <plan-output-file>}
: "${RUN_URL:?RUN_URL must link this run}"
title="Scaleway infrastructure has drifted from infra/scaleway"
here=$(dirname "$0")

if [ "$code" = 0 ]; then
  exec bash "$here/track_issue.sh" infra-drift "$title" green
fi
summary=$(mktemp)
trap 'rm -f "$summary"' EXIT
if [ "$code" = 2 ]; then
  { echo "The nightly plan found changes. Resources only (run the plan for the diff):"; echo
    grep -E '^  # .* (will be|must be)|^Plan:' "$plan" || true; } > "$summary"
else
  echo "The nightly drift plan could not run (exit code ${code:-none}: init or the plan failed), so" \
       "drift is unknown. The run's log says why; an expired or rotated deployer key is the usual" \
       "cause (scripts/infra/rotate_deployer_key.py)." > "$summary"
fi
printf '\n%s\n' "$RUN_URL" >> "$summary"
bash "$here/track_issue.sh" infra-drift "$title" red "$summary"
