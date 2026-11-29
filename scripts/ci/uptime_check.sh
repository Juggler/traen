#!/usr/bin/env bash
# Is the app up? Ask its health route, and keep ONE open `app-down` issue while it is not.
#
#   uptime_check.sh <health-url>
#
#   up     a try answered 200 with `"status": "ok"` (traen/app/health.py): close the open
#          `app-down` issue with a comment, or write nothing when none is open
#   down   no try did, out of ATTEMPTS tries PAUSE seconds apart (by default 7 over 3 minutes,
#          so a deploy's roll or a container restart does not alarm): open the issue, mentioning
#          @NOTIFY once so GitHub emails them; while it is open, rewrite only its last line
#          ("Last checked ...: still down") and comment nothing
#
# Environment: GH_TOKEN (issues: write), REPO (owner/name), RUN_URL (this run's page), NOTIFY (the
# GitHub login to email, without the @); ATTEMPTS (default 7), PAUSE (seconds, default 30),
# MAX_TIME (each try's limit in seconds, default 20).
#
# Used by .github/workflows/uptime.yml every 10 minutes. track_issue.sh, beside it, comments on
# every red run; here a repeat must not notify, or a long outage would email the owner every 10
# minutes: a comment notifies, an edit of the body that leaves its mention as it was does not. The
# run stays green while the app is down, since a red scheduled run emails the cron's last editor on
# every run; it goes red only when the issue could not be read or written, so the alarm itself is
# broken. The issue is public, as the repository is: it names the URL and how the tries failed.
set -euo pipefail

usage="usage: uptime_check.sh <health-url>"
url=${1:?$usage}
: "${REPO:?REPO must name the repository (owner/name)}"
: "${RUN_URL:?RUN_URL must link this run}"
: "${NOTIFY:?NOTIFY must name the GitHub login the alarm emails}"
ATTEMPTS=${ATTEMPTS:-7}
PAUSE=${PAUSE:-30}
MAX_TIME=${MAX_TIME:-20}

LABEL=app-down
host=${url#*://}
host=${host%%/*}
TITLE="The app is down: $host does not answer"
# Ends the issue's one line a later down run rewrites (an HTML comment: GitHub does not show it).
MARK="<!-- uptime-check:last-checked -->"

answer=$(mktemp)
errors=$(mktemp)
trap 'rm -f "$answer" "$errors"' EXIT

# One try: success when the route answered 200 with the health JSON's "ok"; otherwise `why` says
# what came back. Only the status and curl's own one-line error are kept, never the body.
try_once() {
  local code rc=0
  code=$(curl --silent --show-error --max-time "$MAX_TIME" --output "$answer" --write-out '%{http_code}' \
           "$url" 2>"$errors") || rc=$?
  if [ "$rc" -ne 0 ]; then
    why="no answer (curl exit $rc: $(head -n 1 "$errors" | cut -c 1-160))"
    return 1
  fi
  if [ "$code" != 200 ]; then
    why="HTTP $code"
    return 1
  fi
  if ! grep -Eq '"status"[[:space:]]*:[[:space:]]*"ok"' "$answer"; then
    why="HTTP 200 without the health route's ok"
    return 1
  fi
}

up=""
why=""
for try in $(seq 1 "$ATTEMPTS"); do
  if try_once; then
    up=yes
    break
  fi
  echo "Try $try of $ATTEMPTS: $why"
  if [ "$try" -lt "$ATTEMPTS" ]; then
    sleep "$PAUSE"
  fi
done
now=$(date -u '+%Y-%m-%d %H:%M UTC')

# As track_issue.sh: a failed listing read as "no open issue" would open a duplicate on every down
# run and never close the real one, so it stops the script.
if ! open_issue=$(gh issue list --repo "$REPO" --label "$LABEL" --state open \
                    --limit 1 --json number --jq '.[0].number // empty'); then
  echo "::error::could not list the open '$LABEL' issues in $REPO — not guessing whether one exists." >&2
  exit 1
fi

if [ -n "$up" ]; then
  echo "$url answered ok."
  if [ -n "$open_issue" ]; then
    gh issue close "$open_issue" --repo "$REPO" --comment "Up again: $url answered ok at $now. $RUN_URL"
    echo "Closed the '$LABEL' issue #$open_issue."
  fi
  exit 0
fi

echo "::error::$url is down: $why, on each of $ATTEMPTS tries."
last="Last checked $now: still down ($why). $RUN_URL $MARK"
if [ -z "$open_issue" ]; then
  gh label create "$LABEL" --repo "$REPO" --force --color B60205 \
    --description "Opened and closed by the uptime check (scripts/ci/uptime_check.sh)"
  # One paragraph per line: GitHub shows each line break in an issue.
  printf '%s\n\n' \
    "@$NOTIFY $url does not answer: $why, on each of $ATTEMPTS tries $PAUSE s apart." \
    "The uptime check (.github/workflows/uptime.yml) asks again every 10 minutes. While the app stays down it rewrites only the last line below, which sends no email; it closes this issue with a comment once the app answers. What to read first: https://github.com/$REPO/blob/main/wiki/operations.md#the-uptime-alert" \
    "First failed check: $now, $RUN_URL" \
    "$last" | gh issue create --repo "$REPO" --title "$TITLE" --label "$LABEL" --body-file -
  echo "Opened a '$LABEL' issue."
else
  body=$(gh issue view "$open_issue" --repo "$REPO" --json body --jq .body)
  kept=$(printf '%s\n' "$body" | grep -vF -- "$MARK" || true)
  printf '%s\n\n%s\n' "$kept" "$last" | gh issue edit "$open_issue" --repo "$REPO" --body-file -
  echo "Updated the last line of the open '$LABEL' issue #$open_issue."
fi
