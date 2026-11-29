#!/usr/bin/env bash
# Does a green PR run's verdict hold for the code that merging the PR NOW would leave on `main`?
#
# Run by auto-merge.yml's merge job right after scripts/ci/merge_into_main.sh, so HEAD is the gated
# commit (HEAD^2) merged into the current `main` (HEAD^1). RECORD is what the run tested: the
# `tested-merge` file checks.yml's `repo harness` keeps for every green PR run, with the lines
# `tier=` (full or fast), `base=` (the `main` its merge commit tested against: GitHub's merge of the
# PR, first parent), `head=` (the PR head, second parent) and `tree=` (the tree it tested). Unknown
# keys are ignored, so the record may gain one. Prints two lines for $GITHUB_OUTPUT, always exit 0:
#   - `holds=true`: merge on this run. It took the fast tier (the PR changes nothing the suite
#     reads); or the branch already holds the current `main`, or merging now leaves the very tree
#     it tested, so the suite saw this code; or every path `main` changed since the tested base is
#     one the suite never reads;
#   - `holds=false`: the suite has not seen the merged code, so auto-merge brings the branch up to
#     date instead, and the new head's own run tests it. Any doubt answers this (no record, an
#     expired artifact, a record of another head, a base outside the fetched history of `main`):
#     a wrong `false` costs one more run, a wrong `true` a red `main`;
# then `why=`, which of these, on one line, for the log and the PR comment.
#
# Why: a green run tests the PR merged into `main` as `main` was when the run started. Two PRs green
# side by side each passed without the other, and the second to land could turn `main` red after
# its merge, which reds every other PR's run until fixed (a 19-hour outage once). The head check and
# lint after this catch two Alembic heads and a removed name in seconds; only the suite catches a
# test the other PR broke.
#
# The paths the suite never reads are checks.yml's `gatefilter` exclusions, exactly (INERT below;
# tests/traen/scripts/test_ci_gate_filter.py holds the two lists equal). Only `dir/**` and exact
# paths are read; a pattern of any other shape matches nothing, so it can only answer `false`.
# Renames count both paths (`--no-renames`): a file moved into `wiki/` leaves the code it was.
#
# Environment: RECORD (the record's path; no file there when the run kept none), HEAD_SHA (the
# gated commit). No token: the step that downloads the record holds it.
set -uo pipefail

INERT=('wiki/**' 'README.md' 'CLAUDE.md' 'AGENTS.md' 'WORKLOG.md' 'science/**')

verdict() {
  local why=${2//[$'\r\n']/ }
  echo "holds=$1"
  echo "why=$why"
  echo "The green run's verdict holds for the current main: $1 ($why)." >&2
  exit 0
}

# Is this path one the suite never reads? Literal patterns only (quoted), `dir/**` as a prefix.
inert() {
  local pattern dir
  for pattern in "${INERT[@]}"; do
    dir=${pattern%"/**"}
    [[ $dir == *[][*?{}!]* ]] && continue
    if [ "$dir" != "$pattern" ]; then
      [[ $1 == "$dir"/* ]] && return 0
    elif [ "$1" = "$pattern" ]; then
      return 0
    fi
  done
  return 1
}

head=${HEAD_SHA:-}
sha='^[0-9a-f]{40}$'
[[ $head =~ $sha ]] || verdict false "auto-merge named no gated commit"
[ "$(git rev-parse --verify --quiet 'HEAD^2')" = "$head" ] \
  || verdict false "the checkout is not the gated commit merged into \`main\`"
main=$(git rev-parse --verify --quiet 'HEAD^1') || verdict false "the checkout has no \`main\` parent"

record=${RECORD:-}
if [ -n "$record" ] && [ -f "$record" ]; then
  field() { sed -n "s/^$1=//p" "$record" | head -n 1 | tr -d '[:space:]'; }
  tier=$(field tier)
  base=$(field base)
  tested_head=$(field head)
  tree=$(field tree)
  [ "$tested_head" = "$head" ] \
    || verdict false "that run's record names the head ${tested_head:-(none)}, not the gated $head"
else
  record=""
fi

# The run tested GitHub's merge of this head into a `main` no newer than the current one, so a head
# that already holds the current `main` was tested as the tree a merge now leaves, record or not.
if git merge-base --is-ancestor "$main" "$head" 2>/dev/null; then
  verdict true "the branch already holds the current \`main\`: its run tested the tree merging it leaves"
fi
[ -n "$record" ] || verdict false "that run kept no record of what it tested (no \`tested-merge\` artifact: expired, or a run from before the record)"

case $tier in
  fast) verdict true "its run took the fast tier: the PR changes nothing the suite reads" ;;
  full) ;;
  *) verdict false "that run's record names no tier (${tier:-none})" ;;
esac
[ "$(git rev-parse 'HEAD^{tree}')" = "$tree" ] && verdict true "merging it now leaves the tree its run tested"
[[ $base =~ $sha ]] || verdict false "that run's record names no tested base"
[ "$base" = "$main" ] && verdict true "\`main\` has not moved since its run"
git cat-file -e "$base^{commit}" 2>/dev/null \
  || verdict false "the \`main\` that run tested against (\`${base:0:12}\`) is not in the fetched history of the current \`main\`"
git merge-base --is-ancestor "$base" "$main" \
  || verdict false "the \`main\` that run tested against (\`${base:0:12}\`) is not in the history of the current \`main\`"

list=$(mktemp)
git diff --no-renames --name-only -z "$base" "$main" > "$list" \
  || verdict false "what \`main\` changed since \`${base:0:12}\` could not be listed"
changed=0
read_paths=()
while IFS= read -r -d '' path; do
  changed=$((changed + 1))
  inert "$path" || read_paths+=("$path")
done < "$list"
rm -f "$list"

n=${#read_paths[@]}
[ "$n" -eq 0 ] && verdict true "since its run, \`main\` changed only paths the suite never reads ($changed)"
shown=$(printf '`%s`, ' "${read_paths[@]:0:5}")
shown=${shown%, }
[ "$n" -gt 5 ] && shown="$shown and $((n - 5)) more"
verdict false "\`main\` has moved since that run tested it against \`${base:0:12}\`, changing $n path(s) the suite reads ($shown)"
