#!/usr/bin/env bash
# Cloud sessions only: make a fresh claude.ai/code checkout ready to test.
#
# `scripts/session_hydrate.sh` runs this at SessionStart when CLAUDE_CODE_REMOTE=true.
# It does what every cloud session otherwise did by hand before the harness could pass:
# the Python deps, a local Postgres with the dev and test databases, the dashboard's
# node deps and build, and the browser the smoke drives.
#
# Three properties, each of which something depends on:
#
#   * Idempotent, and it never drops anything. SessionStart fires on resume, clear,
#     compact and fork as well as startup, so this also runs mid-session. That is why it
#     does not call `scripts/dev_postgres.sh`, which DROPs both databases to recreate them.
#   * Quiet. A SessionStart hook's stdout lands in the session's context, so each step
#     writes to its own log and the session sees one summary line, plus the last lines
#     of any step that failed.
#   * Never fatal. It always exits 0: a failed step is reported, and the session starts
#     either way.
#
# What the cloud environment itself holds (its settings live outside git):
#   * Network: Limited, package managers allowed, plus api.scaleway.com, the project's Cockpit
#     logs endpoint, cdn.playwright.dev and playwright.download.prss.microsoft.com (without the
#     two Playwright hosts every e2e test errors).
#   * Keys: the traen-observer key (AllProductsReadOnly on project traen), SCW_COCKPIT_TOKEN
#     (read_only_logs) and SCW_COCKPIT_LOGS_URL, as network secrets.
#   * Never: a production database URL, GARMIN_VAULT_KEY, the deployer or operator keys, the
#     VAPID, Google OAuth or Cloudflare secrets, or any folder holding athlete text.
# A cloud session has no bypass mode (pick Auto), reads one repository's settings only, and
# loads no ~/.claude (no working agreement, memory or plugins): production work is local.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)" || exit 0
cd "$ROOT" || exit 0
LOGS="${TMPDIR:-/tmp}/traen-cloud-bootstrap"
mkdir -p "$LOGS" || exit 0

python_deps() {
  command -v uv || { echo "uv is not on PATH"; return 1; }
  uv sync --locked --extra dev || return 1
  # Later Bash commands in the session source CLAUDE_ENV_FILE, so this puts the venv
  # first on PATH and the documented `python scripts/harness/check_repo.py` runs in it.
  if [ -n "${CLAUDE_ENV_FILE:-}" ] && ! grep -qsF "$ROOT/.venv/bin" "$CLAUDE_ENV_FILE"; then
    printf 'export VIRTUAL_ENV="%s"\nexport PATH="%s:$PATH"\n' \
      "$ROOT/.venv" "$ROOT/.venv/bin" >>"$CLAUDE_ENV_FILE"
  fi
}

postgres() {
  # The cluster, role and databases `scripts/dev_postgres.sh` makes, created only when
  # missing. The suite resets traen_test itself, so nothing here needs wiping.
  if ! pg_isready -q -h localhost -p 5432; then
    pg_ctlcluster 16 main start || service postgresql start || return 1
    for _ in 1 2 3 4 5 6 7 8 9 10; do
      pg_isready -q -h localhost -p 5432 && break
      sleep 1
    done
  fi
  # scripts/test_db.sql: idempotent and never drops, which a mid-session run needs.
  sudo -u postgres psql -X -q -v ON_ERROR_STOP=1 < scripts/test_db.sql
}

web_deps() {
  # `npm ci` deletes node_modules and installs it again, so it is skipped while the
  # tree still matches the lockfile it was installed from.
  local stamp=web/node_modules/.traen-lock-sha256 want
  want="$(sha256sum web/package-lock.json | cut -d' ' -f1)" || return 1
  if [ "$(cat "$stamp" 2>/dev/null)" = "$want" ]; then
    echo "node_modules already matches web/package-lock.json"
    return 0
  fi
  npm --prefix web ci && echo "$want" >"$stamp"
}

spa() {
  # The browser smoke serves web/dist, so rebuild whenever an input is newer than it.
  if [ -f web/dist/index.html ] && [ -z "$(find web/src web/public web/index.html \
      web/package.json web/package-lock.json web/vite.config.js web/jsconfig.json \
      -newer web/dist/index.html -print -quit 2>/dev/null)" ]; then
    echo "web/dist is newer than every input"
    return 0
  fi
  npm --prefix web run build
}

chromium() {
  # A no-op when the build Playwright expects is already installed. Bounded, because a
  # blocked download host must not hold the session's start hostage.
  [ -x .venv/bin/python ] || { echo "no .venv/bin/python to run playwright with"; return 1; }
  timeout 150 .venv/bin/python -m playwright install chromium && return 0
  # The proxy's refusal comes before the installer's own error lines, so the summary's
  # three-line tail would hide it: name it last. (This step's log, written by the loop.)
  if grep -qs "request blocked" "$LOGS/chromium.log"; then
    echo "The network blocks Playwright's download host: allow cdn.playwright.dev and playwright.download.prss.microsoft.com in the environment's network settings."
  fi
  return 1
}

summary=()
failed=()
for step in python_deps postgres web_deps spa chromium; do
  started=$SECONDS
  if "$step" >"$LOGS/$step.log" 2>&1; then
    summary+=("$step ok ($((SECONDS - started))s)")
  else
    summary+=("$step FAILED ($((SECONDS - started))s)")
    failed+=("$step")
  fi
done

note=""
if [ -x .venv/bin/python ] && [ -z "${CLAUDE_ENV_FILE:-}" ]; then
  note=" The venv is not on PATH: run .venv/bin/python, or uv run."
fi
line="$(printf '%s, ' "${summary[@]}")"
echo "cloud_bootstrap: ${line%, }.$note Logs: $LOGS/"
for step in ${failed[@]+"${failed[@]}"}; do
  echo "  $step:"
  tail -n 3 "$LOGS/$step.log" | sed 's/^/    /'
done
exit 0
