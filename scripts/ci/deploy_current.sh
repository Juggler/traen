#!/usr/bin/env bash
# Does this deploy still ship the newest commit? Prints one line, `roll=true` or `roll=false`,
# for checks.yml's deploy job to append to $GITHUB_OUTPUT; every step after it waits on it.
#
#   deploy_current.sh       (environment: EVENT, SHA, REPO, GH_TOKEN with contents: read)
#
# A push run always rolls, and so does a re-run of one: re-running an older push run on purpose
# is the rollback (wiki/operations.md). A dispatch rolls only while its commit is still main's
# head: it runs in a group of its own beside the push runs, so a merge that lands during its
# gate can deploy first, and the dispatch's older image would then roll over the newer one with
# every run green. The deploy job asks this first, inside the `scaleway-deploy` group, so any
# deploy that starts after the answer starts after this one ends.
#
# A push run's older image can still roll after a newer one: a push run that waited behind
# another while a dispatch of the newer commit rolled, or an old push run re-run. That is not
# hidden from the next push: last_deployed_sha.sh takes the commit whose roll step completed
# last as its base, so the next push deploys main again. A dispatch that rolls nothing is no
# deploy there: it counts a run only when its roll step succeeded.
#
# Exits 1 (the job goes red, nothing rolled) when main's head cannot be read, or the answer is
# not a commit SHA: rolling on a doubt could put an older image back.
set -euo pipefail

: "${EVENT:?EVENT must name the triggering event}" "${SHA:?SHA must name the commit this run deploys}"

if [ "$EVENT" != workflow_dispatch ]; then
  echo "roll=true"
  exit 0
fi
if ! head=$(gh api "repos/${REPO:?REPO must name the repository}/commits/main" --jq .sha); then
  echo "::error::could not read main's head, so this dispatch of ${SHA:0:12} rolls nothing on a doubt; re-run it." >&2
  exit 1
fi
if ! [[ "$head" =~ ^[0-9a-f]{40}$ ]]; then
  echo "::error::main's head read back as no commit SHA, so this dispatch of ${SHA:0:12} rolls nothing on a doubt; re-run it." >&2
  exit 1
fi
if [ "$head" = "$SHA" ]; then
  echo "roll=true"
else
  echo "::notice::main has moved on to ${head:0:12} since this dispatch of ${SHA:0:12}, whose image is older; this run rolls nothing. Dispatch again to deploy main's head." >&2
  echo "roll=false"
fi
