# Cloud sessions

What a claude.ai/code session of this repository has, what it lacks on purpose, and where each
setting lives. The settings sit in the claude.ai environment, outside git (its dialog: *Network
access*, *Environment variables*, *Network secrets*, *Setup script*), so this page is their
record. The owner sets them; whether the environment matches this page is the owner's to confirm.
Platform facts are as the Claude Code docs stated them on 2026-11-21 (sources at the end); a fact
marked *seen 11-21* was observed in this repository's first cloud run of the full gate that day.

Work that needs production, the owner's signed-in browser or his desktop runs in a local session;
he can drive that one from claude.ai or his phone with Remote Control while his PC is on.

## What a session loads

- **From the clone:** `CLAUDE.md` and `AGENTS.md`, `.claude/agents/`, the `.mcp.json` servers, and
  the hooks and permission rules in `.claude/settings.json`. So the SessionStart bootstrap below
  and the `PreToolUse` infra guard (`scripts/infra_guard.py`) both run. Both project servers
  (Playwright and Chrome DevTools, `npx` from the npm registry) start in the VM without asking
  (seen 11-21).
- **Not loaded:** anything under the home folder's `~/.claude`: the owner's own `CLAUDE.md` (his
  working agreement), user settings, user plugins, agents and skills, and the auto-memory. A
  plugin named in the repository's settings does not install either. Skills and connectors
  enabled on the claude.ai account do arrive, so Context7 reaches a cloud session only as a
  connector (none yet, seen 11-21).
- **What memory held:** the lessons a local session kept in its auto-memory are in the wiki
  ([workflow](workflow.md), [testing](testing.md), [UI/UX](ui-ux.md), [operations](operations.md)).
  A lesson a cloud session learns goes into the wiki in its own PR: a cloud session's memory is
  gone when its VM is.
- **The owner's working agreement** reaches a cloud session only through a setup script that
  writes `~/.claude/CLAUDE.md`, on a personal environment (one nobody else uses), or by committing
  it here. Which, if either, is his choice (`WORKLOG.md`, "Waiting for the owner").
- **Permission mode:** *Bypass permissions* does not exist in a cloud session, and project
  settings cannot set the mode, so the shared settings' `defaultMode` does nothing there. Pick
  *Auto* (or *Accept edits*) when starting one. A session that reported the *default* mode asked
  nothing during a whole gate run (seen 11-21); why, and whether that holds for other commands, is
  not known. The infra guard still refuses the irreversible commands
  (seen 11-21).
- **One repository per session.** In a session with several repositories, the hooks, permission
  rules and `env` of each repository's settings are not read: no bootstrap and no infra guard.
  Start a traen session with this repository alone.

## Start-up

`scripts/session_hydrate.sh`, the SessionStart hook, runs `scripts/cloud_bootstrap.sh` when
`CLAUDE_CODE_REMOTE=true`, never locally. It:

- runs `uv sync --locked --extra dev` on Python 3.12 (`.python-version`; the image's default is
  3.13, on which a docstring test once failed; the pin is not yet seen in a cloud session) and puts `.venv/bin` first on the session's `PATH`
  (through `CLAUDE_ENV_FILE`), so `python scripts/harness/check_repo.py` works as written;
- starts the local Postgres 16 (installed in the image, not running) and creates the `traen` role
  and the `traen` and `traen_test` databases if they are missing (`scripts/test_db.sql`, which
  `scripts/dev_postgres.sh` runs after its drops), granting the role CREATEDB for the parallel
  suite's per-worker databases ([testing](testing.md)) and CREATEROLE for the privilege tests;
- runs `npm --prefix web ci` (skipped while `node_modules` matches the lockfile) and the SPA build
  (skipped while `web/dist` is newer than its inputs);
- runs `playwright install chromium`, a no-op once the expected build is installed. The image's
  own browsers in `/opt/pw-browsers` are another build than the locked Playwright expects, so
  the step downloads, from the Playwright hosts under "Network". Blocked, it fails, its last line
  says so, and every browser-smoke test (`tests/traen/e2e`) errors (seen 11-21).

SessionStart also fires on resume, clear, compact and fork, and again when a reclaimed VM is
rebuilt (its running processes and subagents do not come back), so the step is idempotent and
never drops anything. It always exits 0, puts one summary line into the session (plus the last
lines of any step that failed), and logs each step to `$TMPDIR/traen-cloud-bootstrap/` (`/tmp`
there).
`tests/traen/scripts/test_cloud_bootstrap.py` holds those properties.

The environment's *Setup script* is optional. It runs as root before Claude starts, without the
environment variables, and its result is cached when it finishes within about five minutes; the
cache is rebuilt when the script or the allowed hosts change, and after about seven days. It suits
a large, stable install: `uvx --from playwright==<uv.lock's version> playwright install chromium`
saves every fresh session the browser download.

## The machine

Ubuntu 24.04, about 4 vCPUs, 16 GB of memory and 30 GB of disk. Preinstalled (seen 11-21):
Python 3.13 as the default and 3.12 at `/usr/bin/python3.12`, `uv`, Node 22, PostgreSQL 16, `git`,
`gh`, Chrome for Testing and Playwright's browsers. The session runs as root, with `sudo`. The
Docker client is installed but no daemon runs; nothing here needs one.

The gate runs here natively, so the Docker mirror that the owner's Windows PC needs
([testing](testing.md)) is not needed. Its test suite alone took about 19 minutes with the browser
tests running (seen 11-21, `--only pytest`); a whole green gate is not yet timed there. Start it
in the background: a command sent there runs for up to 30 more minutes.

## GitHub

- **Pushes** go through Anthropic's GitHub proxy, which refuses branch deletions and anything but
  a branch, and nothing else: a push to `main` goes through. `session_hydrate.sh` arms
  `.githooks/pre-push` there too, so such a push should meet the gate as it does locally
  (`AGENTS.md`, "Branch, PR and sync workflow"); no cloud push has shown it yet.
- **`gh`** is signed in, but the proxy refuses GraphQL, so `gh pr …` and `gh issue …` fail with
  403 (seen 11-21). The REST API works (`gh api repos/Juggler/traen`, seen 11-21). These
  two calls are the REST shape and have not been run here yet: open
  a PR with `gh api repos/Juggler/traen/pulls -f title=… -f head=<branch> -f base=main -f
  body=…`, and read its checks with `gh api repos/Juggler/traen/commits/<sha>/check-runs`.
  The session's own screen can open a PR too.

## Network

*Limited*, with *Allow package managers* kept on, plus these hosts:

| Host | For |
|---|---|
| `api.meta.ai` | a Muse Spark baseline in the swim-parse eval (`scripts/eval/swim_parse.py`), billable |
| `api.scaleway.com` and the project's Cockpit logs endpoint | production logs, read-only (`scripts/ops/scw_logs.py`) |
| `cdn.playwright.dev`, `playwright.download.prss.microsoft.com` | the Chromium build the browser smoke needs |

On 11-21 the environment did not yet allow the two Playwright hosts: the proxy answered
`cdn.playwright.dev` with a 403 naming the host. GitHub, connectors and the hosts of network secrets pass outside this
list. Everything else
leaves through an HTTP/HTTPS proxy; no other protocol, Postgres's among them, is documented to
pass.

## Credentials

| Name | What it is |
|---|---|
| `MODEL_API_KEY` | A Meta key **separate from production's**, with a spend cap: evals are billable, and this key can be revoked without touching the app. |
| The observer key | A Scaleway API key of the `traen-observer` application (`AllProductsReadOnly` on project `traen` only): metadata and logs, never data. |
| `SCW_COCKPIT_TOKEN`, `SCW_COCKPIT_LOGS_URL` | A Cockpit token scoped `read_only_logs` and the project's Loki endpoint, for `scripts/ops/scw_logs.py` (without the URL the script looks the data source up with the `scw` CLI). |

An environment variable is visible to everyone who uses the environment. Prefer a *network
secret* for the host: the proxy adds the key to requests for that host after they leave the VM,
so the key never enters it.

## Deliberately absent

- **Any production database URL.** Agents read production only from a local session
  ([security](security.md), "An agent → production"). A cloud session reaches the internet
  through a proxy that is not documented to carry Postgres's own protocol.
- **`GARMIN_VAULT_KEY` and the Garmin hosts.** The key decrypts every athlete's Garmin login; sync
  work that needs a live Garmin uses a dedicated test account.
- **A Scaleway deployer or operator key.** Deploys stay with CI on a green `main`.
- **The VAPID key, the Google OAuth secret, the Cloudflare secrets.** Each reaches real people or
  devices.
- **`traen.org`.** A real API call writes into a real athlete's record; `AUTH_MODE=dev` covers UI
  work locally.
- **The local folders outside git** (exports, raw athlete text, the held-out evaluation set): no
  athlete text enters git or the environment, so work on them stays local.

## Not available, or not set up

- **The desktop app's browser pane, Claude in Chrome and computer use** do not exist in a cloud
  session. UI checks here run headless through Playwright.
- **The Codex and Antigravity peers** are a plugin on the owner's PC that needs both CLIs and his
  logins; they are not set up here, which is his call (`WORKLOG.md`, "Waiting for the owner"). A
  cloud session consults them through a Remote Control session on his PC
  ([workflow](workflow.md#consulting-the-advisors)).

## Sources

Checked 2026-11-21: [Claude Code on the web](https://code.claude.com/docs/en/claude-code-on-the-web.md),
[cloud environments](https://code.claude.com/docs/en/cloud-environments.md) (what carries over,
access levels, network secrets, setup scripts and caching, the GitHub proxy, installed tools,
limits), [settings in cloud sessions](https://code.claude.com/docs/en/settings.md),
[memory](https://code.claude.com/docs/en/memory.md), [MCP](https://code.claude.com/docs/en/mcp.md),
[desktop](https://code.claude.com/docs/en/desktop.md) (no bypass mode in cloud sessions),
[Remote Control](https://code.claude.com/docs/en/remote-control.md).
