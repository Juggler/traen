#!/usr/bin/env bash
# The two alarms a run on main keeps, ONE issue each (track_issue.sh):
#
#   main-red     the gate: opened or commented on by a red `repo harness`, closed by a green one
#   deploy-red   production: opened or commented on by a failed deploy, closed only by a deploy
#                that rolled
#
#   main_health.sh      (environment: HARNESS, DEPLOY, ROLL, FORCED, EVENT, SHA, and
#                        track_issue.sh's GH_TOKEN, REPO, RUN_URL)
#
# HARNESS and DEPLOY are the jobs' results, ROLL the deploy job's `roll` output, FORCED the
# TEST-006 input. Each label hears only its own job. One label once covered both, so a green
# run that deployed nothing (then a nightly suite) closed the issue a failed deploy had opened
# that afternoon while production stayed on the old image. No verdict comes from a cancelled or
# skipped job, from a deploy that rolled nothing (a dispatch main had moved past), or from a
# TEST-006 deploy, which fails by design. The gate's issue carries each job's harness report (harness-report-*.md in
# the working directory). Both alarms are always tried; a failed one fails the script after.
set -uo pipefail

: "${EVENT:?}" "${SHA:?}" "${RUN_URL:?}"
here=$(dirname "$0")
body=$(mktemp)
trap 'rm -f "$body"' EXIT
failed=0

case "${HARNESS:-}" in
  failure) gate=red ;;
  success) gate=green ;;
  *) gate="" ;;
esac
if [ -z "$gate" ]; then
  echo "repo harness: ${HARNESS:-none}; no verdict on the gate from this run."
else
  {
    echo "\`$EVENT\` run on \`${SHA:0:12}\`: repo harness **$HARNESS**."
    echo
    echo "$RUN_URL"
    for report in harness-report-*.md; do
      [ -f "$report" ] || continue
      echo
      cat "$report"
    done
  } > "$body"
  bash "$here/track_issue.sh" main-red "main is red" "$gate" "$body" || failed=1
fi

deploy=""
if [ "${FORCED:-}" = true ]; then
  echo "deploy: the TEST-006 dispatch, which fails by design; no verdict on production."
elif [ "${DEPLOY:-}" = failure ]; then
  deploy=red
elif [ "${DEPLOY:-}" = success ] && [ "${ROLL:-}" = true ]; then
  deploy=green
else
  echo "deploy: ${DEPLOY:-none} (roll: ${ROLL:-none}); no verdict on production from this run."
fi
if [ -n "$deploy" ]; then
  {
    echo "\`$EVENT\` run on \`${SHA:0:12}\`: deploy to scaleway **${DEPLOY}**. Production may still run an"
    echo "older image: the run's log says which step failed. The next deploy that rolls closes this."
    echo
    echo "$RUN_URL"
  } > "$body"
  bash "$here/track_issue.sh" deploy-red "the deploy failed" "$deploy" "$body" || failed=1
fi
exit "$failed"
