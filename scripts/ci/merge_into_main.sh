#!/usr/bin/env bash
# Merge the commit the PR's gate ran on into the `main` checked out here.
#
# Run by auto-merge.yml's merge job in its checkout of `main`, before the checks that read the
# tree a merge would leave (the head check, lint). Prints lines for $GITHUB_OUTPUT:
#   - `ok=true`: HEAD is now that merge, and the checks after it read it;
#   - `ok=false` (exit 0): the PR's head moved on after its gate ran; nothing is merged, and the
#     new head's own run decides, as the merge step itself would have said;
#   - `conflict=true` (exit 1): the commit does not merge cleanly into this `main`.
# Any other failure (a fetch) exits non-zero with no line.
#
# Why: a green `checks` run proves the branch merged cleanly into whatever `main` was when it
# ran, and `main` moves. Laying only the PR's migrations over `main` caught two Alembic heads
# (2026-08-12) and nothing else: on 2026-11-28 #927 merged a test calling two helpers #928 had
# removed minutes before, each PR green on its own, and `main` went red on names lint flags.
#
# The checkout keeps no token (`persist-credentials: false`), and the checks after this run the
# PR's code, so the token goes to this step's fetches alone, as a header git is handed on the
# command line, never written to .git/config. History is fetched only as deep as the merge base.
#
# Environment: GH_TOKEN (contents: read), PR (number), HEAD_SHA (the gated commit).
set -euo pipefail

: "${PR:?PR must be the pull request number}"
: "${HEAD_SHA:?HEAD_SHA must be the commit the gate ran on}"
header="AUTHORIZATION: basic $(printf 'x-access-token:%s' "${GH_TOKEN:-}" | base64 | tr -d '\n')"

# Both tips, so the history of each is fetched as deep as asked. git's own words go to the log.
fetch() {
  git -c "http.https://github.com/.extraheader=$header" fetch --quiet --no-tags "$@" origin \
    "+refs/pull/$PR/head:refs/remotes/pr/head" "+refs/heads/main:refs/remotes/origin/main" >&2
}

fetch --depth=50
if [ "$(git rev-parse refs/remotes/pr/head)" != "$HEAD_SHA" ]; then
  echo "PR #$PR's head moved on after the gate ran on $HEAD_SHA: not merging; the new head's own run decides." >&2
  echo "ok=false"
  exit 0
fi

# Deepen both sides until they meet; a shallow history has no merge base yet.
for _ in 1 2 3 4 5 6 7 8; do
  git merge-base HEAD "$HEAD_SHA" >/dev/null 2>&1 && break
  fetch --deepen=200
done
if ! git merge-base HEAD "$HEAD_SHA" >/dev/null 2>&1; then
  echo "No merge base between main and $HEAD_SHA within the fetched history." >&2
  exit 1
fi

if ! git -c user.name=auto-merge -c user.email=auto-merge@invalid merge --quiet --no-ff --no-edit "$HEAD_SHA" >&2; then
  git merge --abort >&2 || true
  echo "PR #$PR's gated commit does not merge cleanly into the current main." >&2
  echo "conflict=true"
  exit 1
fi
echo "Merged $HEAD_SHA into main at $(git rev-parse HEAD^1) for the checks below." >&2
echo "ok=true"
