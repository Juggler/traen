#!/usr/bin/env bash
# Keep ONE open GitHub issue per label as a CI alarm that opens and closes itself.
#
#   track_issue.sh <label> <title> red|green [body-file]
#
#   red    comment the body on the open issue carrying <label>, or open one
#          titled <title> with that label if there is none
#   green  close the open issue carrying <label>, with a comment linking this run;
#          nothing to do when there is none
#
# Environment: GH_TOKEN (issues: write), REPO (owner/name), RUN_URL (this run's page).
#
# Used by checks.yml's `main health` job (main_health.sh: labels main-red and
# deploy-red), infra.yml's drift job (drift_issue.sh: infra-drift) and the
# time-travel canary, whose daily and Monday probes keep one label each
# (time-bomb-7d and time-bomb). One issue per label, never one per red run: the
# alarm is "this is broken", and a repeat of it belongs in the same thread.
set -euo pipefail

usage="usage: track_issue.sh <label> <title> red|green [body-file]"
label=${1:?$usage}
title=${2:?$usage}
state=${3:?$usage}
body_file=${4:-}
: "${REPO:?REPO must name the repository (owner/name)}"
: "${RUN_URL:?RUN_URL must link this run}"

case "$state" in
  red|green) ;;
  *) echo "$usage" >&2; exit 2 ;;
esac

# GitHub refuses an issue body or comment over 65,536 characters. The cut is in
# bytes, which is never more characters than bytes, so it always fits.
MAX_BODY=60000

body() {
  if [ -n "$body_file" ] && [ -s "$body_file" ]; then
    head -c "$MAX_BODY" "$body_file"
    if [ "$(wc -c < "$body_file")" -gt "$MAX_BODY" ]; then
      printf '\n\n_Truncated at %s bytes; the full report is on the run: %s_\n' "$MAX_BODY" "$RUN_URL"
    fi
  else
    printf 'See %s\n' "$RUN_URL"
  fi
}

# The listing must NOT fail quietly. Read as "no open issue", a failed call opens a
# duplicate on every red run and never closes the real one on a green run. So a
# listing error stops the script, and the job goes red saying why.
if ! open_issue=$(gh issue list --repo "$REPO" --label "$label" --state open \
                    --limit 1 --json number --jq '.[0].number // empty'); then
  echo "::error::could not list the open '$label' issues in $REPO — not guessing whether one exists." >&2
  exit 1
fi

if [ "$state" = red ]; then
  # --force: create the label, or update an existing one instead of failing on it.
  gh label create "$label" --repo "$REPO" --force --color B60205 \
    --description "Opened and closed by CI (scripts/ci/track_issue.sh)"
  if [ -n "$open_issue" ]; then
    body | gh issue comment "$open_issue" --repo "$REPO" --body-file -
    echo "Commented on the open '$label' issue #$open_issue."
  else
    body | gh issue create --repo "$REPO" --title "$title" --label "$label" --body-file -
    echo "Opened a '$label' issue."
  fi
else
  if [ -n "$open_issue" ]; then
    gh issue close "$open_issue" --repo "$REPO" --comment "Green again: $RUN_URL"
    echo "Closed the '$label' issue #$open_issue."
  else
    echo "No open '$label' issue — nothing to close."
  fi
fi
