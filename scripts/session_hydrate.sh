#!/usr/bin/env bash
# SessionStart hygiene — keep every agent (cloud or local) on a fresh, guarded base.
#
#   1. Point git at the committed hooks (.githooks/pre-push guards `main`).
#   2. Fast-forward local `main` to origin/main when it's safe, so a LOCAL agent never
#      starts from a stale trunk. Cloud sessions clone fresh, so this is a no-op there.
#   3. In a claude.ai/code cloud session, make the checkout ready to test
#      (scripts/cloud_bootstrap.sh). Never locally.
#
# (It used to restore the SQLite stores from R2; step 2 moved everything to a single
# Postgres database, so there is nothing to hydrate — this hook now does git hygiene.)
#
# Non-fatal by design: a SessionStart hook that exits non-zero blocks the session, so
# every step is best-effort and we always exit 0.
set -uo pipefail

# 1. Use the repo's committed hooks (harmless if already set).
git config core.hooksPath .githooks 2>/dev/null || true

# 2. Refresh origin and fast-forward main when we are cleanly on it.
git fetch --quiet origin main 2>/dev/null || true
branch="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo '')"
if [ "$branch" = "main" ]; then
  if [ -z "$(git status --porcelain 2>/dev/null)" ]; then
    # --ff-only: never create a merge or rewrite history; if local main has diverged,
    # leave it for a human rather than guessing. The message follows what HEAD did, not
    # the merge's exit code: a merge with nothing to do succeeds too, so "fast-forwarded"
    # once also greeted a main that was ahead of origin and had not moved.
    before="$(git rev-parse HEAD 2>/dev/null)"
    if git merge --ff-only --quiet origin/main >/dev/null 2>&1; then
      ahead="$(git rev-list --count origin/main..HEAD 2>/dev/null || echo 0)"
      if [ "$(git rev-parse HEAD 2>/dev/null)" != "$before" ]; then
        echo "session_hydrate: main fast-forwarded to origin/main."
      elif [ "$ahead" != "0" ]; then
        echo "session_hydrate: main is $ahead commit(s) ahead of origin/main, left as-is."
      else
        echo "session_hydrate: main is already at origin/main."
      fi
    else
      echo "session_hydrate: main not fast-forwardable (local commits?) — left as-is."
    fi
  else
    echo "session_hydrate: uncommitted changes on main — skipped the sync."
  fi
fi

# 3. Cloud sessions only.
bootstrap="$(dirname "${BASH_SOURCE[0]}")/cloud_bootstrap.sh"
if [ "${CLAUDE_CODE_REMOTE:-}" = "true" ] && [ -f "$bootstrap" ]; then
  bash "$bootstrap" || true
fi

exit 0
